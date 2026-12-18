#!/usr/bin/env python3
"""Regression tests for redaction bounds, nested context, env dumps and counting.

Pins the K1 hardening of scripts/intake_redact.py:
- secrets straddling the max_length boundary are still redacted as a whole
- nested context dicts/lists/tuples are recursively redacted (bounded, cycle-safe)
- every real intake string field is covered, including what_tried/trigger
- env dumps in problem/error/traceback/what_tried are intercepted
- redaction_summary covers all fields and all placeholder families
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from scripts.intake_redact import redact_payload, redact_text, redaction_summary


GH_TOKEN = "ghp_" + "1234567890abcdef123456"
API_KEY = "sk-" + "abcdefghijklmnopqrstuvwx"
AWS_KEY = "AKIA" + "1234567890ABCDEF"
PEM_BLOCK = (
    "-----BEGIN RSA " + "PRIVATE KEY-----\n"
    "MIIEowIBAAKCAQEA\n"
    "-----END RSA " + "PRIVATE KEY-----"
)


# ── boundary-straddling secrets ──

class TestBoundaryRedaction:
    @pytest.mark.parametrize(
        "label,prefix,secret,leak",
        [
            ("github_token", "a", GH_TOKEN, "ghp_1234"),
            ("api_key", "b", API_KEY, "sk-abcd"),
            ("aws_key", "c", AWS_KEY, "AKIA1234"),
        ],
    )
    def test_secret_straddling_max_length_is_not_leaked(self, label, prefix, secret, leak):
        text = (prefix * 1992) + secret
        result = redact_text(text, max_length=2000)
        assert len(result) <= 2000
        assert leak not in result, f"{label}: half a secret leaked across the boundary"
        assert secret[:12] not in result

    def test_pem_block_straddling_max_length_is_redacted(self):
        text = ("d" * 1985) + PEM_BLOCK
        result = redact_text(text, max_length=2000)
        assert len(result) <= 2000
        assert "PRIVATE KEY" not in result
        assert "MIIEowIBAAKCAQEA" not in result

    def test_boundary_secret_far_from_boundary_still_redacted(self):
        text = ("a" * 100) + GH_TOKEN + (" " * 3000)
        result = redact_text(text, max_length=2000)
        assert len(result) == 2000
        assert "ghp_" not in result
        assert "[REDACTED:github_token]" in result

    def test_nonsecret_boundary_text_is_unchanged(self):
        text = "x" * 5000
        assert redact_text(text, max_length=2000) == "x" * 2000


# ── nested context ──

class TestNestedContext:
    def test_nested_dict_and_list_are_redacted(self):
        record = {
            "message": "clean message",
            "context": {
                "headers": {"Authorization": "Bearer secret_tok_12345"},
                "lines": [API_KEY],
            },
        }
        safe = redact_payload(record)
        dumped = json.dumps(safe["context"])
        assert "secret_tok_12345" not in dumped
        assert "sk-abcdef" not in dumped
        assert "secret_tok_12345" not in safe["context"]["headers"]["Authorization"]
        assert "[REDACTED:bearer_token]" in safe["context"]["headers"]["Authorization"]
        assert "[REDACTED:api_key]" in safe["context"]["lines"][0]

    def test_deeply_nested_context_is_bounded_and_leaks_nothing(self):
        bottom = {"secret": GH_TOKEN}
        value = bottom
        for _ in range(12):
            value = {"child": value}
        record = {"message": "ok", "context": value}
        safe = redact_payload(record)
        dumped = json.dumps(safe)
        assert "ghp_" not in dumped
        node = safe["context"]
        for _ in range(8):
            node = node["child"]
        assert node == "[REDACTED:context_depth]"

    def test_cyclic_context_does_not_crash_or_leak(self):
        ctx = {"secret": GH_TOKEN, "nested": [API_KEY]}
        ctx["self"] = ctx
        ctx["nested"].append(ctx["nested"])
        record = {"message": "ok", "context": ctx}
        safe = redact_payload(record)
        dumped = json.dumps(safe)
        assert "ghp_" not in dumped
        assert "sk-abcdef" not in dumped
        assert safe["context"]["self"] == "[REDACTED:context_cycle]"

    def test_list_context_top_level_is_redacted(self):
        record = {"message": "ok", "context": [GH_TOKEN, {"k": API_KEY}]}
        safe = redact_payload(record)
        dumped = json.dumps(safe["context"])
        assert "ghp_" not in dumped
        assert "sk-abcdef" not in dumped
        assert "[REDACTED:github_token]" in safe["context"][0]
        assert "[REDACTED:api_key]" in safe["context"][1]["k"]


# ── missing fields + summary across all fields ──

class TestFieldCoverage:
    @pytest.mark.parametrize(
        "field",
        ["title", "problem", "root_cause", "fix", "verification", "what_tried", "trigger"],
    )
    def test_every_intake_field_is_redacted_and_counted(self, field):
        record = {"message": "ok", field: f"leaked {GH_TOKEN} here"}
        safe = redact_payload(record)
        assert "ghp_" not in safe[field]
        assert "[REDACTED:github_token]" in safe[field]
        summary = redaction_summary(record, safe)
        assert summary.get(field, 0) >= 1
        assert summary["total"] >= 1

    def test_task_fixture_all_redacted_and_summary_at_least_four(self):
        record = {
            "message": "attempt log",
            "context": {
                "headers": {"Authorization": "Bearer secret_tok_12345"},
                "lines": [API_KEY],
            },
            "what_tried": GH_TOKEN,
            "trigger": "C:\\Users\\alice\\key.pem",
        }
        safe = redact_payload(record)
        dumped = json.dumps(safe)
        assert "secret_tok_12345" not in dumped
        assert "sk-abcdef" not in dumped
        assert "ghp_" not in dumped
        assert "C:\\Users\\alice" not in dumped
        assert "<PATH>" in safe["trigger"]
        summary = redaction_summary(record, safe)
        assert summary["total"] >= 4
        assert summary["context"] >= 2
        assert summary["what_tried"] == 1
        assert summary["trigger"] == 1


# ── env dump interception ──

class TestEnvDumpFields:
    DUMP = "export AWS_SECRET=abc\nexport DATABASE_URL=postgres://user:pass@host/db"

    @pytest.mark.parametrize("field", ["message", "problem", "error", "traceback", "what_tried"])
    def test_env_dump_in_field_is_intercepted(self, field):
        record = {field: self.DUMP}
        safe = redact_payload(record)
        assert safe.get("_env_dump_detected") is True
        assert safe[field] == "[REDACTED:env_dump]"
        dumped = json.dumps(safe)
        assert "AWS_SECRET=abc" not in dumped
        assert "postgres://user:pass" not in dumped

    def test_env_dump_only_replaces_triggering_field(self):
        record = {"message": "normal error text", "problem": self.DUMP}
        safe = redact_payload(record)
        assert safe.get("_env_dump_detected") is True
        assert safe["message"] == "normal error text"
        assert safe["problem"] == "[REDACTED:env_dump]"


# ── summary counting across marker families ──

class TestSummaryCounting:
    def test_all_marker_families_counted(self):
        record = {
            "message": (
                f"email alice@example.com ip 192.168.1.5 path /etc/passwd token {GH_TOKEN}"
            )
        }
        safe = redact_payload(record)
        summary = redaction_summary(record, safe)
        assert "<REDACTED:email>" in safe["message"]
        assert "<REDACTED:private_ip>" in safe["message"]
        assert "<PATH>" in safe["message"]
        assert "[REDACTED:github_token]" in safe["message"]
        assert summary["total"] >= 4
        assert summary["message"] >= 4

    def test_preexisting_placeholders_do_not_inflate_summary(self):
        record = {"message": "already safe [REDACTED:api_key] and <PATH>"}
        safe = redact_payload(record)
        summary = redaction_summary(record, safe)
        assert summary["total"] == 0

    def test_new_marker_added_next_to_preexisting_one_counts_only_delta(self):
        record = {"message": f"old [REDACTED:api_key] plus {GH_TOKEN}"}
        safe = redact_payload(record)
        summary = redaction_summary(record, safe)
        assert summary["message"] == 1
        assert summary["total"] == 1

    def test_nested_context_markers_counted_in_summary(self):
        record = {
            "message": "ok",
            "context": {"outer": {"inner": [f"{API_KEY} and {GH_TOKEN}"]}},
        }
        safe = redact_payload(record)
        summary = redaction_summary(record, safe)
        assert summary["context"] == 2
        assert summary["total"] == 2

    def test_env_dump_replacement_is_counted(self):
        record = {"problem": TestEnvDumpFields.DUMP}
        safe = redact_payload(record)
        summary = redaction_summary(record, safe)
        assert summary["total"] >= 1
        assert summary.get("problem", 0) >= 1
