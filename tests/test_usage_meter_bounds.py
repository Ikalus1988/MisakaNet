"""Offline bounds tests for scripts/usage_meter.py.

2026-12-18 hardening: corrupt/non-object ledger lines and malformed fields must
never crash ``get_status``/``handle_usage_status``, and invalid ``credit``
grants must be rejected without touching the ledger.

All tests use ``tmp_path`` — never the repository ``data/`` directory.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import usage_meter


@pytest.fixture(autouse=True)
def ledger(tmp_path):
    """Point USAGE_FILE at an isolated tmp file."""
    usage_file = tmp_path / "usage_credits.jsonl"
    with patch.object(usage_meter, "USAGE_FILE", usage_file):
        yield usage_file


def _write_lines(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_get_status_survives_mixed_corrupt_and_malformed_lines(ledger):
    today = usage_meter._today()
    valid_grant = {
        "user": "u1",
        "action": "grant",
        "credits": 10,
        "reason": "test",
        "ts": f"{today}T00:00:00+00:00",
    }
    valid_grant_2 = {
        "user": "u1",
        "action": "grant",
        "credits": 4,
        "reason": "test-2",
        "ts": f"{today}T00:00:00+00:00",
    }
    free_read = {
        "user": "u1",
        "action": "get_lesson",
        "lesson_id": "lesson-free",
        "action_source": "free_read",
        "ts": f"{today}T01:00:00+00:00",
    }
    credit_read = {
        "user": "u1",
        "action": "get_lesson",
        "lesson_id": "lesson-credit",
        "action_source": "credit",
        "ts": f"{today}T02:00:00+00:00",
    }

    lines = [
        json.dumps(valid_grant),
        json.dumps(free_read),
        json.dumps(credit_read),
        # truncated JSON
        '{"user":"u1","action":"grant","credits":10',
        # syntactically valid non-object lines
        "[]",
        '"oops"',
        "123",
        "null",
        # ts non-string (null / int)
        json.dumps({"user": "u1", "action": "get_lesson", "action_source": "credit", "ts": None}),
        json.dumps({"user": "u1", "action": "get_lesson", "action_source": "free_read", "ts": 123}),
        # user non-string
        json.dumps({"user": 123, "action": "grant", "credits": 50}),
        json.dumps({"user": None, "action": "get_lesson", "action_source": "credit", "ts": f"{today}T03:00:00"}),
        json.dumps({"user": ["u1"], "action": "get_lesson", "action_source": "credit", "ts": f"{today}T03:00:00"}),
        # invalid credits values on grant rows
        json.dumps({"user": "u1", "action": "grant", "credits": "bad"}),
        json.dumps({"user": "u1", "action": "grant", "credits": True}),
        json.dumps({"user": "u1", "action": "grant", "credits": None}),
        json.dumps({"user": "u1", "action": "grant", "credits": -5}),
        json.dumps({"user": "u1", "action": "grant", "credits": 2.5}),
        json.dumps({"user": "u1", "action": "grant", "credits": "20"}),
        json.dumps(valid_grant_2),
        "",
    ]
    _write_lines(ledger, lines)

    records = usage_meter._load_records()
    assert all(isinstance(r, dict) for r in records)
    assert len(records) == 15

    status = usage_meter.get_status("u1")

    assert status["user"] == "u1"
    assert status["free_reads_used"] == 1
    assert status["free_reads_limit"] == usage_meter.REGISTERED_READ_LIMIT
    assert status["free_reads_remaining"] == usage_meter.REGISTERED_READ_LIMIT - 1
    # only valid grants 10 + 4 count; the one credit-consuming read costs 1
    assert status["credits_granted"] == 14
    assert status["credits_consumed"] == 1
    assert status["credits"] == 13
    assert status["is_registered"] is True

    # unrelated user is unaffected and still readable
    anon = usage_meter.get_status("anon:someone")
    assert anon["free_reads_used"] == 0
    assert anon["credits"] == 0
    assert anon["is_registered"] is False


def test_get_status_with_non_string_user_argument_does_not_crash(ledger):
    _write_lines(ledger, [json.dumps({"user": "u1", "action": "grant", "credits": 10})])

    status = usage_meter.get_status(123)

    assert status["free_reads_used"] == 0
    assert status["credits"] == 0
    assert status["is_registered"] is False


@pytest.mark.parametrize(
    "user,credits",
    [
        ("u1", -10),
        ("u1", 0),
        ("u1", True),
        ("u1", False),
        ("u1", "10"),
        ("u1", 2.5),
        ("u1", None),
        ("", 5),
        ("   ", 5),
        (None, 5),
        (123, 5),
    ],
)
def test_invalid_grant_is_rejected_and_writes_nothing(ledger, user, credits):
    result = usage_meter.grant_credits(user, credits, reason="invalid")

    assert result.get("error"), result
    assert result.get("granted") is False, result
    assert result.get("credits_added") == 0, result
    assert not ledger.exists(), "invalid grant must not create the ledger file"


def test_invalid_grant_leaves_existing_ledger_byte_for_byte(ledger):
    existing = json.dumps({"user": "u1", "action": "grant", "credits": 7}) + "\n"
    ledger.write_text(existing, encoding="utf-8")

    result = usage_meter.grant_credits("u1", -10, reason="invalid")

    assert result.get("error"), result
    assert ledger.read_text(encoding="utf-8") == existing


def test_valid_grant_still_writes_and_counts(ledger):
    result = usage_meter.grant_credits("u1", 5, reason="ok", contribution_id="c1")

    assert result == {"granted": True, "credits_added": 5, "credits_total": 5}
    rows = [json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["credits"] == 5
    assert rows[0]["user"] == "u1"
    assert usage_meter.get_status("u1")["credits"] == 5
