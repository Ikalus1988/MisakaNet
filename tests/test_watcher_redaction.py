"""Watcher drafts must be redacted before they are stored (2026-12-27 scan B1).

`extract_lesson_draft` used to copy error context, the file name and the source path
straight into the draft, including into the CLI's `--output` file. A failure log with a
GitHub token / API key / Bearer header / credential URL / PEM block / home path became a
draft that retained all of it. These tests pin the positive and negative sides:

* secrets of every common family do not survive into `extract_lesson_draft`, the
  `process_file` result (draft *and* failures), or the CLI's saved draft file;
* the built-in fallback covers the wheel case where `scripts.intake_redact` is absent;
* ordinary, secret-free context and the draft schema are preserved.
"""
from __future__ import annotations

import json
import sys

import pytest

from misakanet.watcher import extract_lesson_draft, process_file, run_extract

GITHUB_TOKEN = "ghp_" + "A" * 36
GITHUB_PAT = "github_pat_" + "B" * 30
API_KEY = "sk-" + "abcdefghijklmnopqrstuvwx"
BEARER = "Bearer " + "eyJhbGciOiJIUzI1NiJ9." + "payload." + "sig"
URL_CREDENTIAL = "https://admin:" + "hunter2" + "@db.internal"
PEM_LINES = [
    "-----BEGIN " + "PRIVATE KEY-----",
    "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC",
    "-----END " + "PRIVATE KEY-----",
]


def _failure(context: list[str], line: str = "error: failure") -> list[dict]:
    return [{
        "line_no": 2,
        "line": line,
        "context": context,
        "pattern": "error",
    }]


def _frontmatter(draft: str) -> dict:
    parts = draft.split("---")
    assert len(parts) >= 3, draft
    return json.loads(parts[1])


def test_extract_lesson_draft_redacts_all_secret_families():
    failures = _failure([
        f"error: auth failed using {GITHUB_TOKEN}",
        f"error: other token {GITHUB_PAT} and {API_KEY}",
        f"Authorization: {BEARER} for {URL_CREDENTIAL}",
        *PEM_LINES,
    ])
    draft = extract_lesson_draft("/home/alice/secret-error.log", "content", failures)

    leaked = [
        GITHUB_TOKEN,
        GITHUB_PAT,
        API_KEY,
        "eyJhbGciOiJIUzI1NiJ9",
        "hunter2",
        "admin:",
        "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC",
        "/home/alice",
        "alice",
    ]
    for secret in leaked:
        assert secret not in draft, f"plaintext leaked into draft: {secret}\n{draft}"
    assert "[REDACTED:" in draft or "<PATH>" in draft

    # Negative control: non-secret context and draft schema survive redaction.
    assert "auth failed using" in draft
    meta = _frontmatter(draft)
    assert meta["status"] == "draft"
    assert meta["source"] == "memory-dump-watcher"
    assert meta["tags"] == ["watcher", "auto-extracted"]
    assert "secret error" in meta["title"]
    for section in ("## Problem", "### Error Context", "## Root Cause", "## Solution",
                    "## Verification", "## Notes"):
        assert section in draft


def test_extract_lesson_draft_preserves_normal_context():
    context = [
        "permission denied while reading application config",
        "error: network timeout after 30 seconds",
    ]
    draft = extract_lesson_draft("/tmp/error-log.md", "content", _failure(context))

    for line in context:
        assert line in draft, f"ordinary context line was lost:\n{draft}"
    assert "error-log.md" in draft
    meta = _frontmatter(draft)
    assert meta["title"] == "Fix: error log"
    assert "Auto-extracted from:" in draft


def test_process_file_redacts_draft_and_failures(tmp_path):
    log = tmp_path / "crash-log.md"
    log.write_text(
        "normal context line\n"
        f"debug credential: {GITHUB_TOKEN}\n"
        f"error: request failed for {URL_CREDENTIAL}\n"
        "normal tail line\n"
        + "filler text without any failure words\n" * 10,
        encoding="utf-8",
    )

    result = process_file(str(log))

    assert result["status"] == "extracted", result
    blob = json.dumps(result, ensure_ascii=False)
    for secret in (GITHUB_TOKEN, "hunter2", "admin:"):
        assert secret not in blob, f"plaintext leaked into process_file result: {secret}"
    assert "[REDACTED:" in result["draft"]
    assert "normal context line" in result["draft"]
    assert "normal tail line" in result["draft"]


def test_cli_output_file_is_redacted(tmp_path, capsys):
    log = tmp_path / "crash-log.md"
    log.write_text(
        "normal context line\n"
        f"debug credential: {GITHUB_TOKEN}\n"
        f"error: request failed for {URL_CREDENTIAL}\n"
        "normal tail line\n"
        + "filler text without any failure words\n" * 10,
        encoding="utf-8",
    )
    outdir = tmp_path / "out"

    with pytest.raises(SystemExit) as exc:
        run_extract(["--file", str(log), "--output", str(outdir)])
    assert exc.value.code == 0

    saved = outdir / "crash-log-draft.md"
    assert saved.is_file(), list(outdir.iterdir())
    text = saved.read_text(encoding="utf-8")
    for secret in (GITHUB_TOKEN, "hunter2", "admin:"):
        assert secret not in text
        assert secret not in capsys.readouterr().out
    assert "[REDACTED:" in text
    assert "normal tail line" in text


def test_secret_filename_is_redacted_in_draft_and_output_name(tmp_path):
    log = tmp_path / (GITHUB_TOKEN + ".md")
    log.write_text(
        "normal context line\n"
        f"error: request failed with {GITHUB_TOKEN}\n"
        "normal tail line\n"
        + "filler text without any failure words\n" * 10,
        encoding="utf-8",
    )
    outdir = tmp_path / "out"

    with pytest.raises(SystemExit) as exc:
        run_extract(["--file", str(log), "--output", str(outdir)])
    assert exc.value.code == 0

    outputs = list(outdir.iterdir())
    assert len(outputs) == 1, outputs
    assert GITHUB_TOKEN not in outputs[0].name, outputs[0].name
    text = outputs[0].read_text(encoding="utf-8")
    assert GITHUB_TOKEN not in text


def test_watcher_fallback_redaction_when_shared_engine_unavailable(monkeypatch):
    monkeypatch.setitem(sys.modules, "scripts.intake_redact", None)
    failures = _failure([
        f"error: auth failed using {GITHUB_TOKEN}",
        f"error: other token {GITHUB_PAT} and {API_KEY}",
        f"Authorization: {BEARER} for {URL_CREDENTIAL}",
        *PEM_LINES,
    ])

    draft = extract_lesson_draft("/home/alice/secret-error.log", "content", failures)

    for secret in (
        GITHUB_TOKEN,
        GITHUB_PAT,
        API_KEY,
        "eyJhbGciOiJIUzI1NiJ9",
        "hunter2",
        "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC",
        "/home/alice",
    ):
        assert secret not in draft, f"fallback redaction leaked {secret}:\n{draft}"
    assert "[REDACTED:" in draft
    assert "auth failed using" in draft
