#!/usr/bin/env python3
"""Offline contract tests for the installed-package `misakanet heal <log|->` CLI.

The network is never touched: `misakanet.remote.call` is stubbed so the real `remote.search`
request construction is exercised (tool name + arguments), and outgoing payloads are inspected
for raw-log leakage. Credential-shaped signatures are generated from parts so this file itself
does not trip secret scanners.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from misakanet import remote  # noqa: E402
from misakanet.cli import heal as heal_mod  # noqa: E402
from misakanet.cli import search as cli  # noqa: E402

RAW_LOG_SENTINEL = "RAW-LOG-EXTRA-SENTINEL-DO-NOT-SEND"
SYNTHETIC_VALUE = "Synthetic" + "TokenValue" + "123456789"


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(["heal", *argv])
    return rc, out.getvalue(), err.getvalue()


def _stub_remote(monkeypatch, handler) -> list[dict]:
    """Replace `remote.call` with a recording stub; return the recorded calls."""
    calls: list[dict] = []

    def fake_call(tool, arguments, *, token="", timeout=30.0, client_id="", endpoint_url=""):
        record = {
            "tool": tool,
            "arguments": json.loads(json.dumps(arguments)),
            "token": token,
            "timeout": timeout,
            "client_id": client_id,
            "endpoint_url": endpoint_url,
        }
        calls.append(record)
        return handler(tool, arguments, record)

    monkeypatch.setattr(remote, "call", fake_call)
    return calls


def _forbid_remote(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def boom(*args, **kwargs):
        calls.append({"args": args, "kwargs": kwargs})
        raise AssertionError("remote.call happened when the CLI should not have called the network")

    monkeypatch.setattr(remote, "call", boom)
    return calls


def _log_file(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "error.log"
    path.write_text(text, encoding="utf-8")
    return path


TWO_ERROR_LOG = (
    f"{RAW_LOG_SENTINEL}\n"
    "ValueError: bad config\n"
    "ConnectionError: connection refused\n"
)


def _matched_handler(title_prefix: str = "LESSON"):
    def handler(tool, arguments, record):
        query = arguments["query"]
        if "ValueError" in query:
            return {"results": [{
                "id": "lesson-valueerror-id",
                "title": f"{title_prefix} ValueError Sentinel",
                "path": "lessons/core/valueerror.md",
                "score": 0.912,
            }]}
        return {"results": [{
            "id": "lesson-connection-id",
            "title": f"{title_prefix} Connection Sentinel",
            "path": "lessons/core/connection.md",
            "score": 0.813,
        }]}
    return handler


# ── AC1: matched main path ───────────────────────────────────────────────────────────────────────

def test_heal_human_matches_two_signatures_and_sends_only_signatures(monkeypatch, tmp_path, capsys):
    log = _log_file(tmp_path, TWO_ERROR_LOG)
    calls = _stub_remote(monkeypatch, _matched_handler())

    rc, out, err = _run([str(log)])

    assert rc == heal_mod.EXIT_OK
    assert "Traceback" not in out + err
    assert "Extracted 2 error signature(s)" in out
    assert "LESSON ValueError Sentinel" in out
    assert "LESSON Connection Sentinel" in out
    assert "lesson-valueerror-id" in out
    assert "lesson-connection-id" in out
    assert "matched=2" in out
    assert len(calls) == 2
    args0 = calls[0]["arguments"]
    args1 = calls[1]["arguments"]
    assert calls[0]["tool"] == "misakanet_search"
    assert calls[1]["tool"] == "misakanet_search"
    assert args0["query"] == "ValueError: bad config"
    assert args1["query"] == "ConnectionError: connection refused"
    for record in calls:
        args = record["arguments"]
        assert args["top"] == 3
        assert args["detail"] == "summary"
        assert args["kind"] == "lessons"
        assert "domain" not in args
        serialized = json.dumps(record, ensure_ascii=False)
        assert RAW_LOG_SENTINEL not in serialized
        assert "error.log" not in serialized


def test_heal_json_is_pure_parseable_report(monkeypatch, tmp_path):
    log = _log_file(tmp_path, TWO_ERROR_LOG)
    _stub_remote(monkeypatch, _matched_handler())

    rc, out, err = _run([str(log), "--json"])

    assert rc == heal_mod.EXIT_OK
    assert err == ""
    assert "Traceback" not in out
    report = json.loads(out)
    assert report["signature_count"] == 2
    assert report["signatures_total"] == 2
    assert report["truncated"] is False
    assert report["matched_count"] == 2
    assert report["uncovered_count"] == 0
    assert report["credential_skipped_count"] == 0
    assert report["backend"] == "hosted"
    assert [entry["status"] for entry in report["results"]] == ["matched", "matched"]
    assert report["results"][0]["lessons"][0]["id"] == "lesson-valueerror-id"
    assert report["results"][1]["lessons"][0]["title"] == "LESSON Connection Sentinel"
    assert RAW_LOG_SENTINEL not in out


def test_heal_forwards_domain_top_token_client_endpoint_timeout(monkeypatch, tmp_path):
    log = _log_file(tmp_path, "ValueError: bad config\n")
    calls = _stub_remote(
        monkeypatch,
        lambda tool, arguments, record: {"results": [{
            "id": "x", "title": "T", "path": "lessons/core/x.md", "score": 0.5,
        }]},
    )

    rc, out, err = _run([
        str(log), "--json", "--domain", "python", "--top", "5",
        "--token", "SYNTHETIC-TOKEN-VALUE", "--client-id", "agent-x",
        "--endpoint", "https://example.test/mcp", "--timeout", "12",
    ])

    assert rc == heal_mod.EXIT_OK
    assert len(calls) == 1
    record = calls[0]
    assert record["arguments"]["domain"] == "python"
    assert record["arguments"]["top"] == 5
    assert record["arguments"]["detail"] == "summary"
    assert record["arguments"]["kind"] == "lessons"
    assert record["token"] == "SYNTHETIC-TOKEN-VALUE"
    assert record["client_id"] == "agent-x"
    assert record["endpoint_url"] == "https://example.test/mcp"
    assert record["timeout"] == 12.0
    assert "SYNTHETIC-TOKEN-VALUE" not in out
    # token/client-id travel through call kwargs (and client_id is injected by remote.call into
    # the real JSON-RPC arguments); the stubbed record keeps them out of the body we inspected here.
    assert json.loads(out)["signature_count"] == 1


def test_heal_reads_stdin_with_dash(monkeypatch, tmp_path):
    calls = _stub_remote(monkeypatch, _matched_handler())
    monkeypatch.setattr(sys, "stdin", io.StringIO(TWO_ERROR_LOG))

    rc, out, err = _run(["-", "--json"])

    assert rc == heal_mod.EXIT_OK
    report = json.loads(out)
    assert report["matched_count"] == 2
    assert [c["arguments"]["query"] for c in calls] == [
        "ValueError: bad config", "ConnectionError: connection refused",
    ]
    assert RAW_LOG_SENTINEL not in json.dumps(calls, ensure_ascii=False)


def test_heal_extracts_the_same_signatures_as_the_reused_extractor(monkeypatch, tmp_path):
    log = _log_file(tmp_path, TWO_ERROR_LOG)
    calls = _stub_remote(monkeypatch, _matched_handler())

    rc, out, err = _run([str(log), "--json"])

    assert rc == heal_mod.EXIT_OK
    expected = [s for s in heal_mod._extract_all_signatures(TWO_ERROR_LOG)
                if len(s.strip()) >= 3]
    assert [c["arguments"]["query"] for c in calls] == expected


# ── AC2: uncovered / credentials / remote errors / bad input ─────────────────────────────────────

def test_heal_reports_uncovered_but_still_rc0(monkeypatch, tmp_path):
    log = _log_file(tmp_path, "ValueError: no lesson for this\n")
    _stub_remote(monkeypatch, lambda tool, arguments, record: {"results": []})

    rc, out, err = _run([str(log), "--json"])

    assert rc == heal_mod.EXIT_OK
    report = json.loads(out)
    assert report["matched_count"] == 0
    assert report["uncovered_count"] == 1
    assert report["results"][0]["status"] == "uncovered"
    assert report["results"][0]["lessons"] == []

    rc, out, err = _run([str(log)])
    assert rc == heal_mod.EXIT_OK
    assert "[uncovered]" in out
    assert "matched=0" in out and "uncovered=1" in out
    assert "Traceback" not in out + err


def test_heal_skips_credential_signature_with_zero_network_and_no_leak(monkeypatch, tmp_path):
    credential_sig = "RuntimeError: upstream 401 Authorization: Bearer " + SYNTHETIC_VALUE
    log = _log_file(tmp_path, f"{credential_sig}\nValueError: ordinary failure\n")
    calls = _stub_remote(monkeypatch, _matched_handler())

    rc, out, err = _run([str(log), "--json"])

    assert rc == heal_mod.EXIT_OK
    assert len(calls) == 1
    assert calls[0]["arguments"]["query"] == "ValueError: ordinary failure"
    assert SYNTHETIC_VALUE not in out
    assert SYNTHETIC_VALUE not in err
    assert SYNTHETIC_VALUE not in json.dumps(calls, ensure_ascii=False)
    report = json.loads(out)
    assert report["credential_skipped_count"] == 1
    statuses = [entry["status"] for entry in report["results"]]
    assert statuses == ["skipped_credential", "matched"]
    skipped = report["results"][0]
    assert SYNTHETIC_VALUE not in json.dumps(skipped, ensure_ascii=False)

    rc, out, err = _run([str(log)])
    assert rc == heal_mod.EXIT_OK
    assert "[skipped: credential-shaped]" in out
    assert "credential_skipped=1" in out
    assert SYNTHETIC_VALUE not in out + err


def test_heal_credential_only_log_never_touches_network(monkeypatch, tmp_path):
    credential_sig = "RuntimeError: rejected token=Bearer " + SYNTHETIC_VALUE
    log = _log_file(tmp_path, credential_sig + "\n")
    calls = _forbid_remote(monkeypatch)

    rc, out, err = _run([str(log), "--json"])

    assert rc in (heal_mod.EXIT_OK, heal_mod.EXIT_NO_SIGNATURES)
    assert calls == []
    assert "AssertionError" not in out + err
    assert "Traceback" not in out + err
    assert SYNTHETIC_VALUE not in out + err
    if out.strip():
        report = json.loads(out)
        assert report["credential_skipped_count"] == 1
        assert report["matched_count"] == 0


def test_heal_remote_error_is_rc2_no_traceback_no_fake_matches(monkeypatch, tmp_path):
    log = _log_file(tmp_path, "ValueError: bad config\n")

    def raise_remote(tool, arguments, record):
        raise remote.RemoteError("endpoint unreachable")

    _stub_remote(monkeypatch, raise_remote)

    rc, out, err = _run([str(log)])
    assert rc == heal_mod.EXIT_ERROR
    assert "endpoint unreachable" in err
    assert "Traceback" not in out + err
    assert "matched=1" not in out
    assert "LESSON" not in out

    rc, out, err = _run([str(log), "--json"])
    assert rc == heal_mod.EXIT_ERROR
    assert "endpoint unreachable" in err
    assert "Traceback" not in out + err
    payload = json.loads(out)
    assert set(payload) == {"error", "code"}
    assert payload["code"] == "remote_error"
    assert "endpoint unreachable" in payload["error"]
    assert "results" not in payload and "matched_count" not in payload


def test_heal_structured_endpoint_error_is_rc2_fail_closed(monkeypatch, tmp_path):
    log = _log_file(tmp_path, "ValueError: bad config\n")
    _stub_remote(
        monkeypatch,
        lambda tool, arguments, record: {"results": [], "error": "query is required",
                                         "code": "invalid_query"},
    )

    rc, out, err = _run([str(log), "--json"])
    assert rc == heal_mod.EXIT_ERROR
    payload = json.loads(out)
    assert payload == {"error": "query is required [invalid_query]", "code": "remote_error"}
    assert "Traceback" not in out + err


@pytest.mark.parametrize("content", ["", "   \n\n"])
def test_heal_empty_log_runs_zero_network_rc2(monkeypatch, tmp_path, content):
    log = _log_file(tmp_path, content)
    calls = _forbid_remote(monkeypatch)

    rc, out, err = _run([str(log), "--json"])

    assert rc == heal_mod.EXIT_ERROR
    assert calls == []
    assert "Traceback" not in out + err
    assert json.loads(out)["code"] == "log_unreadable"


def test_heal_no_signatures_is_rc1_for_short_only_log(monkeypatch, tmp_path):
    log = _log_file(tmp_path, "x\n")
    calls = _forbid_remote(monkeypatch)

    rc, out, err = _run([str(log)])

    assert rc == heal_mod.EXIT_NO_SIGNATURES
    assert calls == []
    assert "no valid error patterns" in err
    assert "Traceback" not in out + err

    rc, out, err = _run([str(log), "--json"])
    assert rc == heal_mod.EXIT_NO_SIGNATURES
    assert calls == []
    assert json.loads(out)["code"] == "no_signatures"
    assert "Traceback" not in out + err


def test_heal_missing_file_and_directory_are_rc2_zero_network(monkeypatch, tmp_path):
    calls = _forbid_remote(monkeypatch)

    rc, out, err = _run([str(tmp_path / "missing.log"), "--json"])
    assert rc == heal_mod.EXIT_ERROR
    assert calls == []
    payload = json.loads(out)
    assert payload["code"] == "log_unreadable"
    assert "Traceback" not in out + err

    rc, out, err = _run([str(tmp_path), "--json"])
    assert rc == heal_mod.EXIT_ERROR
    assert calls == []
    assert json.loads(out)["code"] == "log_unreadable"
    assert "Traceback" not in out + err


@pytest.mark.parametrize("argv", [
    [],
    [""],
    ["--top", "0", "x.log"],
    ["--top", "11", "x.log"],
    ["--top", "abc", "x.log"],
    ["--timeout", "0", "x.log"],
    ["--timeout", "121", "x.log"],
    ["--timeout", "nan", "x.log"],
    ["--domain", "bad\n", "x.log"],
    ["--domain", "has space", "x.log"],
    ["x.log", "--endpoint", "ftp://example.test/mcp"],
    ["x.log", "--endpoint", "not-a-url"],
])
def test_heal_rejects_bad_arguments_rc2_zero_network(monkeypatch, argv):
    calls = _forbid_remote(monkeypatch)

    rc, out, err = _run(argv)

    assert rc == heal_mod.EXIT_ERROR
    assert calls == []
    assert err.strip()
    assert "Traceback" not in out + err


# ── AC3: local regression / package entry / no repo writes ───────────────────────────────────────

def test_heal_cli_never_imports_local_engine(monkeypatch, tmp_path):
    import builtins

    log = _log_file(tmp_path, "ValueError: bad config\n")
    _stub_remote(monkeypatch, _matched_handler())
    monkeypatch.delitem(sys.modules, "misakanet.search.engine", raising=False)
    real_import = builtins.__import__
    engine_imports: list[str] = []

    def guarded_import(name, *args, **kwargs):
        if name == "misakanet.search.engine" or name.startswith("misakanet.search.engine."):
            engine_imports.append(name)
            raise AssertionError("remote heal path must not import the local search engine")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    rc, out, err = _run([str(log), "--json"])

    assert rc == heal_mod.EXIT_OK
    assert engine_imports == []


def test_heal_writes_no_files_in_cwd(monkeypatch, tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    log = tmp_path / "error.log"
    log.write_text(TWO_ERROR_LOG, encoding="utf-8")
    _stub_remote(monkeypatch, _matched_handler())
    monkeypatch.chdir(work)

    def snapshot() -> list[str]:
        return sorted(p.as_posix() for p in tmp_path.rglob("*"))

    before = snapshot()
    rc, out, err = _run([str(log), "--json"])
    after = snapshot()

    assert rc == heal_mod.EXIT_OK
    assert before == after


def test_heal_caps_remote_calls_and_reports_truncation(monkeypatch, tmp_path):
    lines = [f"ValueError: cap-signature-{i:02d}\n" for i in range(10)]
    log = _log_file(tmp_path, "".join(lines))
    calls = _stub_remote(monkeypatch, _matched_handler())

    rc, out, err = _run([str(log), "--json"])

    assert rc == heal_mod.EXIT_OK
    assert len(calls) == heal_mod.MAX_REMOTE_SIGNATURES
    report = json.loads(out)
    assert report["signature_count"] == heal_mod.MAX_REMOTE_SIGNATURES
    assert report["signatures_total"] == 10
    assert report["truncated"] is True
    assert report["matched_count"] == heal_mod.MAX_REMOTE_SIGNATURES


def test_heal_help_and_search_help_mention_heal_without_network(monkeypatch):
    calls = _forbid_remote(monkeypatch)

    rc, out, err = _run(["--help"])
    assert rc == 0
    assert "misakanet heal" in out
    assert "--json" in out and "--top" in out and "--timeout" in out
    assert calls == []

    out_buf, err_buf = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli.main(["--help"])
    assert rc == 0
    assert "misakanet heal" in out_buf.getvalue()
    assert calls == []


def test_package_main_forwards_heal_to_run_heal_cli(monkeypatch):
    import misakanet.__main__ as entry

    seen: list[list[str]] = []
    monkeypatch.setattr(heal_mod, "run_heal_cli", lambda argv: seen.append(list(argv)) or 0)

    rc = entry.main(["heal", "error.log", "--json"])

    assert rc == 0
    assert seen == [["error.log", "--json"]]
