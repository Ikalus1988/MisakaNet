"""Preflight handler — thin proxy to the hosted ``misakanet_preflight`` tool."""
from __future__ import annotations

from .. import _config
from ._remote import (
    call_hosted,
    hosted_unavailable,
    invalid_arguments,
    local_only,
    local_only_response,
    unexpected_reply,
)

_TOOL = "misakanet_preflight"


def handle_preflight(args: dict) -> dict:
    if not isinstance(args, dict):
        return invalid_arguments("arguments must be an object", tool=_TOOL)

    raw_intent = args.get("intent", "")
    if raw_intent is None or (isinstance(raw_intent, str) and not raw_intent.strip()):
        return invalid_arguments("intent is required", tool=_TOOL)
    if not isinstance(raw_intent, str):
        return invalid_arguments("intent must be a string", tool=_TOOL)

    raw_context = args.get("context", "")
    context = "" if raw_context is None else raw_context
    if not isinstance(context, str):
        return invalid_arguments("context must be a string", tool=_TOOL)

    if local_only():
        return local_only_response(_TOOL)

    try:
        payload = call_hosted(
            _TOOL,
            {"intent": raw_intent, "context": context},
            timeout=_config.remote_timeout(),
        )
    except Exception as exc:
        return hosted_unavailable(_TOOL, exc)
    if not isinstance(payload, dict):
        return unexpected_reply(_TOOL)
    return payload
