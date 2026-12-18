#!/usr/bin/env python3
"""Bounds and credential guards for the heal CLI (`misakanet/cli/heal.py`).

Two defects are pinned here:

1. `--heal --write` only refused four fixed-length token shapes. Real logs carry Bearer
   tokens, AWS keys, Slack tokens, URL userinfo, `password=`/`--password` arguments, variable
   length `sk-`/`gh?_`/`github_pat_` keys, and PEM headers — those used to land verbatim in
   `tests/fixtures/openclaw/unmatched_*.log`, one `git add` from publication.
2. `_read_log` called `readlines()` without a bound, decoded with the platform locale, and
   opened directories without checking `is_file()` (raising `IsADirectoryError`).

All fixture writes happen under `tmp_path` (cwd is moved there); nothing here may touch the
checkout's `tests/fixtures/`.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from misakanet.cli import heal as heal_mod  # noqa: E402

# Synthetic credentials are built from parts at runtime so the source lines themselves do not
# match gitleaks rules (same convention as the repository's other planted fixtures; see
# .gitleaks.toml — value-shaped exemptions are not allowed, build from parts is).
_BEARER_TOKEN = "abcdef" + "ghijklmnop" + "123456"
_BEARER_SHORT = "tok_" + "abcdefghijklmnop"
_AWS_KEY = "AKIA" + "IOSFODNN7EXAMPLE"
_ASIA_KEY = "ASIA" + "IOSFODNN7EXAMPLE"
_SLACK_B = "xoxb-" + "1234567890-" + "abcdefghijk"
_SLACK_P = "xoxp-" + "1234567890-" + "abcdefghijk"
_URL_PASSWORD = "hunter2"
_PASSWORD = "Super" + "Secret" + "123"
_REQUEST_TOKEN = "abcdef" + "123456"
_CLI_PASSWORD = "hunter2"
_OPENAI_KEY = "sk-" + "proj-" + "abcdefghijklmnop" + "123456"
_STRIPE_KEY = "sk_" + "live_" + "abcdefghijklmnop" + "123456"
_GH_TOKEN = "gho_" + "abcdefghijklmnopqrst"
_GH_PAT = "github_pat_" + "abcdefghijklmnopqrstuvwxyz" + "012345"
_PEM_RSA = "-----BEGIN " + "RSA PRIVATE KEY-----"
_PEM_OPENSSH = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"

CREDENTIAL_SIGNATURES = [
    f"RuntimeError: upstream 401 Authorization: Bearer {_BEARER_TOKEN}",
    f"RuntimeError: upstream rejected Bearer {_BEARER_SHORT}",
    f"RuntimeError: AWS access key {_AWS_KEY} denied",
    f"RuntimeError: temporary key {_ASIA_KEY} rejected",
    f"RuntimeError: slack {_SLACK_B} rejected",
    f"RuntimeError: slack {_SLACK_P} rejected",
    f"RuntimeError: fetch https://alice:{_URL_PASSWORD}@example.com/repo failed",
    f"RuntimeError: config password={_PASSWORD} rejected",
    f"RuntimeError: request token={_REQUEST_TOKEN} failed",
    f"RuntimeError: arg --password {_CLI_PASSWORD} rejected",
    f"RuntimeError: model {_OPENAI_KEY} denied",
    f"RuntimeError: stripe key {_STRIPE_KEY} denied",
    f"RuntimeError: github {_GH_TOKEN} denied",
    f"RuntimeError: github {_GH_PAT} denied",
    f"RuntimeError: key {_PEM_RSA} leaked",
    f"RuntimeError: key {_PEM_OPENSSH} leaked",
]


def _isolate_corpus(monkeypatch, tmp_path):
    """Empty corpus + cwd in tmp_path so every signature is unmatched and writes stay isolated."""
    from misakanet.search import engine as engine_mod

    monkeypatch.setattr(engine_mod, "_load_docs", lambda *a, **k: [])
    monkeypatch.setattr(engine_mod, "_rank_docs", lambda *a, **k: [])
    monkeypatch.setattr(engine_mod, "_format_output", lambda *a, **k: None)
    monkeypatch.setattr(engine_mod, "_show_timing", lambda *a, **k: None)
    monkeypatch.chdir(tmp_path)


@pytest.mark.parametrize("signature", CREDENTIAL_SIGNATURES)
def test_credential_signatures_are_detected(signature):
    assert heal_mod._looks_like_credential(signature), (
        f"credential shape was not detected: {signature!r}"
    )


def test_ordinary_error_lines_are_not_flagged():
    for benign in (
        "ValueError: invalid port number",
        "RuntimeError: probe-unmatched-signature-xyz",
        "ConnectionRefusedError: [Errno 111] Connection refused",
        "OSError: [Errno 2] No such file or directory: '/tmp/x'",
    ):
        assert not heal_mod._looks_like_credential(benign), benign


@pytest.mark.parametrize("signature", CREDENTIAL_SIGNATURES)
def test_heal_write_refuses_credential_signatures(monkeypatch, tmp_path, signature):
    _isolate_corpus(monkeypatch, tmp_path)

    heal_mod.heal(signature + "\n", write_fixtures=True)

    written = list((tmp_path / "tests" / "fixtures" / "openclaw").glob("unmatched_*.log"))
    assert written == [], f"a credential-shaped signature reached a fixture: {signature!r} -> {written}"


def test_heal_write_still_writes_benign_signature_with_lf(monkeypatch, tmp_path):
    _isolate_corpus(monkeypatch, tmp_path)
    signature = "RuntimeError: probe-unmatched-signature-xyz"

    heal_mod.heal(signature + "\n", write_fixtures=True)

    written = list((tmp_path / "tests" / "fixtures" / "openclaw").glob("unmatched_*.log"))
    assert len(written) == 1, "a benign unmatched signature must still produce its fixture"
    raw = written[0].read_bytes()
    assert raw == (signature + "\n").encode("utf-8"), raw
    assert b"\r\n" not in raw, "fixture must be written with newline=\\n"


def test_read_log_on_directory_returns_empty_instead_of_raising(tmp_path, capsys):
    result = heal_mod._read_log(str(tmp_path))

    assert result == "", "a directory is not a log file and must yield empty text"
    assert "not a readable file" in capsys.readouterr().err


def test_read_log_on_missing_file_returns_empty(tmp_path):
    assert heal_mod._read_log(str(tmp_path / "does-not-exist.log")) == ""


def test_read_log_tail_is_byte_bounded(monkeypatch, tmp_path):
    monkeypatch.setattr(heal_mod, "MAX_LOG_BYTES", 4096)
    log = tmp_path / "big.log"
    early = "EARLY_MARKER_SHOULD_NOT_BE_READ\n"
    late = "TAIL_MARKER_LINE\n"
    # The marker sits far beyond the 4 KiB tail window, with a long padding line in between.
    log.write_text(early + ("x" * 20000) + "\n" + late, encoding="utf-8")

    result = heal_mod._read_log(str(log))

    assert "EARLY_MARKER_SHOULD_NOT_BE_READ" not in result
    assert late.strip() in result
    assert len(result.encode("utf-8")) <= 4096, (
        f"tail read returned {len(result.encode('utf-8'))} bytes for a 4096-byte bound"
    )


def test_read_log_tail_keeps_last_200_lines(monkeypatch, tmp_path):
    log = tmp_path / "lines.log"
    lines = [f"line-{i:04d}\n" for i in range(500)]
    log.write_text("".join(lines), encoding="utf-8")

    result = heal_mod._read_log(str(log))

    out_lines = result.splitlines()
    assert len(out_lines) == 200
    assert out_lines[0] == "line-0300"
    assert out_lines[-1] == "line-0499"


def test_read_log_stdin_is_line_and_byte_bounded(monkeypatch, capsys):
    import io

    monkeypatch.setattr(heal_mod, "MAX_LOG_BYTES", 4096)
    monkeypatch.setattr(sys, "stdin", io.StringIO("".join(f"stdin-{i:04d}\n" for i in range(500))))

    result = heal_mod._read_log()

    out_lines = result.splitlines()
    assert len(out_lines) == 200
    assert out_lines[0] == "stdin-0300"
    assert out_lines[-1] == "stdin-0499"
    assert len(result.encode("utf-8")) <= 4096
