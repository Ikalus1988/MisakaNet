"""Registration and usage-status handlers for the MisakaNet stdio server.

``misakanet_register`` is a thin proxy to the hosted endpoint: the token it
returns is issued and stored by the hosted service, and this process persists
nothing locally. ``misakanet_usage_status`` is deprecated: hosted reads are
anonymous with only a per-address burst window, so the old local quota/credits
surface no longer describes anything real.
"""
from __future__ import annotations

from ._remote import (
    call_hosted,
    hosted_unavailable,
    invalid_arguments,
    local_only,
    local_only_response,
    unexpected_reply,
)

_TOOL = "misakanet_register"
_STATUS_TOOL = "misakanet_usage_status"


def handle_usage_status(args: dict) -> dict:
    """Deprecated local quota surface — no hosted equivalent exists."""
    return {
        "deprecated": True,
        "status": "deprecated",
        "error": "misakanet_usage_status is deprecated and will be removed in the next major release.",
        "code": "tool_deprecated",
        "tool": _STATUS_TOOL,
        "replacement": "misakanet_search / misakanet_get_lesson",
        "hint": (
            "MisakaNet reads are anonymous and there is no daily read quota or "
            "credits balance. Use misakanet_search or misakanet_get_lesson; "
            "unauthenticated reads share a per-address burst window and a "
            "registered token lifts it."
        ),
        "side_effect": "none",
    }


def handle_register(args: dict) -> dict:
    """Proxy ``misakanet_register`` to the hosted endpoint.

    Accepts only the hosted tool's fields (``agent_type``, ``client_id``).
    The token returned by the hosted service is handed to the caller; nothing
    is written to local storage. If ``MISAKANET_TOKEN`` is set in the
    environment it is sent as the Bearer credential so a renewal can prove
    ownership of an existing node.
    """
    if not isinstance(args, dict):
        return invalid_arguments("arguments must be an object", tool=_TOOL)

    payload: dict = {}
    for field in ("agent_type", "client_id"):
        raw = args.get(field)
        if raw is None:
            continue
        if not isinstance(raw, str):
            return invalid_arguments(f"{field} must be a string", tool=_TOOL)
        value = raw.strip()
        if value:
            payload[field] = value

    if local_only():
        return local_only_response(_TOOL)

    try:
        result = call_hosted(_TOOL, payload, timeout=30.0)
    except Exception as exc:  # RemoteError, McpRpcError, OSError
        return hosted_unavailable(_TOOL, exc)
    if not isinstance(result, dict):
        return unexpected_reply(_TOOL)
    return result
