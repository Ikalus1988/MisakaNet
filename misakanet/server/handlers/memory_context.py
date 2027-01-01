"""Deprecated ``misakanet_memory_context`` handler.

Hosted MisakaNet has no separate memory-context tool. This handler is kept for
this minor release as a thin wrapper over the hosted ``misakanet_search``
(summary detail) and will be removed in the next major release.
"""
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

_TOOL = "misakanet_memory_context"
_DEFAULT_TOP_N = 5
_MAX_TOP_N = 10
_REMOTE_RESULT_FIELDS = (
    "id", "title", "path", "status", "domain", "problem", "fix", "summary",
    "tags", "score", "freshness", "evidence_level", "kind",
)
_DEPRECATION = (
    "misakanet_memory_context is deprecated and will be removed in the next "
    "major release; use misakanet_search directly."
)


def _normalize_top_n(raw) -> int:
    if raw is None or isinstance(raw, bool):
        return _DEFAULT_TOP_N
    if isinstance(raw, (int, float)):
        value = int(raw)
    elif isinstance(raw, str):
        try:
            value = int(float(raw.strip()))
        except ValueError:
            return _DEFAULT_TOP_N
    else:
        return _DEFAULT_TOP_N
    return max(1, min(value, _MAX_TOP_N))


def _clean_result(result: dict) -> dict:
    cleaned = {key: result[key] for key in _REMOTE_RESULT_FIELDS if key in result}
    if not cleaned.get("id") and cleaned.get("path"):
        cleaned["id"] = cleaned["path"]
    return cleaned


def handle_memory_context(args: dict) -> dict:
    if not isinstance(args, dict):
        return invalid_arguments("arguments must be an object", tool=_TOOL)

    raw_task = args.get("task")
    if raw_task is None or (isinstance(raw_task, str) and not raw_task.strip()):
        return invalid_arguments("task is required", tool=_TOOL)
    if not isinstance(raw_task, str):
        return invalid_arguments("task must be a string", tool=_TOOL)
    task = raw_task.strip()

    raw_domain = args.get("domain")
    if raw_domain is not None and not isinstance(raw_domain, str):
        return invalid_arguments("domain must be a string", tool=_TOOL)
    domain = raw_domain.strip() if isinstance(raw_domain, str) and raw_domain.strip() else None

    top_n = _normalize_top_n(args.get("top_n"))

    if local_only():
        return local_only_response(_TOOL)

    remote_args: dict = {"query": task, "top": top_n, "detail": "summary"}
    if domain:
        remote_args["domain"] = domain
    try:
        payload = call_hosted("misakanet_search", remote_args,
                              timeout=_config.remote_timeout())
    except Exception as exc:
        response = hosted_unavailable(_TOOL, exc)
        response.update({"deprecated": True, "deprecation_notice": _DEPRECATION})
        return response
    if not isinstance(payload, dict):
        response = unexpected_reply(_TOOL)
        response.update({"deprecated": True, "deprecation_notice": _DEPRECATION})
        return response
    if payload.get("error"):
        response = dict(payload)
        response.update({"deprecated": True, "deprecation_notice": _DEPRECATION})
        return response

    raw_results = payload.get("results") or []
    results = [
        _clean_result(r) for r in raw_results
        if isinstance(r, dict) and str(r.get("status") or "").lower() != "draft"
    ][:top_n]

    context_lines = []
    for index, result in enumerate(results, 1):
        title = result.get("title", "Untitled")
        lesson_id = result.get("id") or result.get("path", "")
        problem = result.get("problem", "")
        fix = result.get("fix", "")
        entry = f"{index}. [{title}] ({lesson_id})"
        if problem:
            entry += f"\n   Problem: {problem[:200]}"
        if fix:
            entry += f"\n   Fix: {fix[:200]}"
        context_lines.append(entry)

    return {
        "task": task,
        "lesson_count": len(results),
        "lessons": results,
        "context_block": (
            f"## Relevant MisakaNet Lessons ({len(results)} found)\n"
            f"Task: {task}\n\n"
            + ("\n".join(context_lines) if context_lines else "(No matching lessons found)")
            + "\n\nUse these lessons to avoid known pitfalls."
        ),
        "deprecated": True,
        "deprecation_notice": _DEPRECATION,
    }
