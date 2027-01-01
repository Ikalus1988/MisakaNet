"""Boundary tests for JSON-RPC params and stdio sibling handlers."""
from __future__ import annotations

from unittest.mock import Mock

import pytest

from misakanet.server.handlers import status
from misakanet.server.handlers.inbox import handle_me_inbox
from misakanet.server.handlers.memory_context import handle_memory_context
from misakanet.server.protocol import handle_request
from misakanet.server.tools import TOOLS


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

    assert result["error"] == "intake_id or dedup_key is required"
    assert result["code"] == "invalid_arguments"
    assert call.call_count == 0


@pytest.mark.parametrize("args", [
    {"intake_id": 123}, {"intake_id": ["issue-1"]},
    {"dedup_key": 123}, {"dedup_key": {"key": "value"}},
])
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


# ── memory_context.py: deprecated hosted-search wrapper ────────────────────────────────────────

def _stub_search(monkeypatch, results, seen=None):
    def fake(tool, arguments, **kwargs):
        if seen is not None:
            seen.update(tool=tool, **arguments)
        return {"results": results}

    monkeypatch.setattr("misakanet.remote.call", fake)


def _lesson(i: int, status_value: str = "published") -> dict:
    return {"id": f"lesson-{i}", "title": f"Lesson {i}", "status": status_value, "domain": "python"}


@pytest.mark.parametrize("top_n, expected", [
    (True, 5), (False, 5), (0, 1), (-3, 1), ("5", 5), (None, 5), (99, 10),
])
def test_memory_context_normalizes_top_n(top_n, expected, monkeypatch):
    seen = {}
    _stub_search(monkeypatch, [_lesson(i) for i in range(1, 12)], seen=seen)
    out = handle_memory_context({"task": "pip install timeout", "top_n": top_n})
    assert "error" not in out, out
    assert seen["top"] == expected
    assert out["lesson_count"] == min(expected, 11)


@pytest.mark.parametrize("task", [123, "   ", None, ["pip install"]])
def test_memory_context_rejects_non_string_or_blank_task_without_search(task, monkeypatch):
    call = Mock()
    monkeypatch.setattr("misakanet.remote.call", call)
    out = handle_memory_context({"task": task})
    assert out["code"] == "invalid_arguments"
    call.assert_not_called()


def test_memory_context_non_string_domain_is_refused(monkeypatch):
    call = Mock()
    monkeypatch.setattr("misakanet.remote.call", call)
    out = handle_memory_context({"task": "t", "domain": 123})
    assert out["code"] == "invalid_arguments"
    call.assert_not_called()


def test_memory_context_excludes_drafts_before_truncating(monkeypatch):
    _stub_search(monkeypatch, [
        _lesson(1, "draft"), _lesson(2), _lesson(3),
    ])
    out = handle_memory_context({"task": "pip install timeout", "top_n": 2})
    assert [r["title"] for r in out["lessons"]] == ["Lesson 2", "Lesson 3"]
    assert all(r.get("status") != "draft" for r in out["lessons"])


def test_memory_context_valid_call_returns_context_block(monkeypatch):
    _stub_search(monkeypatch, [_lesson(1)])
    out = handle_memory_context({"task": "  pip install timeout  "})
    assert out["task"] == "pip install timeout"
    assert out["lesson_count"] == 1
    assert "Lesson 1" in out["context_block"]
    assert out["deprecated"] is True


# ── status.py: register proxy and deprecated usage_status ──────────────────────────────────────

@pytest.mark.parametrize("client_id", [123, ["a"], {"id": "x"}, True])
def test_register_non_string_client_id_is_rejected_without_remote(client_id, monkeypatch):
    call = Mock()
    monkeypatch.setattr("misakanet.remote.call", call)
    result = status.handle_register({"client_id": client_id})
    assert result["code"] == "invalid_arguments", result
    assert call.call_count == 0


def test_register_blank_client_id_is_omitted(monkeypatch):
    call = Mock(return_value={"node_id": "Misaka1", "token": "mcp_x"})
    monkeypatch.setattr("misakanet.remote.call", call)
    status.handle_register({"client_id": "   "})
    assert call.call_args.args == ("misakanet_register", {})


@pytest.mark.parametrize("agent_type", [123, ["claude-code"], True])
def test_register_non_string_agent_type_is_rejected(agent_type, monkeypatch):
    call = Mock()
    monkeypatch.setattr("misakanet.remote.call", call)
    result = status.handle_register({"agent_type": agent_type})
    assert result["code"] == "invalid_arguments", result
    call.assert_not_called()


@pytest.mark.parametrize("value", ["1", "true", "yes", "on"])
def test_local_only_env_truthy_disables_remote(monkeypatch, value):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", value)
    call = Mock()
    monkeypatch.setattr("misakanet.remote.call", call)
    assert handle_me_inbox({"intake_id": "issue-1"})["code"] == "local_only"
    assert status.handle_register({})["code"] == "local_only"
    assert call.call_count == 0


def test_usage_status_is_deprecated_without_quota_fields():
    result = status.handle_usage_status({"user": "anon:test-mcp"})
    assert result["code"] == "tool_deprecated"
    assert result["deprecated"] is True
    for field in ("free_reads_used", "free_reads_limit", "free_reads_remaining", "credits"):
        assert field not in result


def test_memory_context_is_marked_deprecated_in_tools_def():
    tool = next(t for t in TOOLS if t["name"] == "misakanet_memory_context")
    assert "DEPRECATED" in tool["description"]
