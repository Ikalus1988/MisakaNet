#!/usr/bin/env python3
"""E2E tests for the MisakaNet MCP pipeline (remote variants opt-in)."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "MCP-Protocol-Version": "2025-06-18",
    "Origin": "https://misakanet.org",
    "User-Agent": "misakanet-e2e/1.0",
}

REMOTE = os.getenv("MISAKANET_REMOTE_TEST") == "1"
REMOTE_URL = os.getenv("MISAKANET_MCP_URL", "https://misakanet.org/mcp")

needs_remote = pytest.mark.skipif(
    not REMOTE,
    reason="set MISAKANET_REMOTE_TEST=1 to run the live-endpoint variant",
)


def _mcp_call(name: str, arguments: dict) -> dict:
    payload = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    req = urllib.request.Request(
        REMOTE_URL, data=json.dumps(payload).encode(), headers=MCP_HEADERS
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read())
    assert "error" not in body, f"{name} failed at the JSON-RPC layer: {body['error']}"
    result = body.get("result", {})
    assert result, f"{name} returned no result: {body}"
    if "content" in result:
        return json.loads(result["content"][0]["text"])
    return result


def test_submit_intake_uses_hosted_path(monkeypatch):
    """The stdio intake proxy forwards to hosted and never writes a local queue."""
    from misakanet.server.handlers.submit import handle_submit_intake

    hosted = {"submitted": True, "intake_id": "issue-99", "dedup_key": "abcdef12"}
    with patch("misakanet.remote.call", return_value=hosted) as call:
        result = handle_submit_intake({
            "kind": "new_lesson_candidate",
            "problem": "Agent failed to parse YAML frontmatter with nested quotes",
            "error": "YAMLException: bad indentation of a mapping at line 3",
            "what_tried": "Tried PyYAML, ruamel.yaml, js-yaml",
            "source": "e2e-test",
        })
    assert call.called
    assert result["outcome"] == "accepted"
    assert result["delivery"] == "remote"
    assert result["intake_id"] == "issue-99"


@needs_remote
def test_submit_intake_remote():
    result = _mcp_call("misakanet_submit_intake", {
        "kind": "new_lesson_candidate",
        "problem": "Agent failed to parse YAML frontmatter with nested quotes",
        "error": "YAMLException: bad indentation of a mapping at line 3",
        "what_tried": "Tried PyYAML, ruamel.yaml, js-yaml",
        "source": "e2e-test",
    })
    assert result.get("submitted") is True or result.get("duplicate") is True, result


@needs_remote
def test_no_match_search():
    result = _mcp_call("misakanet_search", {"query": "quantum computing error correction xyz123"})
    hits = result.get("results") or []
    assert result.get("no_match") and not hits, result
    assert result.get("intake"), "a miss must carry the intake path"


@needs_remote
def test_remote_search_cli():
    search_script = REPO_ROOT / "search_knowledge.py"
    assert search_script.exists()
    result = subprocess.run(
        [sys.executable, str(search_script), "pip install timeout", "--remote", "--json"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert result.returncode == 0, result.stderr[:400]
    assert isinstance(json.loads(result.stdout), list)


@needs_remote
def test_search_returns_results():
    result = _mcp_call("misakanet_search", {"query": "git push"})
    assert result.get("results"), result


def main():
    parser = argparse.ArgumentParser(description="E2E MCP pipeline tests")
    parser.add_argument("--remote")
    parser.add_argument("--local", action="store_true")
    args = parser.parse_args()
    os.environ["MISAKANET_REMOTE_TEST"] = "1"
    if args.remote:
        os.environ["MISAKANET_MCP_URL"] = args.remote
    elif args.local:
        os.environ["MISAKANET_MCP_URL"] = "http://127.0.0.1:8787/mcp"
    return pytest.main(["-q", str(Path(__file__))])


if __name__ == "__main__":
    sys.exit(main())
