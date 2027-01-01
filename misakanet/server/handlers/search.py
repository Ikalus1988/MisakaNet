"""Search handler — thin proxy to the hosted ``misakanet_search`` tool.

The stdio server keeps no local corpus, BM25/SAG index, fallback index or gap
log. Arguments are validated for shape, then forwarded to the hosted endpoint;
the hosted payload is returned unchanged.
"""
from __future__ import annotations

import math

from .. import _config
from ._remote import (
    call_hosted,
    hosted_unavailable,
    invalid_arguments,
    local_only,
    local_only_response,
    unexpected_reply,
)

_TOOL = "misakanet_search"
MAX_SEARCH_TOP = 40
DEFAULT_SEARCH_TOP = 5
MAX_SEARCH_QUERY_LENGTH = 2000
_VALID_KINDS = {"all", "lessons", "evidence", "related"}
_VALID_DETAIL = {"compact", "summary", "full"}
_DEPRECATED_PARAMS = ("explain", "include_stale")


def _normalize_top(raw) -> int:
    if raw is None or isinstance(raw, bool):
        return DEFAULT_SEARCH_TOP
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and not math.isfinite(raw):
            return DEFAULT_SEARCH_TOP
        value = int(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return DEFAULT_SEARCH_TOP
        try:
            parsed = float(text)
        except ValueError:
            return DEFAULT_SEARCH_TOP
        if not math.isfinite(parsed):
            return DEFAULT_SEARCH_TOP
        value = int(parsed)
    else:
        return DEFAULT_SEARCH_TOP
    return max(1, min(value, MAX_SEARCH_TOP))


def handle_search(args: dict) -> dict:
    if not isinstance(args, dict):
        return invalid_arguments("arguments must be an object", tool=_TOOL)

    raw_query = args.get("query", "")
    query = raw_query.strip() if isinstance(raw_query, str) else ""
    if not query:
        return invalid_arguments("query is required", tool=_TOOL)
    if len(query) > MAX_SEARCH_QUERY_LENGTH:
        return {
            "error": "query is too long",
            "code": "invalid_arguments",
            "tool": _TOOL,
            "hint": f"Keep the query at or under {MAX_SEARCH_QUERY_LENGTH} characters.",
            "max_length": MAX_SEARCH_QUERY_LENGTH,
            "side_effect": "none",
        }

    remote_args: dict = {"query": query}
    raw_domain = args.get("domain")
    if isinstance(raw_domain, str) and raw_domain.strip():
        remote_args["domain"] = raw_domain.strip()
    elif raw_domain is not None and not isinstance(raw_domain, str):
        return invalid_arguments("domain must be a string", tool=_TOOL)

    if args.get("top") is not None:
        remote_args["top"] = _normalize_top(args.get("top"))
    else:
        remote_args["top"] = DEFAULT_SEARCH_TOP

    raw_detail = args.get("detail")
    if raw_detail is not None:
        if not isinstance(raw_detail, str) or raw_detail not in _VALID_DETAIL:
            return invalid_arguments(
                "detail must be one of: compact, summary, full", tool=_TOOL)
        remote_args["detail"] = raw_detail

    raw_kind = args.get("kind")
    if raw_kind is not None:
        if not isinstance(raw_kind, str) or raw_kind not in _VALID_KINDS:
            return invalid_arguments(
                "kind must be one of: all, lessons, evidence, related", tool=_TOOL)
        remote_args["kind"] = raw_kind

    for weight in ("bm25_weight", "metadata_weight", "baseline_weight"):
        value = args.get(weight)
        if value is None:
            continue
        try:
            parsed = float(value)
        except (ValueError, TypeError, OverflowError):
            continue
        if math.isfinite(parsed):
            remote_args[weight] = parsed

    deprecated_used = [name for name in _DEPRECATED_PARAMS if args.get(name) is not None]

    if local_only():
        return local_only_response(_TOOL)

    try:
        payload = call_hosted(_TOOL, remote_args, timeout=_config.remote_timeout())
    except Exception as exc:
        return hosted_unavailable(_TOOL, exc)
    if not isinstance(payload, dict):
        return unexpected_reply(_TOOL)
    result = dict(payload)
    if deprecated_used:
        result["deprecated_parameters"] = deprecated_used
        result["deprecation_notice"] = (
            "explain/include_stale are deprecated on the stdio proxy and were "
            "not forwarded to the hosted endpoint; they will be removed in the "
            "next major release."
        )
    return result
