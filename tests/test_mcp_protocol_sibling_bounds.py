"""Boundary tests for JSON-RPC params and the remaining stdio sibling handlers.

Covers the 2026-12-18 handler-bounds review closure for the last local stdio
surface pieces:

* ``handle_request`` used to assume ``params`` was an object and that
  ``params.name`` / ``params.arguments`` / ``params.uri`` had the right types,
  so malformed requests crashed instead of returning JSON-RPC -32602.
* ``handle_me_inbox`` coerced non-strings with ``str()`` — ``None`` became the
  literal ``"None"`` and triggered a meaningless hosted lookup.
* ``handle_memory_context`` crashed on non-integer ``top_n``, allowed booleans
  and negative/zero bounds through, let non-string/blank ``task`` bypass the
  required check, crashed on non-string ``domain`` in the fallback search, and
  surfaced draft lessons.
* ``handle_register`` treated a non-string ``client_id`` as anonymous (minting
  a node instead of rejecting the input), did not normalize ``agent_type``, and
  ``handle_usage_status`` did not validate a non-string ``user``.

Everything here is offline: remote calls are mocked and search is stubbed.
"""
from __future__ import annotations

from unittest.mock import Mock

import pytest

from misakanet.server.handlers import memory_context as memory_context_mod
from misakanet.server.handlers import status
from misakanet.server.handlers.inbox import handle_me_inbox
from misakanet.server.handlers.memory_context import handle_memory_context
from misakanet.server.protocol import handle_request


def _assert_error(resp: dict, code: int) -> None:
    assert isinstance(resp, dict), resp
    assert resp.get("jsonrpc") == "2.0", resp
    assert "result" not in resp, f"an invalid request must not answer a result: {resp}"
    assert isinstance(resp.get("error"), dict), resp
    assert resp["error"].get("code") == code, resp


# ── protocol.py: malformed envelopes and params return -32602, never raise ─────────────────────

@pytest.mark.parametrize("method", ["tools/call", "resources/read", "prompts/get"])
@pytest.mark.parametrize("params", [None, [], "x"])
def test_non_object_params_return_invalid_params(method, params):
    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": method, "params": params,
    })
    _assert_error(resp, -32602)


@pytest.mark.parametrize("name", [None, 123, ["a"]])
def test_tools_call_rejects_non_string_name(name):
    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": {}},
    })
    _assert_error(resp, -32602)


@pytest.mark.parametrize("arguments", [None, [], "x", 123])
def test_tools_call_rejects_non_object_arguments(arguments):
    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "misakanet_me_inbox", "arguments": arguments},
    })
    _assert_error(resp, -32602)


@pytest.mark.parametrize("name", [None, 123, ["a"]])
def test_prompts_get_rejects_non_string_name(name):
    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "prompts/get",
        "params": {"name": name, "arguments": {}},
    })
    _assert_error(resp, -32602)


@pytest.mark.parametrize("arguments", [None, [], "x", 123])
def test_prompts_get_rejects_non_object_arguments(arguments):
    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "prompts/get",
        "params": {"name": "release_audit", "arguments": arguments},
    })
    _assert_error(resp, -32602)


@pytest.mark.parametrize("uri", [None, 123, ["misaka://lessons/index"]])
def test_resources_read_rejects_non_string_uri(uri):
    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "resources/read",
        "params": {"uri": uri},
    })
    _assert_error(resp, -32602)


@pytest.mark.parametrize("request_value", [None, [], "x", 123])
def test_non_object_request_is_guarded(request_value):
    resp = handle_request(request_value)
    _assert_error(resp, -32600)


def test_omitted_arguments_and_valid_prompt_still_work():
    resp = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "prompts/get",
        "params": {"name": "release_audit", "arguments": {"version": "v2.12.0"}},
    })
    assert "error" not in resp, resp
    assert resp["result"]["messages"]


# ── inbox.py: only strings become hosted lookups ───────────────────────────────────────────────

def test_me_inbox_none_intake_id_is_required_without_a_remote_call(monkeypatch):
    call = Mock()
    monkeypatch.setattr("misakanet.remote.call", call)

    result = handle_me_inbox({"intake_id": None})

    assert result == {"error": "intake_id or dedup_key is required"}
    assert call.call_count == 0


@pytest.mark.parametrize(
    "args",
    [
        {"intake_id": 123},
        {"intake_id": ["issue-1"]},
        {"dedup_key": 123},
        {"dedup_key": {"key": "value"}},
    ],
)
def test_me_inbox_non_string_references_are_refused_without_a_remote_call(args, monkeypatch):
    call = Mock()
    monkeypatch.setattr("misakanet.remote.call", call)

    result = handle_me_inbox(args)

    assert result.get("error"), result
    assert result.get("code", "").startswith("invalid_"), result
    assert call.call_count == 0


def test_me_inbox_valid_string_still_reaches_the_hosted_tool(monkeypatch):
    call = Mock(return_value={"intake_id": "issue-1", "status": "pending"})
    monkeypatch.setattr("misakanet.remote.call", call)

    result = handle_me_inbox({"intake_id": "  issue-1  "})

    assert result == {"intake_id": "issue-1", "status": "pending"}
    assert call.call_args.args == ("misakanet_me_inbox", {"intake_id": "issue-1"})


# ── memory_context.py: bounded top_n, required task, safe domain, no drafts ────────────────────

def _lesson(i: int, status_value: str = "published") -> dict:
    return {
        "title": f"Lesson {i}",
        "path": f"lessons/core/lesson-{i}.md",
        "status": status_value,
        "domain": "python",
        "score": 1.0,
    }


