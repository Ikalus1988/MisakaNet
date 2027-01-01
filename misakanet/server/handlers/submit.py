"""Intake and usage-report handlers for the MisakaNet stdio server.

``misakanet_submit_intake`` is remote-only: the hosted endpoint is the only
place an intake becomes a GitHub issue or dedup record. Transport failures are
reported as ``outcome: "unknown"`` instead of a local-queue fake success.

``misakanet_submit_usage`` is deprecated (kept for this minor release): it
reports helpful/feedback signals to the hosted REST endpoints and never claims
to have stored anything locally when offline.
"""
from __future__ import annotations

import json as _json
import os as _os
import urllib.error as _url_error
import urllib.request as _url_request

from .. import _config
from ._remote import call_hosted, local_only, local_only_response

_TOOL_INTAKE = "misakanet_submit_intake"
_TOOL_USAGE = "misakanet_submit_usage"

# Every field the hosted `misakanet_submit_intake` schema accepts. Keeping the
# explicit list means an unknown key is dropped instead of silently changing
# the hosted contract.
_INTAKE_TEXT_FIELDS = (
    "kind", "problem", "error", "what_tried", "fix", "trigger", "verification",
    "matched_lesson_id", "source", "contributor", "notify_email",
)
_INTAKE_BOOL_FIELDS = ("root_cause_unknown",)
_INTAKE_FIELDS = _INTAKE_TEXT_FIELDS + _INTAKE_BOOL_FIELDS

_USAGE_DEPRECATION = (
    "misakanet_submit_usage is deprecated and will be removed in the next major "
    "release; use misakanet_submit_intake for feedback or call the hosted REST "
    "endpoints directly."
)


def _with_usage_deprecation(result: dict) -> dict:
    out = dict(result)
    out["deprecated"] = True
    out["deprecation_notice"] = _USAGE_DEPRECATION
    return out


def _post_json(base: str, path: str, payload: dict) -> tuple[int, dict]:
    """POST JSON to the worker API; returns (status, parsed body)."""
    data = _json.dumps(payload).encode("utf-8")
    req = _url_request.Request(
        base + path,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "MisakaNet-MCP"},
    )
    with _url_request.urlopen(req, timeout=10) as resp:
        body = resp.read() or b"{}"
        parsed = _json.loads(body.decode("utf-8", errors="replace"))
        return resp.status, parsed if isinstance(parsed, dict) else {}


def handle_submit_usage(args: dict) -> dict:
    """Deprecated usage report (worker REST endpoints)."""
    if not isinstance(args, dict):
        return _with_usage_deprecation({
            "error": "arguments must be an object",
            "guidance": "Pass a JSON object with lesson_id and outcome.",
            "voice": "failure-warning",
            "side_effect": "none",
        })

    raw_lesson_id = args.get("lesson_id", "")
    if raw_lesson_id is not None and not isinstance(raw_lesson_id, str):
        return _with_usage_deprecation({
            "error": "lesson_id must be a string",
            "guidance": (
                "Provide the lesson ID"
                " (e.g. 'auto-merge-ci-pipeline')."
                " Use misakanet_search to discover lesson IDs by topic."
            ),
            "voice": "failure-warning",
            "side_effect": "none",
        })
    lesson_id = (raw_lesson_id or "").strip()

    if not lesson_id:
        return _with_usage_deprecation({
            "error": "lesson_id is required",
            "guidance": (
                "Provide the lesson ID"
                " (e.g. 'auto-merge-ci-pipeline')."
                " Use misakanet_search to discover lesson IDs by topic."
            ),
            "voice": "failure-warning",
            "side_effect": "none",
        })

    raw_tool = args.get("tool", "unknown")
    if raw_tool is not None and not isinstance(raw_tool, str):
        return _with_usage_deprecation({
            "error": "tool must be a string",
            "lesson_id": lesson_id,
            "voice": "failure-warning",
            "side_effect": "none",
        })
    tool = (raw_tool or "unknown").strip() or "unknown"

    raw_outcome = args.get("outcome", "unknown")
    if raw_outcome is not None and not isinstance(raw_outcome, str):
        return _with_usage_deprecation({
            "error": "outcome must be a string",
            "lesson_id": lesson_id,
            "tool": tool,
            "voice": "failure-warning",
            "side_effect": "none",
        })
    outcome = (raw_outcome or "unknown").strip() or "unknown"

    raw_query = args.get("query", "")
    if raw_query is not None and not isinstance(raw_query, str):
        return _with_usage_deprecation({
            "error": "query must be a string",
            "lesson_id": lesson_id,
            "tool": tool,
            "outcome": outcome,
            "voice": "failure-warning",
            "side_effect": "none",
        })
    query = (raw_query or "").strip() or lesson_id

    if outcome not in ("solved", "partial", "not-helpful"):
        return _with_usage_deprecation({
            "lesson_id": lesson_id,
            "tool": tool,
            "outcome": outcome,
            "status": "error",
            "error": f"Unknown outcome: {outcome!r}",
            "side_effect": "none",
        })

    if local_only():
        response = local_only_response(_TOOL_USAGE)
        response.update({"status": "error", "outcome": outcome, "lesson_id": lesson_id})
        return _with_usage_deprecation(response)

    base = _os.environ.get("MISAKANET_API_BASE", "https://misakanet.org").rstrip("/")
    report = {
        "lesson_id": lesson_id,
        "tool": tool,
        "outcome": outcome,
        "voice": "pair-success",
    }
    try:
        if outcome == "solved":
            status, body = _post_json(base, "/api/helpful", {"lesson_id": lesson_id})
            report.update(
                status="submitted",
                remote="helpful",
                helpful_count=body.get("count", 0),
                side_effect="sent",
            )
        else:
            feedback = "too_basic" if outcome == "partial" else "irrelevant"
            status, body = _post_json(base, "/api/feedback", {
                "query": str(query)[:200],
                "lesson_id": str(lesson_id)[:200],
                "feedback": feedback,
                "ts": None,
            })
            report.update(
                status="submitted",
                remote="feedback",
                feedback=feedback,
                accepted=body.get("accepted", 0),
                side_effect="sent",
            )
    except (OSError, _url_error.URLError, _url_error.HTTPError, ValueError) as exc:
        # Nothing is recorded locally: say honestly that the server did not answer.
        report.update(
            status="unknown",
            error=f"hosted endpoint unavailable: {exc}",
            code="hosted_endpoint_unavailable",
            note=(
                "The report did not get a response and was NOT stored locally. "
                "Retry when the network is available."
            ),
            side_effect="unknown",
        )
    return _with_usage_deprecation(report)


