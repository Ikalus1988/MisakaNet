"""`misakanet_write_lesson` is retired from the local stdio server.

Structured submissions go through the anonymous hosted
`misakanet_submit_intake`; stale callers get an explicit `tool_retired`
answer rather than an `Unknown tool` protocol error or a local-queue fake
success.
"""
from __future__ import annotations

import json
from unittest.mock import patch

from misakanet.server.protocol import handle_request
from misakanet.server.handlers.write import handle_write_lesson

REMOTE_CALL = "misakanet.remote.call"


def test_retired_write_lesson_never_touches_the_network_or_queue():
    with patch(REMOTE_CALL) as remote_call, patch(
        "scripts.contribution_queue.submit_contribution"
    ) as queue:
        result = handle_write_lesson({
            "title": "t", "domain": "python", "problem": "p",
            "root_cause": "r", "fix": "f", "token": "mcp_fake",
        })
    remote_call.assert_not_called()
    queue.assert_not_called()
    assert result["code"] == "tool_retired"
    assert result["replacement"] == "misakanet_submit_intake"


def test_protocol_routes_retired_write_lesson_to_guidance():
    response = handle_request({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "misakanet_write_lesson", "arguments": {}},
    })
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["code"] == "tool_retired"
    assert payload["replacement"] == "misakanet_submit_intake"


def test_tools_list_no_longer_advertises_write_lesson():
    response = handle_request({
        "jsonrpc": "2.0", "id": 8, "method": "tools/list", "params": {},
    })
    names = [t["name"] for t in response["result"]["tools"]]
    assert "misakanet_write_lesson" not in names


def test_submit_intake_forwards_to_hosted_when_scripts_absent(monkeypatch):
    # The stdio handlers never import scripts/contribution_queue anymore.
    import builtins

    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name.startswith("scripts.contribution_queue"):
            raise ImportError("scripts not installed")
        return real_import(name, *args, **kwargs)

    seen = {}

    def fake(tool, arguments, **kwargs):
        seen["tool"] = tool
        seen["arguments"] = arguments
        return {"submitted": True, "intake_id": "issue-9", "dedup_key": "abc"}

    monkeypatch.setattr(builtins, "__import__", blocked)
    with patch(REMOTE_CALL, fake):
        from misakanet.server.handlers.submit import handle_submit_intake
        result = handle_submit_intake({"problem": "p", "root_cause_unknown": True})
    assert seen["tool"] == "misakanet_submit_intake"
    assert seen["arguments"]["root_cause_unknown"] is True
    assert result["outcome"] == "accepted"
    assert result["delivery"] == "remote"
