"""Get-lesson handler — thin proxy to the hosted ``misakanet_get_lesson`` tool."""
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

_TOOL = "misakanet_get_lesson"
MAX_LESSON_IDENTIFIER_LENGTH = 1024


def handle_get_lesson(args: dict) -> dict:
    if not isinstance(args, dict):
        return invalid_arguments("arguments must be an object", tool=_TOOL)

    raw_path = args.get("path")
    raw_id = args.get("id")
    if raw_path is not None and not isinstance(raw_path, str):
        return invalid_arguments("path must be a string", tool=_TOOL)
    if raw_id is not None and not isinstance(raw_id, str):
        return invalid_arguments("id must be a string", tool=_TOOL)

    path = (raw_path or "").strip()
    lesson_id = (raw_id or "").strip()
    if not path and not lesson_id:
        return invalid_arguments("path or id is required", tool=_TOOL)

    identifier = path or lesson_id
    if len(identifier) > MAX_LESSON_IDENTIFIER_LENGTH:
        return invalid_arguments("path or id is too long", tool=_TOOL)
    if "\x00" in identifier:
        return invalid_arguments("path or id contains a NUL byte", tool=_TOOL)

    remote_args = {"path": path} if path else {"id": lesson_id}

    if local_only():
        return local_only_response(_TOOL)

    try:
        payload = call_hosted(_TOOL, remote_args, timeout=_config.remote_timeout())
    except Exception as exc:
        return hosted_unavailable(_TOOL, exc)
    if not isinstance(payload, dict):
        return unexpected_reply(_TOOL)
    return payload