def _intake_outcome(result: dict) -> str:
    if (
        result.get("submitted") is True
        or result.get("duplicate") is True
        or result.get("answered") is True
        or result.get("converted") is True
    ):
        return "accepted"
    if result.get("error") or result.get("submitted") is False:
        return "rejected"
    return "unknown"


def _classify_intake_payload(result: dict) -> dict:
    out = dict(result)
    out["delivery"] = "remote"
    out["outcome"] = _intake_outcome(result)
    return out


def _intake_rejected(error: str, *, detail: str, code: str = "hosted_rejected",
                     hint: str = "Nothing was filed. Fix the request and retry.") -> dict:
    return {
        "outcome": "rejected",
        "submitted": False,
        "error": error,
        "code": code,
        "detail": detail,
        "tool": _TOOL_INTAKE,
        "side_effect": "none",
        "hint": hint,
    }


def _intake_unknown(error: str, *, detail: str, code: str = "remote_outcome_unknown") -> dict:
    return {
        "outcome": "unknown",
        "status": "unknown",
        "error": error,
        "code": code,
        "detail": detail,
        "tool": _TOOL_INTAKE,
        "side_effect": "unknown",
        "hint": (
            "The request may or may not have reached MisakaNet. Re-send the SAME "
            "problem text and kind — the hosted endpoint deduplicates identical "
            "submissions and returns the original result. Do not treat this as rejected."
        ),
    }


def _classify_intake_failure(exc: BaseException) -> dict:
    detail = f"{type(exc).__name__}: {exc}"
    text = str(exc)
    if "answered HTTP 4" in text:
        return _intake_rejected(
            f"hosted endpoint rejected the request: {text}",
            detail=detail,
            hint="The hosted endpoint answered with an HTTP client error; nothing was filed.",
        )
    return _intake_unknown("hosted endpoint did not answer definitively", detail=detail)


def handle_submit_intake(args: dict) -> dict:
    """File an intake on the hosted endpoint. No local queue, no fake success."""
    if not isinstance(args, dict):
        return {
            "outcome": "rejected",
            "submitted": False,
            "error": "arguments must be an object",
            "code": "invalid_arguments",
            "tool": _TOOL_INTAKE,
            "side_effect": "none",
            "hint": "Describe the failure or gap in a JSON object with problem.",
        }

    raw_problem = args.get("problem", "")
    if raw_problem is None or (isinstance(raw_problem, str) and not raw_problem.strip()):
        return _intake_rejected(
            "problem is required",
            detail="problem is required",
            code="invalid_arguments",
            hint="Describe the failure or gap you encountered.",
        )
    if not isinstance(raw_problem, str):
        return _intake_rejected(
            "problem must be a string",
            detail="problem must be a string",
            code="invalid_arguments",
            hint="Describe the failure or gap you encountered as text.",
        )

    invalid: list[str] = []
    payload: dict = {}
    for field in _INTAKE_TEXT_FIELDS:
        value = args.get(field)
        if value is None:
            continue
        if not isinstance(value, str):
            invalid.append(f"{field} must be a string")
            continue
        if value != "":
            payload[field] = value
    for field in _INTAKE_BOOL_FIELDS:
        if field not in args or args.get(field) is None:
            continue
        value = args.get(field)
        if not isinstance(value, bool):
            invalid.append(f"{field} must be a boolean")
            continue
        payload[field] = value

    if invalid:
        return _intake_rejected(
            "Invalid field types: " + ", ".join(invalid),
            detail="; ".join(invalid),
            code="invalid_arguments",
            hint="All intake fields must match the hosted schema types.",
        )

    if local_only():
        response = local_only_response(_TOOL_INTAKE)
        response.update({"outcome": "rejected", "submitted": False})
        return response

    try:
        result = call_hosted(_TOOL_INTAKE, payload, timeout=_config.remote_timeout())
    except Exception as exc:  # RemoteError, McpRpcError, OSError
        return _classify_intake_failure(exc)
    if not isinstance(result, dict):
        return _intake_unknown(
            "hosted endpoint answered with something that is not a tool payload",
            detail=repr(result)[:200],
            code="unexpected_reply",
        )
    return _classify_intake_payload(result)
