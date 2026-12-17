"""Preflight check handler for MisakaNet MCP server."""
from __future__ import annotations


def handle_preflight(args: dict) -> dict:
    """Check risk level before executing high-risk operations."""
    if not isinstance(args, dict):
        return {
            "error": "arguments must be an object",
            "voice": "failure-warning",
        }

    raw_intent = args.get("intent", "")
    if raw_intent is None or (isinstance(raw_intent, str) and not raw_intent.strip()):
        return {"error": "intent is required", "voice": "failure-warning"}
    if not isinstance(raw_intent, str):
        return {"error": "intent must be a string", "voice": "failure-warning"}

    raw_context = args.get("context", "")
    context = "" if raw_context is None else raw_context
    if not isinstance(context, str):
        return {"error": "context must be a string", "voice": "failure-warning"}

    from scripts.mcp_preflight import preflight_check

    result = preflight_check(raw_intent, context)
    return result
