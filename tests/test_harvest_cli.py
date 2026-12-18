#!/usr/bin/env python3
"""Tests for misakanet.cli.harvest hardening.

Covers: secret redaction (shared engine + built-in fallback), bounded reading,
non-file path handling, Markdown fence escaping, and safe suggested filenames.
"""
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from misakanet.cli import harvest  # noqa: E402


def _frontmatter(output: str) -> dict:
    match = re.search(r"^---\n(.*?)\n---$", output, re.MULTILINE | re.DOTALL)
    assert match, f"frontmatter block not found in output:\n{output}"
    return json.loads(match.group(1))


def test_harvest_redacts_secrets_in_stdout_and_frontmatter(tmp_path, capsys):
    log = tmp_path / "ghp_1234567890abcdef123456.log"
    log.write_text(
        "INFO starting\n"
        "error: auth failed with ghp_1234567890abcdef123456 at https://admin:hunter2@db.internal\n"
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig\n"
        "  password=hunter2 secret=topsecretvalue\n",
        encoding="utf-8",
    )

    harvest.harvest_from_file(str(log))
    out = capsys.readouterr().out

    secrets = [
        "ghp_1234567890abcdef123456",
        "eyJhbGciOiJIUzI1NiJ9",
        "admin:hunter2",
        "hunter2",
        "topsecretvalue",
    ]
    for secret in secrets:
        assert secret not in out, f"plaintext secret leaked into stdout: {secret}\n{out}"
    assert "[REDACTED:" in out

    # Draft JSON frontmatter must remain valid JSON after redaction.
    fm = _frontmatter(out)
    assert fm["source"] == "harvester"
    assert fm["status"] == "draft"
    for secret in secrets:
        assert secret not in json.dumps(fm)


def test_harvest_fence_escapes_embedded_backticks(tmp_path, capsys):
    log = tmp_path / "tricky.log"
    log.write_text(
        "context with ```` four backticks\n"
        "context with ``` three backticks\n"
        "error: command failed near ```python\n"
        "fatal: closing attempt ```\n",
        encoding="utf-8",
    )

    harvest.harvest_from_file(str(log))
    out = capsys.readouterr().out

    # The Root Cause code block must open with >3 backticks and close with the
    # exact same fence, never letting an embedded ``` close it early.
    lines = out.splitlines()
    root_idx = lines.index("## Root Cause")
    fence = None
    closed_at = None
    for idx in range(root_idx + 1, len(lines)):
        line = lines[idx]
        if fence is None:
            stripped = line.strip()
            if stripped.startswith("```"):
                fence = re.match(r"^(`+)(?:text)?$", stripped)
                assert fence, f"unexpected opening fence: {line!r}"
                fence = fence.group(1)
                assert len(fence) >= 4, f"expected longer fence for embedded backticks, got {fence!r}"
        elif line.strip() == fence:
            closed_at = idx
            break
    assert fence is not None and closed_at is not None, f"unclosed Root Cause fence:\n{out}"
    # Everything up to the real closing fence is inside the block, including
    # the embedded backtick lines.
    inner = "\n".join(lines[root_idx + 2:closed_at])
    assert "```python" in inner
    assert "```` four backticks" in inner
    assert "``` three backticks" in inner
    # The error line is not duplicated in the context block.
    assert inner.count("error: command failed near ```python") == 1


def test_harvest_directory_is_friendly_error_not_exception(tmp_path, capsys):
    harvest.harvest_from_file(str(tmp_path))
    out = capsys.readouterr().out
    assert "Not a regular file" in out
    assert "expected a log file" in out


def test_harvest_bounded_read_truncation(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(harvest, "MAX_LOG_BYTES", 4096)
    log = tmp_path / "big.log"
    payload = b"error: disk full\n" + (b"filler line without error keyword\n" * 1000)
    assert len(payload) > 4096
    log.write_bytes(payload)

    harvest.harvest_from_file(str(log))
    out = capsys.readouterr().out
    assert "truncated to the first 4096 bytes" in out
    assert "disk full" in out


def test_harvest_fallback_redaction_when_shared_engine_unavailable(tmp_path, monkeypatch, capsys):
    # Simulate a standalone wheel install with no `scripts.intake_redact`.
    monkeypatch.setitem(sys.modules, "scripts.intake_redact", None)
    # Build the AWS key at runtime so this test file itself stays clean of a
    # literal secret-shaped token (the repo scanner checks whole-file text).
    aws_key = "AKIA" + "IOSFODNN7EXAMPLE"
    log = tmp_path / "fallback.log"
    log.write_text(
        "error: token ghp_1234567890abcdef123456 rejected\n"
        "error: api sk-1234567890abcdef and Bearer eyJhbGciOiJIUzI1NiJ9 leaked\n"
        f"error: aws {aws_key}\n",
        encoding="utf-8",
    )

    harvest.harvest_from_file(str(log))
    out = capsys.readouterr().out
    for secret in (
        "ghp_1234567890abcdef123456",
        "sk-1234567890abcdef",
        "eyJhbGciOiJIUzI1NiJ9",
        aws_key,
    ):
        assert secret not in out, f"fallback redaction leaked {secret}:\n{out}"
    assert "[REDACTED:" in out
