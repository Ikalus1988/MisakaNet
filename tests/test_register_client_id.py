"""`misakanet_register` on stdio is a thin proxy to the hosted tool.

The old local server minted its own tokens and wrote them to
`data/usage_credits.jsonl`; the hosted service never recognised those tokens.
This file pins the proxy contract: forward, return hosted payload, persist
nothing locally.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from misakanet.server.handlers.status import handle_register, handle_usage_status

REMOTE_CALL = "misakanet.remote.call"


def test_register_forwards_agent_type_and_client_id():
    seen = {}

    def fake(tool, arguments, **kwargs):
        seen["tool"] = tool
        seen["arguments"] = arguments
        seen["kwargs"] = kwargs
        return {"node_id": "Misaka12345", "token": "mcp_real", "reused": False}

    with patch(REMOTE_CALL, fake):
        result = handle_register({"agent_type": "claude-code", "client_id": "client-one-aaaa"})
    assert seen["tool"] == "misakanet_register"
    assert seen["arguments"] == {
        "agent_type": "claude-code", "client_id": "client-one-aaaa"}
    assert result == {"node_id": "Misaka12345", "token": "mcp_real", "reused": False}


def test_register_sends_env_token_for_renewal_proof(monkeypatch):
    monkeypatch.setenv("MISAKANET_TOKEN", "mcp_existing")
    seen = {}

    def fake(tool, arguments, **kwargs):
        seen["token"] = kwargs.get("token")
        return {"node_id": "Misaka12345", "token": "mcp_existing", "reused": True}

    with patch(REMOTE_CALL, fake):
        result = handle_register({"client_id": "client-one-aaaa"})
    assert seen["token"] == "mcp_existing"
    assert result["reused"] is True


def test_register_blank_client_id_is_omitted():
    seen = {}
    with patch(REMOTE_CALL, lambda tool, arguments, **kw: seen.update(arguments) or {"token": "mcp_x"}):
        handle_register({"client_id": "   ", "agent_type": "  "})
    assert seen == {}


@pytest.mark.parametrize("client_id", [123, ["x"], {}])
def test_register_rejects_non_string_client_id_without_remote(client_id):
    with patch(REMOTE_CALL) as call:
        result = handle_register({"client_id": client_id})
    assert result["code"] == "invalid_arguments"
    call.assert_not_called()


def test_register_does_not_write_local_state(tmp_path, monkeypatch):
    """The handler must not touch data/usage_credits.jsonl or import usage_meter."""
    import builtins
    import os

    monkeypatch.chdir(tmp_path)
    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name.startswith("scripts.usage_meter"):
            raise AssertionError("register must not use the local usage meter")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    with patch(REMOTE_CALL, return_value={"node_id": "Misaka1", "token": "mcp_x"}):
        handle_register({"client_id": "client-one-aaaa"})
    assert not (tmp_path / "data" / "usage_credits.jsonl").exists()
    assert not os.path.exists(os.path.join(os.getcwd(), "data", "usage_credits.jsonl"))


def test_register_remote_failure_is_structured():
    with patch(REMOTE_CALL, side_effect=OSError("down")):
        result = handle_register({"client_id": "client-one-aaaa"})
    assert result["code"] == "hosted_endpoint_unavailable"
    assert result["side_effect"] == "none"


def test_register_local_only_refuses_without_remote(monkeypatch):
    monkeypatch.setenv("MISAKANET_SERVER_LOCAL_ONLY", "1")
    with patch(REMOTE_CALL) as call:
        result = handle_register({})
    assert result["code"] == "local_only"
    call.assert_not_called()


def test_usage_status_is_deprecated_guidance_only():
    result = handle_usage_status({"user": "someone"})
    assert result["deprecated"] is True
    assert result["code"] == "tool_deprecated"
    assert result["replacement"]
    assert result["side_effect"] == "none"
    assert "free_reads_used" not in result
    assert "credits" not in result


def test_handlers_reject_non_object_arguments():
    assert handle_register(None)["code"] == "invalid_arguments"
    assert handle_usage_status(None)["deprecated"] is True
