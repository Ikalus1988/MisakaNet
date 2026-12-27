"""`write_lesson` must not crash in a wheel install that has no `scripts/` (2026-12-27 scan B2).

`pyproject.toml` ships `misakanet*` only, so `scripts/contribution_queue.py` is absent from a
`pip install misakanet` environment. `handle_write_lesson` imported it unconditionally before
validating anything, so a perfectly valid call raised `ModuleNotFoundError` and the protocol
answered a JSON-RPC `-32603` internal error.

The fix keeps the local checkout's queue path first (unchanged), and when `scripts` is not
importable forwards the validated call to the hosted `misakanet_write_lesson` tool with the
caller's Bearer token — returning a structured `{submitted: false, error, code, hint}` if the
hosted endpoint is unreachable as well. No path raises an uncaught exception.
"""
from __future__ import annotations

import json
import sys
from unittest.mock import Mock

import pytest

from misakanet import remote
from misakanet.server.handlers.write import handle_write_lesson
from misakanet.server.protocol import handle_request

_VALID = {
    "title": "pip install times out behind a proxy",
    "domain": "python",
    "problem": "pip install hangs until the default timeout.",
    "root_cause": "The proxy does not forward the default index and pip never retries.",
    "fix": "Raise --timeout and pin the index URL.",
    "verification": "Run pip install behind the proxy and observe completion.",
    "tags": "pip, network",
    "source": "test",
    "token": "mcp_testtoken",
}


@pytest.fixture
def no_scripts(monkeypatch):
    """Simulate an installed wheel: `scripts.contribution_queue` cannot be imported."""
    monkeypatch.setitem(sys.modules, "scripts.contribution_queue", None)
    monkeypatch.delenv("MISAKANET_SERVER_LOCAL_ONLY", raising=False)
    return monkeypatch


def test_missing_scripts_does_not_raise_module_not_found(no_scripts):
    no_scripts.setattr(remote, "call", Mock(side_effect=remote.RemoteError("endpoint unreachable")))

    result = handle_write_lesson(dict(_VALID))

    assert result["submitted"] is False, result
    assert result["code"] == "hosted_endpoint_unavailable", result
    assert "endpoint unreachable" in result["error"] or "endpoint unreachable" in result["detail"]
    assert result["hint"]


def test_missing_scripts_forwards_valid_call_to_hosted_tool(no_scripts):
    calls = []

    def fake_call(tool, arguments, **kwargs):
        calls.append((tool, arguments, kwargs))
        return {
            "submitted": True,
            "lesson_id": "issue-999",
            "status": "pending_review",
            "quality_score": 90,
        }

    no_scripts.setattr(remote, "call", fake_call)

    result = handle_write_lesson(dict(_VALID))

    assert result["submitted"] is True, result
    assert result["delivery"] == "remote", result
    assert len(calls) == 1
    tool, arguments, kwargs = calls[0]
    assert tool == "misakanet_write_lesson"
    assert arguments == {
        "title": _VALID["title"],
        "domain": _VALID["domain"],
        "problem": _VALID["problem"],
        "root_cause": _VALID["root_cause"],
        "fix": _VALID["fix"],
        "verification": _VALID["verification"],
        "tags": _VALID["tags"],
        "source": _VALID["source"],
    }
    assert "token" not in arguments, "the token must travel in the Authorization header only"
    assert kwargs["token"] == _VALID["token"]
    assert kwargs["timeout"] > 0


def test_local_checkout_still_uses_local_queue_without_remote(monkeypatch):
    submit_mock = Mock(return_value={"id": "contrib_1", "quality_score": 90, "status": "pending"})
    remote_mock = Mock(side_effect=AssertionError("remote.call must not run with scripts present"))

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("scripts.contribution_queue.submit_contribution", submit_mock)
        mp.setattr(remote, "call", remote_mock)
        result = handle_write_lesson(dict(_VALID))

    assert result["submitted"] is True, result
    assert result["lesson_id"] == "contrib_1"
    assert submit_mock.call_count == 1
    assert remote_mock.call_count == 0


def test_local_only_without_scripts_returns_structured_local_error(no_scripts):
    no_scripts.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    remote_mock = Mock(side_effect=AssertionError("remote.call must not run in local-only mode"))
    no_scripts.setattr(remote, "call", remote_mock)

    result = handle_write_lesson(dict(_VALID))

    assert result["submitted"] is False, result
    assert result["code"] == "local_queue_unavailable", result
    assert result["error"]
    assert result["hint"]
    assert remote_mock.call_count == 0


def test_validation_failures_happen_before_the_scripts_import(no_scripts):
    remote_mock = Mock(side_effect=AssertionError("remote.call must not run for invalid args"))
    no_scripts.setattr(remote, "call", remote_mock)

    missing = handle_write_lesson({"title": "only a title", "token": "mcp_testtoken"})
    no_token = handle_write_lesson({k: v for k, v in _VALID.items() if k != "token"})

    assert missing["submitted"] is False, missing
    assert "Missing required fields" in missing["error"]
    assert no_token["submitted"] is False, no_token
    assert "token required" in no_token["error"].lower()
    assert remote_mock.call_count == 0


def test_protocol_tools_call_without_scripts_keeps_request_id_and_no_internal_error(no_scripts):
    no_scripts.setattr(remote, "call", Mock(side_effect=remote.RemoteError("endpoint unreachable")))

    response = handle_request({
        "jsonrpc": "2.0",
        "id": 42,
        "method": "tools/call",
        "params": {"name": "misakanet_write_lesson", "arguments": dict(_VALID)},
    })

    assert response["id"] == 42
    assert "error" not in response, response
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["submitted"] is False, payload
    assert payload["code"] == "hosted_endpoint_unavailable", payload
    assert payload["error"]
    assert payload["hint"]


def test_protocol_invalid_params_still_uses_minus_32602(no_scripts):
    response = handle_request({
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": "misakanet_write_lesson", "arguments": "not-an-object"},
    })

    assert response["id"] == 7
    assert response["error"]["code"] == -32602, response
