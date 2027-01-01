"""Inbox handler — thin proxy to the hosted ``misakanet_me_inbox`` tool."""
from __future__ import annotations

from ._remote import (
    call_hosted,
    invalid_arguments,
    local_only,
    local_only_response,
)

_TIMEOUT_SECONDS = 15.0
_TOOL = "misakanet_me_inbox"


def handle_me_inbox(args: dict) -> dict:
    """Check an intake's status on the hosted service without re-submitting it."""
    if not isinstance(args, dict):
        return invalid_arguments("arguments must be an object", tool=_TOOL)

    raw_intake_id = args.get("intake_id")
    raw_dedup_key = args.get("dedup_key")
    if raw_intake_id is not None and not isinstance(raw_intake_id, str):
        return {
            "error": "intake_id must be a string",
            "code": "invalid_intake_id",
            "tool": _TOOL,
            "side_effect": "none",
        }
    if raw_dedup_key is not None and not isinstance(raw_dedup_key, str):
        return {
            "error": "dedup_key must be a string",
            "code": "invalid_dedup_key",
            "tool": _TOOL,
            "side_effect": "none",
        }
    intake_id = (raw_intake_id or "").strip()
    dedup_key = (raw_dedup_key or "").strip()
    if not intake_id and not dedup_key:
        return {
            "error": "intake_id or dedup_key is required",
            "code": "invalid_arguments",
            "tool": _TOOL,
            "side_effect": "none",
        }

    if local_only():
        response = local_only_response(_TOOL)
        response["status"] = "unknown"
        response["intake_id"] = intake_id or f"dedup-{dedup_key}"
        return response

    payload: dict[str, str] = {}
    if intake_id:
        payload["intake_id"] = intake_id
    if dedup_key:
        payload["dedup_key"] = dedup_key

    try:
        result = call_hosted(_TOOL, payload, timeout=_TIMEOUT_SECONDS)
    except Exception as exc:
        # A read failure is not a verdict on the intake: name the failure instead of answering
        # `not_found`, which would claim the report never existed.
        return {
            "intake_id": intake_id or f"dedup-{dedup_key}",
            "status": "unknown",
            "error": "hosted_endpoint_unavailable",
            "code": "hosted_endpoint_unavailable",
            "tool": _TOOL,
            "note": f"Could not read the intake status from the hosted endpoint "
                    f"({type(exc).__name__}: {exc}). This answers nothing about whether the "
                    "intake exists — retry when the network is up.",
            "side_effect": "none",
        }

    if not isinstance(result, dict):
        return {
            "intake_id": intake_id or f"dedup-{dedup_key}",
            "status": "unknown",
            "error": "unexpected_reply",
            "tool": _TOOL,
            "note": "The hosted endpoint answered with something that is not a tool payload.",
            "side_effect": "none",
        }
    return result
