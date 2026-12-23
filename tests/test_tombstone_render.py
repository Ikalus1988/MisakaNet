# SPDX-License-Identifier: MIT
"""Shared tombstone renderer: script and installed CLI must be the same implementation.

These tests never mock the renderer. They build real payloads (including synthetic secret sentinels
from parts so the fixtures themselves do not look like credentials), freeze the clock, and compare
the source-tree converter's dry-run output with the installed CLI's dry-run output **byte for byte**.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import misakanet.tombstone_render as render  # noqa: E402
from misakanet.cli import tombstone as cli  # noqa: E402
from scripts import tombstone_to_draft as script  # noqa: E402


def _sentinel_token() -> str:
    return "ghp_" + ("A1b2C3d4E5" * 3) + "F6G7H8"  # 36 chars after the prefix


def _sentinels() -> dict[str, str]:
    return {
        "token": _sentinel_token(),
        "url_cred": "https://alice:" + "s3cr3tPass" + "@db.example.com/x",
        "email": "dev" + "@" + "example.internal",
        "ip": "192.168." + "1.5",
        "win_path": "C:\\Users\\" + "alice\\secret.txt",
        "nix_path": "/home/" + "alice/secret.txt",
        "password": "password=" + "hunter2secret",
    }


def _base_payload(**overrides) -> dict:
    payload = {
        "schemaVersion": 1,
        "reason": "process_crash",
        "timestamp": "2026-11-09T00:00:00.000Z",
        "pid": 4242,
        "exit_code": 1,
        "message": "Error: EACCES: permission denied, open '/etc/shadow'",
        "stackSnippet": "at evalFunction (node:internal/process/execution:279:30)",
        "host": "build-1",
    }
    payload.update(overrides)
    return payload


SENSITIVE_PAYLOAD = _base_payload(
    message=(
        "permission denied; leak "
        + _sentinels()["token"]
        + " url="
        + _sentinels()["url_cred"]
        + " mail="
        + _sentinels()["email"]
        + " ip="
        + _sentinels()["ip"]
        + " path="
        + _sentinels()["win_path"]
        + " "
        + _sentinels()["nix_path"]
        + " "
        + _sentinels()["password"]
    ),
    host="box-192.168." + "1.5",
)

CASES = [
    ("normal_message_and_stack", _base_payload(), "security"),
    (
        "snippet_only_python",
        {
            "schemaVersion": 1,
            "reason": "exit_code",
            "timestamp": "2026-11-09T00:00:00.000Z",
            "pid": 42,
            "exit_code": 1,
            "snippet": "Traceback (most recent call last): ModuleNotFoundError: No module named 'foo'",
            "host": "build-1",
        },
        "python",
    ),
    (
        "exit_code_inferred_from_signal",
        {
            "schemaVersion": 1,
            "reason": "killed_by_SIGTERM",
            "timestamp": "2026-11-09T00:00:00.000Z",
            "pid": 43,
            "signal": "15",
            "message": "out of memory",
            "host": "build-1",
        },
        "devops",
    ),
    ("sensitive_values_redacted", SENSITIVE_PAYLOAD, "security"),
    (
        "html_comment_escape",
        _base_payload(
            reason="process_crash",
            message="out of memory --> injected <script>alert(1)</script> <!-- fake",
            stackSnippet="at crash --> <!-- nested",
        ),
        "devops",
    ),
]


class _FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 23, 12, 0, 0, tzinfo=tz or timezone.utc)


def _separator_body(stdout: str) -> str:
    marker = "=" * 60 + "\n"
    inner = stdout.split(marker, 1)[1].rsplit(marker, 1)[0]
    return inner[:-1] if inner.endswith("\n") else inner


def _frontmatter(body: str) -> dict:
    block = body.split("---")[1]
    return json.loads(block)


def _run_script_dry_run(monkeypatch, capsys, source: Path) -> str:
    monkeypatch.setattr(
        sys,
        "argv",
        ["tombstone_to_draft.py", "--from-file", str(source), "--dry-run"],
    )
    script.main()
    return capsys.readouterr().out


def _prepare_installed_view(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("MISAKANET_REPO", raising=False)
    monkeypatch.delenv("MISAKANET_OLLAMA_URL", raising=False)
    monkeypatch.chdir(tmp_path)


def test_script_reexports_the_single_renderer_implementation():
    for name in (
        "redact_snippet",
        "_parse_tombstone",
        "_generate_draft",
        "_infer_domain",
        "_generate_ai_hint",
        "_fence_for",
        "parse_tombstone_input",
        "render_draft",
    ):
        assert getattr(script, name) is getattr(render, name), name


@pytest.mark.parametrize("name,payload,expected_domain", CASES)
def test_script_and_installed_cli_dry_run_are_byte_identical(
    tmp_path, monkeypatch, capsys, name, payload, expected_domain
):
    _prepare_installed_view(monkeypatch, tmp_path)
    monkeypatch.setattr(render, "datetime", _FrozenDateTime)
    source = tmp_path / f"{name}.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    before = {p for p in tmp_path.rglob("*") if p.is_file()}

    script_out = _run_script_dry_run(monkeypatch, capsys, source)
    rc = cli.main(["draft", str(source), "--dry-run"])
    cli_out = capsys.readouterr().out

    assert rc == cli.EXIT_OK
    assert script_out == cli_out

    body = _separator_body(cli_out)
    frontmatter = _frontmatter(body)
    assert frontmatter["domain"] == expected_domain
    assert frontmatter["evidence_level"] == "E0"
    assert frontmatter["status"] == "draft"
    assert frontmatter["tombstone_ref"] == str(source)
    assert frontmatter["tombstone_hash"] in cli_out.splitlines()[0]
    assert frontmatter["tombstone_hash"] in body.split("## Notes", 1)[1]
    for section in ("## Problem", "## Root Cause", "## Solution", "## Verification"):
        assert section in body
    assert {p for p in tmp_path.rglob("*") if p.is_file()} == before, "dry-run wrote files"


def test_exit_code_signal_inference_is_rendered(tmp_path, monkeypatch, capsys):
    _prepare_installed_view(monkeypatch, tmp_path)
    monkeypatch.setattr(render, "datetime", _FrozenDateTime)
    source = tmp_path / "signal.json"
    source.write_text(json.dumps(CASES[2][1]), encoding="utf-8")

    assert cli.main(["draft", str(source), "--dry-run"]) == cli.EXIT_OK
    body = _separator_body(capsys.readouterr().out)
    frontmatter = _frontmatter(body)
    assert "exit-code-143" in frontmatter["tags"]
    assert "exit_code=143" in body


def test_sensitive_sentinels_never_appear_in_script_or_cli_output(tmp_path, monkeypatch, capsys):
    _prepare_installed_view(monkeypatch, tmp_path)
    monkeypatch.setattr(render, "datetime", _FrozenDateTime)
    source = tmp_path / "sensitive.json"
    source.write_text(json.dumps(SENSITIVE_PAYLOAD), encoding="utf-8")

    script_out = _run_script_dry_run(monkeypatch, capsys, source)
    assert cli.main(["draft", str(source), "--dry-run"]) == cli.EXIT_OK
    cli_out = capsys.readouterr().out

    assert script_out == cli_out
    raw_values = list(_sentinels().values()) + ["s3cr3tPass", "hunter2secret"]
    for raw in raw_values:
        assert raw not in script_out, raw
        assert raw not in cli_out, raw
    for marker in (
        "[REDACTED_GITHUB_TOKEN]",
        "[REDACTED_URL_CREDENTIAL]",
        "[REDACTED_EMAIL]",
        "[REDACTED_IP]",
        "[REDACTED_PATH]",
        "[REDACTED_CREDENTIAL]",
    ):
        assert marker in cli_out, marker


def test_html_comment_cannot_close_early(tmp_path, monkeypatch, capsys):
    _prepare_installed_view(monkeypatch, tmp_path)
    monkeypatch.setattr(render, "datetime", _FrozenDateTime)
    payload = CASES[4][1]
    source = tmp_path / "comment.json"
    source.write_text(json.dumps(payload), encoding="utf-8")

    assert cli.main(["draft", str(source), "--dry-run"]) == cli.EXIT_OK
    body = _separator_body(capsys.readouterr().out)
    match = re.search(r"<!-- 原始墓碑数据: (.*?) -->", body, re.DOTALL)
    assert match is not None
    comment = match.group(1)
    assert "-->" not in comment
    assert "<!--" not in comment
    assert "\\u002d\\u002d>" in comment
    parsed = json.loads(comment)
    assert "--> injected <script>" in parsed["snippet"]
    assert body.count("原始墓碑数据:") == 1


def test_redaction_happens_before_the_500_char_truncation():
    token = _sentinel_token()
    payload = {"pid": 1, "timestamp": "2026-11-09T00:00:00Z", "reason": "process_crash",
               "snippet": ("x" * 450) + token + ("y" * 100)}
    tombstone = render._parse_tombstone(payload)
    assert len(tombstone["snippet"]) == 500
    assert "ghp_" not in tombstone["snippet"]
    assert "[REDACTED_GITHUB_TOKEN]" in tombstone["snippet"]


def test_ai_hint_default_does_not_touch_the_network(monkeypatch):
    monkeypatch.delenv("MISAKANET_OLLAMA_URL", raising=False)
    calls = []

    def bomb(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("network must not be touched by default")

    monkeypatch.setattr(urllib.request, "urlopen", bomb)
    tombstone = render._parse_tombstone(_base_payload())
    hint = render.generate_ai_hint(tombstone)
    assert "AI 诊断盲盒提示" in hint
    assert calls == []


def test_ai_hint_optional_ollama_branch_uses_injected_url_without_real_network(monkeypatch):
    monkeypatch.setenv("MISAKANET_OLLAMA_URL", "http://127.0.0.1:1")
    seen = []

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return json.dumps({"response": "本地模型提示"}).encode()

    def fake_urlopen(req, timeout=None):
        seen.append((req.full_url, timeout))
        return _Resp()

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    hint = render.generate_ai_hint(render._parse_tombstone(_base_payload()))
    assert hint == "本地模型提示"
    assert seen == [("http://127.0.0.1:1/api/generate", 30)]


def test_installed_fallback_domains_cover_all_rules_and_default(monkeypatch, tmp_path):
    fake_module = tmp_path / "site-packages" / "misakanet" / "tombstone_render.py"
    fake_module.parent.mkdir(parents=True)
    fake_module.write_text("# not a checkout\n", encoding="utf-8")
    monkeypatch.setattr(render, "__file__", str(fake_module))

    canonical = render._canonical_domains()
    assert render.DEFAULT_DOMAIN.lower() in canonical
    for _keyword, domain in render.DOMAIN_RULES:
        assert domain.lower() in canonical
    for (_name, payload, expected_domain) in CASES:
        tombstone = render._parse_tombstone(payload)
        inferred = render._infer_domain(tombstone["reason"], tombstone["snippet"])
        assert inferred == expected_domain
        assert inferred in canonical


def test_parse_tombstone_input_extracts_embedded_json_and_rejects_bad_input():
    payload = _base_payload()
    raw = "fatal-guard: " + json.dumps(payload) + " trailing"
    assert render.parse_tombstone_input(raw)["pid"] == 4242

    with pytest.raises(ValueError, match="输入为空"):
        render.parse_tombstone_input("   \n")
    with pytest.raises(ValueError, match="无法解析输入为 JSON"):
        render.parse_tombstone_input("not json at all")
    with pytest.raises(ValueError, match="也找不到墓碑对象"):
        render.parse_tombstone_input('prefix {"pid": not_json} suffix')


def test_render_draft_returns_filename_and_body_consistent_with_filename():
    filename, body = render.render_draft(_base_payload(), source_file="crash.json")
    assert filename.startswith("draft-") and filename.endswith(".md")
    frontmatter = _frontmatter(body)
    assert frontmatter["tombstone_hash"] in filename
    assert frontmatter["tombstone_ref"] == "crash.json"
    assert filename == filename.lower()
    assert re.fullmatch(r"[a-z0-9-]+\.md", filename)
