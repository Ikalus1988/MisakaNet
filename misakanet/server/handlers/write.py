"""Retired ``misakanet_write_lesson`` handler.

The local stdio surface no longer registers ``misakanet_write_lesson``: the
old local implementation accepted pseudo tokens, wrote to a local contribution
queue and never created a GitHub issue. Structured submissions now go through
the anonymous hosted ``misakanet_submit_intake`` (or the hosted endpoint's
Bearer-authenticated write path for clients that talk to it directly).

The name stays in the dispatch table for one deprecation cycle so a stale
caller gets an explicit retirement answer instead of a generic "Unknown tool".
"""
from __future__ import annotations

_RETIRED = {
    "error": "misakanet_write_lesson has been retired from the local stdio server",
    "code": "tool_retired",
    "tool": "misakanet_write_lesson",
    "replacement": "misakanet_submit_intake",
    "hint": (
        "Use the anonymous misakanet_submit_intake with problem, root_cause/fix, "
        "trigger and verification. Hosted MCP clients that hold a registered "
        "Bearer token can still call https://misakanet.org/mcp directly."
    ),
    "side_effect": "none",
}


def handle_write_lesson(args: dict) -> dict:
    return dict(_RETIRED)
