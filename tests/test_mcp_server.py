#!/usr/bin/env python3
"""Protocol-level tests for the stdio thin proxy."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts.mcp_server import TOOLS, handle_request  # noqa: E402

LOCAL_ONLY = {"misakanet_submit_usage", "misakanet_usage_status", "misakanet_memory_context"}
EXPECTED = {
    "misakanet_search", "misakanet_get_lesson", "misakanet_submit_usage",
    "misakanet_submit_intake", "misakanet_preflight", "misakanet_usage_status",
    "misakanet_register", "misakanet_memory_context", "misakanet_me_events",
    "misakanet_me_inbox",
}


def test_initialize():
    response = handle_request({
        "jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                   "clientInfo": {"name": "test", "version": "1"}},
    })
    result = response["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "misakanet"
    assert set(result["capabilities"]) == {"tools", "resources", "prompts"}


def test_tools_list():
    response = handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = [tool["name"] for tool in response["result"]["tools"]]
    assert len(names) == 10
    assert len(set(names)) == 10
    assert set(names) == EXPECTED
    assert set([t["name"] for t in TOOLS]) == EXPECTED
    assert "misakanet_write_lesson" not in names


def test_tool_descriptions_are_concise_and_nonempty():
    for tool in TOOLS:
        desc = tool["description"]
        assert desc and len(desc) < 700, tool["name"]
        assert "Side effects:" not in desc


def test_deprecated_tools_are_marked_in_their_description():
    by_name = {t["name"]: t for t in TOOLS}
    for name in LOCAL_ONLY - {"misakanet_memory_context"}:
        assert "DEPRECATED" in by_name[name]["description"], name
    assert "DEPRECATED" in by_name["misakanet_memory_context"]["description"]


def test_unknown_tool_is_jsonrpc_error():
    response = handle_request({
        "jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "misakanet_nope", "arguments": {}},
    })
    assert response["error"]["code"] == -32601
    assert "Unknown tool" in response["error"]["message"]


def test_retired_write_lesson_is_explicit_guidance_not_unknown_tool():
    response = handle_request({
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "misakanet_write_lesson", "arguments": {}},
    })
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["code"] == "tool_retired"
    assert payload["replacement"] == "misakanet_submit_intake"


def test_search_call_returns_hosted_payload():
    body = {"results": [{"id": "x", "title": "X"}], "source": "d1", "kind": "all"}
    with patch("misakanet.remote.call", return_value=body):
        response = handle_request({
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "misakanet_search", "arguments": {"query": "q"}},
        })
    assert json.loads(response["result"]["content"][0]["text"]) == body


def test_search_validation_error_keeps_request_id():
    response = handle_request({
        "jsonrpc": "2.0", "id": 6, "method": "tools/call",
        "params": {"name": "misakanet_search", "arguments": {}},
    })
    assert response["id"] == 6
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["code"] == "invalid_arguments"


def test_submit_intake_missing_problem():
    response = handle_request({
        "jsonrpc": "2.0", "id": 7, "method": "tools/call",
        "params": {"name": "misakanet_submit_intake", "arguments": {}},
    })
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["outcome"] == "rejected"
    assert payload["code"] == "invalid_arguments"


def test_submit_intake_never_uses_local_queue(tmp_path, monkeypatch):
    import scripts.contribution_queue as queue_mod
    queue = tmp_path / "queue.jsonl"
    monkeypatch.setattr(queue_mod, "QUEUE_FILE", queue)
    with patch("misakanet.remote.call", side_effect=OSError("offline")):
        response = handle_request({
            "jsonrpc": "2.0", "id": 8, "method": "tools/call",
            "params": {"name": "misakanet_submit_intake",
                       "arguments": {"problem": "local only"}},
        })
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["outcome"] == "unknown"
    assert not queue.exists()


def test_usage_status_is_deprecated():
    response = handle_request({
        "jsonrpc": "2.0", "id": 9, "method": "tools/call",
        "params": {"name": "misakanet_usage_status", "arguments": {}},
    })
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["deprecated"] is True
    assert payload["code"] == "tool_deprecated"
    assert "free_reads_remaining" not in payload


def test_preflight_missing_intent():
    response = handle_request({
        "jsonrpc": "2.0", "id": 10, "method": "tools/call",
        "params": {"name": "misakanet_preflight", "arguments": {}},
    })
    payload = json.loads(response["result"]["content"][0]["text"])
    assert payload["code"] == "invalid_arguments"


def test_resources_and_prompts_still_listed():
    r = handle_request({"jsonrpc": "2.0", "id": 11, "method": "resources/list", "params": {}})
    assert len(r["result"]["resources"]) == 7
    p = handle_request({"jsonrpc": "2.0", "id": 12, "method": "prompts/list", "params": {}})
    assert len(p["result"]["prompts"]) == 3


def test_stdio_process_answers_initialize_and_tools_list():
    env = dict(os.environ, PYTHONUTF8="1", MISAKANET_TOKEN="")
    env.pop("MISAKANET_SERVER_LOCAL_ONLY", None)
    inp = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                               "clientInfo": {"name": "test", "version": "1"}}}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
    ]) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "misakanet.server"], input=inp,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, cwd=str(REPO), timeout=60,
    )
    assert proc.returncode == 0
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 2
    assert len(lines[1]["result"]["tools"]) == 10


def test_stdio_stdout_is_only_json():
    env = dict(os.environ, PYTHONUTF8="1", MISAKANET_TOKEN="")
    inp = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}) + "\n"
    proc = subprocess.run(
        [sys.executable, "-m", "misakanet.server"], input=inp,
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, cwd=str(REPO), timeout=60,
    )
    assert proc.returncode == 0
    for line in proc.stdout.splitlines():
        json.loads(line)
