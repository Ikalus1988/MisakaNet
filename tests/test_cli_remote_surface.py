#!/usr/bin/env python3
"""Installed-package CLI remote surface: search filters + `misakanet get` (2026-12-23).

Everything here is offline: `urllib.request.urlopen` is stubbed and we assert the actual JSON-RPC
body (`method`, `params.name`, `params.arguments`), headers and timeout, plus the exit-code discipline
(0 ok / 1 no match or lesson_not_found / 2 usage, structured error or transport failure).
"""
from __future__ import annotations

import contextlib
import importlib.metadata
import io
import json
import sys
import tomllib
import urllib.error
import uuid
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from misakanet import remote  # noqa: E402
from misakanet.cli import search as cli  # noqa: E402

SYNTHETIC_TOKEN = f"mcp_{uuid.uuid4().hex}"


class _Reply:
    status = 200

    def __init__(self, payload: dict, status: int = 200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self, size: int = -1) -> bytes:
        if size is None or size < 0:
            return self._body
        return self._body[:size]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _stub_payload(monkeypatch, payload: dict, status: int = 200) -> dict:
    seen: dict = {"calls": 0}

    def fake_urlopen(request, timeout=None):
        seen["calls"] += 1
        seen["url"] = request.full_url
        seen["headers"] = {k.lower(): v for k, v in request.header_items()}
        seen["body"] = json.loads(request.data.decode("utf-8"))
        seen["timeout"] = timeout
        return _Reply(payload, status=status)

    monkeypatch.setattr(remote.urllib.request, "urlopen", fake_urlopen)
    return seen


def _forbid_network(monkeypatch) -> dict:
    calls: dict = {"calls": 0}

    def boom(*args, **kwargs):
        calls["calls"] += 1
        raise AssertionError("a network call happened when the CLI should have failed locally")

    monkeypatch.setattr(remote.urllib.request, "urlopen", boom)
    return calls