def _stub_fallback(monkeypatch, results, seen=None):
    def fake_fallback(task, domain=None, top=5):
        if seen is not None:
            seen["task"] = task
            seen["domain"] = domain
            seen["top"] = top
        return [dict(r) for r in results]

    monkeypatch.setattr(memory_context_mod, "_get_search_state", lambda: (False, None, False, None))
    monkeypatch.setattr(memory_context_mod, "_fallback_search", fake_fallback)


@pytest.mark.parametrize(
    "top_n, expected",
    [
        (True, 5),
        (False, 5),
        (0, 1),
        (-3, 1),
        ("5", 5),
        (None, 5),
        (99, 10),
    ],
)
def test_memory_context_normalizes_top_n(top_n, expected, monkeypatch):
    seen = {}
    _stub_fallback(
        monkeypatch,
        [_lesson(i) for i in range(1, 40)],
        seen=seen,
    )

    out = handle_memory_context({"task": "pip install timeout", "top_n": top_n})

    assert isinstance(out, dict)
    assert "error" not in out, out
    assert out["lesson_count"] == expected
    assert len(out["lessons"]) == expected
    # Backends over-fetch so draft filtering cannot starve the requested count.
    assert seen["top"] == expected * 3


@pytest.mark.parametrize("task", [123, "   ", None, ["pip install"]])
def test_memory_context_rejects_non_string_or_blank_task_without_search(task, monkeypatch):
    backend = Mock()
    monkeypatch.setattr(
        memory_context_mod,
        "_get_search_state",
        lambda: (True, "stub-db", False, backend),
    )

    out = handle_memory_context({"task": task})

    assert isinstance(out, dict)
    assert out.get("error"), out
    assert out.get("voice") == "failure-warning"
    backend.assert_not_called()


def test_memory_context_non_string_domain_does_not_crash(monkeypatch):
    seen = {}
    _stub_fallback(monkeypatch, [_lesson(1), _lesson(2)], seen=seen)

    out = handle_memory_context({
        "task": "pip install timeout",
        "domain": 123,
        "top_n": 2,
    })

    assert isinstance(out, dict)
    assert "error" not in out, out
    assert out["lesson_count"] == 2
    assert seen["domain"] is None


def test_memory_context_excludes_drafts_before_truncating(monkeypatch):
    _stub_fallback(
        monkeypatch,
        [
            _lesson(1, status_value="draft"),
            _lesson(2, status_value="published"),
            _lesson(3, status_value="published"),
        ],
    )

    out = handle_memory_context({"task": "pip install timeout", "top_n": 2})

    assert "error" not in out, out
    assert [r["title"] for r in out["lessons"]] == ["Lesson 2", "Lesson 3"]
    assert all(r.get("status") != "draft" for r in out["lessons"])


def test_memory_context_valid_call_still_returns_context_block(monkeypatch):
    _stub_fallback(monkeypatch, [_lesson(1)])

    out = handle_memory_context({"task": "  pip install timeout  "})

    assert out["task"] == "pip install timeout"
    assert out["lesson_count"] == 1
    assert "Lesson 1" in out["context_block"]
    assert out["voice"] == "lesson-found"


# ── status.py: register and usage_status validate their inputs ─────────────────────────────────

@pytest.fixture()
def register_store(monkeypatch):
    records: list[dict] = []
    monkeypatch.setattr(status, "_save_registration", records.append)
    monkeypatch.setattr(status, "_registered_tokens", lambda: {})
    return records


@pytest.mark.parametrize("client_id", [123, ["a"], {"id": "x"}, True])
def test_register_non_string_client_id_is_rejected_and_not_recorded(client_id, register_store):
    result = status.handle_register({"client_id": client_id})

    assert result.get("code") == "invalid_client_id", result
    assert result.get("hint"), result
    assert register_store == [], f"invalid input was recorded: {register_store}"


def test_register_blank_client_id_is_rejected_but_none_stays_anonymous(register_store):
    blank = status.handle_register({"client_id": "   "})
    assert blank.get("code") == "invalid_client_id", blank
    assert register_store == []

    anonymous = status.handle_register({"client_id": None})
    assert anonymous.get("node_id"), anonymous
    assert anonymous.get("token", "").startswith("mcp_")
    assert len(register_store) == 1
    assert register_store[0]["client_id"] == ""


@pytest.mark.parametrize(
    "agent_type, expected",
    [
        (123, "unknown"),
        (["claude-code"], "unknown"),
        (None, "unknown"),
        ("  claude-code  ", "claude-code"),
        ("bad agent! type", "badagenttype"),
        ("x" * 50, "x" * 30),
    ],
)
def test_register_normalizes_agent_type(agent_type, expected, register_store):
    result = status.handle_register({"agent_type": agent_type})

    assert result.get("agent_type") == expected, result
    assert register_store[0]["agent_type"] == expected
    assert len(expected) <= 30


@pytest.mark.parametrize("user", [123, ["anon:test"], {"user": "x"}, True])
def test_usage_status_non_string_user_is_a_structured_error(user, monkeypatch):
    get_status = Mock()
    monkeypatch.setattr("scripts.usage_meter.get_status", get_status)

    result = status.handle_usage_status({"user": user})

    assert result.get("error") == "user must be a string", result
    assert result.get("code") == "invalid_user", result
    get_status.assert_not_called()


def test_usage_status_valid_call_still_returns_quota_fields():
    result = status.handle_usage_status({"user": "anon:test-mcp"})

    assert result.get("user") == "anon:test-mcp"
    for field in (
        "free_reads_used",
        "free_reads_limit",
        "free_reads_remaining",
        "credits",
        "is_registered",
    ):
        assert field in result, result
