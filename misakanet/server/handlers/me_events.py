"""`misakanet_me_events` on the local stdio server — a proxy, and why it has to be one.

Why this file exists (2026-09-30, owner decision D4=A; intake #2000 / #2486)
--------------------------------------------------------------------------
The local stdio server had no `misakanet_me_events` while the hosted endpoint did, so the skill's
own reuse-evidence step — the one flow that asks an agent to verify its contribution was reused —
answered `Unknown tool: misakanet_me_events` on a local install. Neither tool set contained the
other.

The evidence the tool returns (observed retrieval by distinct clients, helpful votes,
regression-benchmark citations) is aggregated by the worker against its D1 `search_signals` table,
KV store and
`data/regression_queries.json`, so a checkout *cannot* compute it locally: it is a read of the
caller's reuse evidence **from the hosted service**. This handler is that read, using the same MCP
JSON-RPC client the repo's CLI already uses (`misakanet/remote.py`) rather than a second,
hand-rolled POST.

Degradation is explicit, not silent and not a crash (2026-09-30)
----------------------------------------------------------------
With no network the handler returns `{error, code: "hosted_endpoint_unavailable", hint}` instead of
raising. Raising would become a JSON-RPC internal error (`protocol.main`) — diagnosable, but
returning `{events: []}` would be worse: it reads as "no reuse evidence", which is a *different and
false* claim from "the evidence could not be read".
"""
from __future__ import annotations

from misakanet import remote
from misakanet.mcp_reply import McpReplyUnreadable, McpRpcError

# The hosted read is a couple of KV lookups plus one JSON fetch; 30s is the CLI default for a full
# search. Keep the proxy short so a black-holed connection fails this call, not the session.
_TIMEOUT_SECONDS = 15.0

_TOOL = "misakanet_me_events"


def _invalid_reference(field: str) -> dict:
    return {
        "error": f"{field} must be a string",
        "code": "invalid_lesson_reference",
        "hint": (
            "Pass lesson_id (the filename stem, e.g. 'dco-auto-fix-workflow') or lesson_path "
            "(e.g. 'lessons/core/dco-auto-fix-workflow.md') as a string, not a number or object."
        ),
    }


def _hosted_unavailable(exc: BaseException) -> dict:
    # Honest offline answer. There is deliberately no local fallback: this evidence is aggregated
    # server-side, so "could not read it" must not look like "there is none".
    detail = str(exc) or type(exc).__name__
    return {
        "error": detail,
        "code": "hosted_endpoint_unavailable",
        "tool": _TOOL,
        "hint": (
            f"{_TOOL} reads reuse evidence from the hosted endpoint ({remote.endpoint()}); a "
            "local stdio install has no local copy of it. Retry when the network is available."
        ),
    }


def handle_me_events(args: dict) -> dict:
    """Proxy `misakanet_me_events` to the hosted endpoint.

    Argument validation mirrors the worker's definition (the `oneOf` branch set): at least one of
    `lesson_id` / `lesson_path`, the latter accepted because the endpoint derives the id from the
    path the same way. An empty reference is refused before spending a network round-trip — and the
    hosted server would answer the same error anyway. Non-string references are refused rather
    than coerced with `str()` (which would send a meaningless lookup or crash on a list).
    """
    if not isinstance(args, dict):
        return {
            "error": "arguments must be an object",
            "code": "invalid_lesson_reference",
            "hint": "Pass a JSON object with lesson_id or lesson_path as a string.",
        }

    references: dict[str, str] = {}
    for field in ("lesson_id", "lesson_path"):
        raw = args.get(field)
        if raw is None:
            references[field] = ""
        elif isinstance(raw, str):
            references[field] = raw.strip()
        else:
            return _invalid_reference(field)

    lesson_id = references["lesson_id"]
    lesson_path = references["lesson_path"]
    if not lesson_id and not lesson_path:
        return {
            "error": "lesson_id or lesson_path is required",
            "code": "missing_lesson_reference",
            "hint": (
                "Pass lesson_id (the filename stem, e.g. 'dco-auto-fix-workflow') or lesson_path "
                "(e.g. 'lessons/core/dco-auto-fix-workflow.md')."
            ),
        }

    payload: dict[str, str] = {}
    if lesson_id:
        payload["lesson_id"] = lesson_id
    if lesson_path:
        payload["lesson_path"] = lesson_path

    try:
        result = remote.call(_TOOL, payload, timeout=_TIMEOUT_SECONDS)
    except (remote.RemoteError, McpReplyUnreadable, McpRpcError, OSError) as exc:
        return _hosted_unavailable(exc)
    except Exception as exc:  # noqa: BLE001 - a read failure must never become a protocol crash
        return _hosted_unavailable(exc)

    if not isinstance(result, dict):
        return {
            "error": "hosted endpoint answered with something that is not a tool payload",
            "code": "hosted_endpoint_unavailable",
            "tool": _TOOL,
            "hint": "Retry when the network is available.",
        }
    return result