def _run(argv: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


def _ok_search(results: list | None = None) -> dict:
    return {"result": {"structuredContent": {"results": results or [], "voice": "lesson-found"}}}


def _ok_get(**fields) -> dict:
    return {"result": {"structuredContent": dict(fields)}}


# ── remote-level request construction ───────────────────────────────────────────────────────────

def _pyproject_version() -> str:
    with (REPO / "pyproject.toml").open("rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def test_remote_search_default_arguments_are_only_query_and_top(monkeypatch):
    seen = _stub_payload(monkeypatch, _ok_search())
    remote.search("boom", top=3)
    body = seen["body"]
    assert body["jsonrpc"] == "2.0"
    assert body["method"] == "tools/call"
    assert body["params"]["name"] == "misakanet_search"
    assert body["params"]["arguments"] == {"query": "boom", "top": 3}
    assert seen["url"] == remote.DEFAULT_ENDPOINT
    assert seen["timeout"] == 30.0
    assert seen["headers"]["mcp-protocol-version"] == remote.PROTOCOL_VERSION
    assert seen["headers"]["origin"] == remote.ORIGIN


def test_remote_headers_report_installed_package_version_not_dev(monkeypatch):
    expected = _pyproject_version()
    monkeypatch.delenv("MISAKANET_CLI_VERSION", raising=False)
    monkeypatch.setattr(importlib.metadata, "version", lambda name: expected)
    seen = _stub_payload(monkeypatch, _ok_search())
    remote.search("boom")
    assert seen["headers"]["user-agent"] == f"misakanet-cli/{expected}"
    assert seen["headers"]["user-agent"] != "misakanet-cli/dev"
    assert seen["headers"]["x-misakanet-agent"] == "misakanet-cli"
    assert seen["headers"]["x-misakanet-version"] == expected


def test_misakanet_cli_version_env_overrides_ua_and_headers(monkeypatch):
    monkeypatch.setenv("MISAKANET_CLI_VERSION", "9.9.9-custom")

    def should_not_be_needed(name):
        raise AssertionError("env override must win over package metadata")

    monkeypatch.setattr(importlib.metadata, "version", should_not_be_needed)
    seen = _stub_payload(monkeypatch, _ok_search())
    remote.search("boom")
    assert seen["headers"]["user-agent"] == "misakanet-cli/9.9.9-custom"
    assert seen["headers"]["x-misakanet-agent"] == "misakanet-cli"
    assert seen["headers"]["x-misakanet-version"] == "9.9.9-custom"


def test_remote_cli_version_falls_back_to_package_attr_then_dev(monkeypatch):
    import misakanet

    monkeypatch.delenv("MISAKANET_CLI_VERSION", raising=False)

    def missing(name):
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    monkeypatch.setattr(misakanet, "__version__", "1.2.3", raising=False)
    assert remote._cli_version() == "1.2.3"
    monkeypatch.setattr(misakanet, "__version__", "", raising=False)
    assert remote._cli_version() == "dev"


def test_remote_search_sends_filters_and_timeout_with_token_in_header_only(monkeypatch):
    seen = _stub_payload(monkeypatch, _ok_search())
    remote.search("boom", top=3, domain="python", detail="summary", kind="lessons",
                  timeout=7, token=SYNTHETIC_TOKEN, client_id="agent-a")
    body = seen["body"]
    args = body["params"]["arguments"]
    assert body["params"]["name"] == "misakanet_search"
    assert args["query"] == "boom"
    assert args["top"] == 3
    assert args["domain"] == "python"
    assert args["detail"] == "summary"
    assert args["kind"] == "lessons"
    assert args["client_id"] == "agent-a"
    assert seen["timeout"] == 7.0
    assert seen["headers"]["authorization"] == f"Bearer {SYNTHETIC_TOKEN}"
    assert SYNTHETIC_TOKEN not in json.dumps(body)


def test_remote_search_omits_none_and_empty_optional_fields(monkeypatch):
    seen = _stub_payload(monkeypatch, _ok_search())
    remote.search("boom", top=2, domain=None, detail="", kind=None)
    assert seen["body"]["params"]["arguments"] == {"query": "boom", "top": 2}


def test_remote_get_lesson_sends_id_or_path_under_the_right_key(monkeypatch):
    seen = _stub_payload(monkeypatch, _ok_get(path="lessons/core/x.md", content="BODY"))
    remote.get_lesson(id="some-id")
    body = seen["body"]
    assert body["method"] == "tools/call"
    assert body["params"]["name"] == "misakanet_get_lesson"
    assert body["params"]["arguments"] == {"id": "some-id"}
    assert seen["headers"]["origin"] == remote.ORIGIN
    assert seen["headers"]["mcp-protocol-version"] == remote.PROTOCOL_VERSION

    seen = _stub_payload(monkeypatch, _ok_get(path="lessons/core/x.md", content="BODY"))
    remote.get_lesson(path="lessons/core/x.md", timeout=5, token=SYNTHETIC_TOKEN)
    args = seen["body"]["params"]["arguments"]
    assert seen["body"]["params"]["name"] == "misakanet_get_lesson"
    assert args == {"path": "lessons/core/x.md"}
    assert seen["timeout"] == 5.0
    assert seen["headers"]["authorization"] == f"Bearer {SYNTHETIC_TOKEN}"
    assert SYNTHETIC_TOKEN not in json.dumps(seen["body"])


def test_remote_get_lesson_positional_reference_classifies_path_vs_id(monkeypatch):
    seen = _stub_payload(monkeypatch, _ok_get(content="BODY"))
    remote.get_lesson("lessons/core/x.md")
    assert seen["body"]["params"]["arguments"] == {"path": "lessons/core/x.md"}

    seen = _stub_payload(monkeypatch, _ok_get(content="BODY"))
    remote.get_lesson("some-id")
    assert seen["body"]["params"]["arguments"] == {"id": "some-id"}

    with pytest.raises(ValueError):
        remote.get_lesson(id="a", path="b")
    with pytest.raises(ValueError):
        remote.get_lesson("")


# ── CLI search ──────────────────────────────────────────────────────────────────────────────────

def test_cli_search_json_forwards_all_filters(monkeypatch):
    fake_payload = {
        "results": [{"id": "x", "title": "T", "path": "lessons/core/x.md"}],
        "detail": "summary",
        "kind": "lessons",
        "query": "x",
    }
    seen = _stub_payload(monkeypatch, {"result": {"structuredContent": fake_payload}})
    rc, out, err = _run(["--json", "--domain", "python", "--detail", "summary",
                         "--kind", "lessons", "--top", "40", "x"])
    assert rc == cli.EXIT_OK
    assert err == ""
    args = seen["body"]["params"]["arguments"]
    assert seen["body"]["params"]["name"] == "misakanet_search"
    assert args["query"] == "x"
    assert args["top"] == 40
    assert args["domain"] == "python"
    assert args["detail"] == "summary"
    assert args["kind"] == "lessons"
    assert json.loads(out) == fake_payload


def test_cli_search_human_summary_prints_domain_tags_problem_and_fix(monkeypatch):
    _stub_payload(monkeypatch, _ok_search([{
        "title": "Hermes State Database Lock",
        "path": "hermes-db-lock",
        "score": 0.905,
        "domain": "DOMAIN-SENTINEL",
        "tags": ["TAG-SENTINEL-1", "TAG-SENTINEL-2"],
        "problem": "PROBLEM-SENTINEL",
        "fix": "FIX-SENTINEL",
        "content": "SHOULD-NOT-BE-PRINTED",
    }]))
    rc, out, err = _run(["--detail", "summary", "--domain", "python", "database is locked"])
    assert rc == cli.EXIT_OK
    assert err == ""
    assert "Hermes State Database Lock" in out
    assert "0.905" in out
    assert "hermes-db-lock" in out
    assert "domain=DOMAIN-SENTINEL" in out
    assert "TAG-SENTINEL-1" in out and "TAG-SENTINEL-2" in out
    assert "problem: PROBLEM-SENTINEL" in out
    assert "fix: FIX-SENTINEL" in out
    assert "SHOULD-NOT-BE-PRINTED" not in out
    assert "Traceback" not in out + err


def test_cli_search_compact_human_output_keeps_title_and_path_only(monkeypatch):
    _stub_payload(monkeypatch, _ok_search([{
        "title": "T", "path": "lessons/core/x.md", "score": 1.0,
        "domain": "python", "problem": "P", "fix": "F",
    }]))
    rc, out, err = _run(["x"])
    assert rc == cli.EXIT_OK
    assert "1. T" in out and "lessons/core/x.md" in out
    assert "domain=" not in out and "fix:" not in out


@pytest.mark.parametrize("argv", [
    ["--top", "0", "x"],
    ["--top", "41", "x"],
    ["--top", "abc", "x"],
    ["--detail", "bad", "x"],
    ["--kind", "bad", "x"],
    ["--timeout", "0", "x"],
    ["--timeout", "999", "x"],
    ["--timeout", "nan", "x"],
    ["--domain", "bad\n", "x"],
    ["--domain", "", "x"],
    ["--domain", "has space", "x"],
])
def test_cli_search_rejects_bad_arguments_with_rc2_and_zero_network(monkeypatch, argv):
    calls = _forbid_network(monkeypatch)
    rc, out, err = _run(argv)
    assert rc == cli.EXIT_ERROR
    assert err.strip()
    assert "Traceback" not in out + err
    assert calls["calls"] == 0


def test_cli_search_structured_error_is_exit_2_not_no_match(monkeypatch):
    payload = {"results": [], "error": "query is required", "code": "invalid_query"}
    _stub_payload(monkeypatch, {"result": {"structuredContent": payload}})
    rc, out, err = _run(["x"])
    assert rc == cli.EXIT_ERROR
    assert "query is required" in err and "invalid_query" in err
    assert out == ""


# ── CLI get ─────────────────────────────────────────────────────────────────────────────────────

def test_cli_get_json_by_id_sends_id_and_prints_pure_json(monkeypatch):
    payload = {"path": "lessons/core/x.md", "content": "LINE-1\nLINE-2", "truncated": False}
    seen = _stub_payload(monkeypatch, _ok_get(**payload))
    rc, out, err = _run(["get", "some-id", "--json"])
    assert rc == cli.EXIT_OK
    assert err == ""
    assert seen["body"]["params"]["name"] == "misakanet_get_lesson"
    assert seen["body"]["params"]["arguments"] == {"id": "some-id"}
    assert json.loads(out) == payload


def test_cli_get_human_by_path_sends_path_and_prints_path_and_content(monkeypatch):
    payload = {"path": "lessons/core/x.md", "content": "CONTENT-SENTINEL\nsecond line"}
    seen = _stub_payload(monkeypatch, _ok_get(**payload))
    rc, out, err = _run(["get", "lessons/core/x.md"])
    assert rc == cli.EXIT_OK
    assert err == ""
    assert seen["body"]["params"]["arguments"] == {"path": "lessons/core/x.md"}
    assert "lessons/core/x.md" in out
    assert "CONTENT-SENTINEL" in out and "second line" in out


def test_cli_get_explicit_id_and_path_flags_force_the_key(monkeypatch):
    seen = _stub_payload(monkeypatch, _ok_get(content="BODY"))
    rc, out, err = _run(["get", "--id", "lessons/looks-like/path.md"])
    assert rc == cli.EXIT_OK
    assert seen["body"]["params"]["arguments"] == {"id": "lessons/looks-like/path.md"}

    seen = _stub_payload(monkeypatch, _ok_get(content="BODY"))
    rc, out, err = _run(["get", "--path", "some-id-not-a-path"])
    assert rc == cli.EXIT_OK
    assert seen["body"]["params"]["arguments"] == {"path": "some-id-not-a-path"}


def test_cli_get_token_goes_in_header_and_timeout_is_forwarded(monkeypatch):
    seen = _stub_payload(monkeypatch, _ok_get(content="BODY"))
    rc, out, err = _run(["get", "some-id", "--timeout", "12", "--token", SYNTHETIC_TOKEN,
                         "--client-id", "agent-b", "--endpoint", "https://example.test/mcp"])
    assert rc == cli.EXIT_OK
    assert seen["url"] == "https://example.test/mcp"
    assert seen["timeout"] == 12.0
    assert seen["headers"]["authorization"] == f"Bearer {SYNTHETIC_TOKEN}"
    assert SYNTHETIC_TOKEN not in json.dumps(seen["body"])
    assert seen["body"]["params"]["arguments"]["client_id"] == "agent-b"


def test_cli_get_truncated_prints_stderr_notice_with_counts_and_url_keeps_content(monkeypatch):
    payload = {
        "path": "lessons/core/x.md",
        "content": "abc",
        "truncated": True,
        "content_length": 9000,
        "content_returned": 3,
        "full_content_url": "https://misakanet.org/lessons/core/x.md",
    }
    _stub_payload(monkeypatch, _ok_get(**payload))
    rc, out, err = _run(["get", "lessons/core/x.md"])
    assert rc == cli.EXIT_OK
    assert "abc" in out
    assert "truncated" in err
    assert "9000" in err and "3" in err
    assert "https://misakanet.org/lessons/core/x.md" in err
    assert "Traceback" not in out + err


def test_cli_get_truncated_json_mode_keeps_stdout_pure_json(monkeypatch):
    payload = {
        "content": "abc", "truncated": True, "content_length": 9000,
        "content_returned": 3, "full_content_url": "https://misakanet.org/full/x.md",
    }
    _stub_payload(monkeypatch, _ok_get(**payload))
    rc, out, err = _run(["get", "some-id", "--json"])
    assert rc == cli.EXIT_OK
    assert json.loads(out) == payload
    assert "https://misakanet.org/full/x.md" in err


def test_cli_get_lesson_not_found_is_exit_1(monkeypatch):
    payload = {"error": "Lesson not found: nope", "code": "lesson_not_found"}
    _stub_payload(monkeypatch, {"result": {"structuredContent": payload}})
    rc, out, err = _run(["get", "nope"])
    assert rc == cli.EXIT_NO_MATCH
    assert "Lesson not found: nope" in err
    assert "lesson_not_found" in err
    assert out == ""
    assert "Traceback" not in out + err


@pytest.mark.parametrize("payload", [
    {"error": "path escapes lessons dir", "code": "invalid_lesson_path"},
    {"error": "path or id is required"},
    {"error": "boom", "code": "internal_error"},
    {},
])
def test_cli_get_structured_errors_are_exit_2_without_stdout(monkeypatch, payload):
    _stub_payload(monkeypatch, {"result": {"structuredContent": payload}})
    rc, out, err = _run(["get", "some-id"])
    assert rc == cli.EXIT_ERROR
    assert err.strip()
    assert out == ""
    assert "Traceback" not in out + err
    if payload.get("code"):
        assert payload["code"] in err


@pytest.mark.parametrize("exc", [
    urllib.error.URLError("no route to host"),
    urllib.error.HTTPError("https://misakanet.org/mcp", 503, "Service Unavailable", None, io.BytesIO(b"")),
])
def test_cli_get_transport_errors_are_exit_2_with_endpoint_reason(monkeypatch, exc):
    def boom(request, timeout=None):
        raise exc

    monkeypatch.setattr(remote.urllib.request, "urlopen", boom)
    rc, out, err = _run(["get", "some-id"])
    assert rc == cli.EXIT_ERROR
    assert "misakanet.org" in err
    assert out == ""
    assert "Traceback" not in out + err


@pytest.mark.parametrize("argv", [
    ["get"],
    ["get", ""],
    ["get", "   "],
    ["get", "--id", "a", "--path", "b"],
    ["get", "some-ref", "--id", "a"],
    ["get", "some-ref", "--path", "lessons/core/x.md"],
    ["get", "--id", ""],
    ["get", "--path", ""],
    ["get", "a" * 1025],
    ["get", "--id", "a" * 1025],
    ["get", "bad\x00id"],
    ["get", "bad\nid"],
    ["get", "--path", "lessons/core/\x01x.md"],
    ["get", "some-id", "--timeout", "0"],
    ["get", "some-id", "--timeout", "121"],
    ["get", "some-id", "--timeout", "inf"],
])
def test_cli_get_rejects_bad_arguments_with_rc2_and_zero_network(monkeypatch, argv):
    calls = _forbid_network(monkeypatch)
    rc, out, err = _run(argv)
    assert rc == cli.EXIT_ERROR
    assert err.strip()
    assert "Traceback" not in out + err
    assert calls["calls"] == 0


def test_cli_get_help_is_rc0_and_touches_no_network(monkeypatch):
    calls = _forbid_network(monkeypatch)
    rc, out, err = _run(["get", "--help"])
    assert rc == cli.EXIT_OK
    assert "misakanet get" in out
    assert "--path" in out and "--id" in out and "--timeout" in out
    assert err == ""
    assert calls["calls"] == 0


def test_cli_search_help_lists_filters_and_mentions_get(monkeypatch):
    calls = _forbid_network(monkeypatch)
    rc, out, err = _run(["--help"])
    assert rc == cli.EXIT_OK
    for flag in ("--domain", "--detail", "--kind", "--top", "--timeout"):
        assert flag in out
    assert "misakanet get" in out
    assert calls["calls"] == 0
