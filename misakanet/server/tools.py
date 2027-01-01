"""MCP Tool definitions for the MisakaNet stdio server.

The stdio server is a thin proxy to https://misakanet.org/mcp: descriptions are
short and factual, and the seven shared tools use the hosted schema. Three
tools are deprecated local-only leftovers kept for this minor release
(misakanet_usage_status, misakanet_submit_usage, misakanet_memory_context);
misakanet_write_lesson has been retired and is no longer listed.
"""
from __future__ import annotations

import fnmatch
import os

TOOLS = [
    {
        "name": "misakanet_search",
        "description": (
            "Search MisakaNet's hosted public failure-lesson index by error text, "
            "keyword or topic. Thin proxy to https://misakanet.org/mcp; read-only, "
            "anonymous (per-address burst limit; MISAKANET_TOKEN lifts it). "
            "Choosing among the retrieval tools: an actual error or keyword in hand -> "
            "search; something risky about to run and no error yet -> preflight. "
            "Not for: risk verdict (use preflight). "
            "Deprecated stdio-only parameters explain/include_stale are not "
            "forwarded and will be removed in the next major release."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Redacted error text, keyword or topic."},
                "domain": {"type": "string", "description": "Optional domain filter."},
                "top": {"type": "integer", "description": "Maximum ranked results (1-40, default 5)."},
                "detail": {
                    "type": "string",
                    "enum": ["compact", "summary", "full"],
                    "description": "Progressive disclosure level.",
                },
                "kind": {
                    "type": "string",
                    "enum": ["all", "lessons", "evidence", "related"],
                    "description": "Result kind filter.",
                },
                "bm25_weight": {"type": "number", "description": "BM25 keyword weight (0-1)."},
                "metadata_weight": {"type": "number", "description": "Metadata bonus weight (0-1)."},
                "baseline_weight": {"type": "number", "description": "Baseline score weight (0-1)."},
                "explain": {
                    "type": "boolean",
                    "description": "[DEPRECATED] Ignored by the hosted proxy; removed next major.",
                },
                "include_stale": {
                    "type": "boolean",
                    "description": "[DEPRECATED] Ignored by the hosted proxy; removed next major.",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "misakanet_get_lesson",
        "description": (
            "Fetch one public MisakaNet lesson by path or id from the hosted endpoint. "
            "Read-only; content is truncated by the hosted service for context windows."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Lesson path such as lessons/core/foo.md."},
                "id": {"type": "string", "description": "Lesson id (filename stem)."},
            },
        },
    },
    {
        "name": "misakanet_submit_usage",
        "description": (
            "[DEPRECATED, removed next major] Report whether a lesson helped via the hosted "
            "REST endpoints (/api/helpful, /api/feedback). Nothing is stored locally; "
            "use misakanet_submit_intake for feedback instead."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lesson_id": {"type": "string", "description": "Lesson id that was used."},
                "tool": {"type": "string", "description": "Calling client name."},
                "outcome": {
                    "type": "string",
                    "description": "solved | partial | not-helpful.",
                },
            },
            "required": ["lesson_id"],
        },
    },
    {
        "name": "misakanet_submit_intake",
        "description": (
            "File an anonymous failure report or question on the hosted MisakaNet endpoint. "
            "Put the symptom in problem, then ## Root Cause and ## Fix sections when known; "
            "without a root cause a report cannot become a lesson (or set root_cause_unknown=true). "
            "Remote-only thin proxy: the hosted service creates the GitHub issue / dedup record. "
            "Returns outcome accepted | rejected | unknown; on unknown re-send the same problem "
            "text (hosted dedup is idempotent). No local queue is used."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {
                    "type": "string",
                    "enum": ["missing_lesson", "stale_lesson", "new_lesson_candidate", "question", "proposal"],
                    "description": "Intake kind; proposal is a plan/product request, never converted to a lesson.",
                },
                "problem": {"type": "string", "description": "Required symptom; include ## Root Cause and ## Fix sections when known."},
                "error": {"type": "string", "description": "Optional short error message."},
                "what_tried": {"type": "string", "description": "Optional: what was attempted."},
                "fix": {"type": "string", "description": "Optional: how it was resolved."},
                "root_cause_unknown": {
                    "type": "boolean",
                    "description": "True when reproduced but not diagnosed.",
                },
                "trigger": {"type": "string", "description": "Search trigger for lesson-shaped submissions."},
                "verification": {"type": "string", "description": "Checkable verification step."},
                "matched_lesson_id": {"type": "string", "description": "Related lesson id, if any."},
                "source": {"type": "string", "description": "Calling client name."},
                "contributor": {"type": "string", "description": "Optional contributor attribution."},
                "notify_email": {
                    "type": "string",
                    "description": "Optional question-answer email; ask the user first.",
                },
            },
            "required": ["problem"],
        },
    },
    {
        "name": "misakanet_preflight",
        "description": (
            "Check the risk level of an intended high-risk operation against hosted lesson "
            "triggers. Read-only thin proxy to https://misakanet.org/mcp. "
            "Choosing among the retrieval tools: an actual error or keyword in hand -> search; "
            "something risky about to run and no error yet -> preflight. "
            "Returns risk_level low | medium | high. Not for: finding lessons after an error (use search)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "description": "Operation about to run."},
                "context": {"type": "string", "description": "Optional extra context."},
            },
            "required": ["intent"],
        },
    },
    {
        "name": "misakanet_usage_status",
        "description": (
            "[DEPRECATED, removed next major] Legacy local quota/credits surface. Hosted reads "
            "have no daily quota or credits; this tool returns deprecation guidance only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"user": {"type": "string", "description": "[DEPRECATED] Ignored."}},
        },
    },
    {
        "name": "misakanet_register",
        "description": (
            "Proxy to the hosted misakanet_register tool. Returns the hosted node_id and "
            "Bearer token; nothing is persisted locally. Set MISAKANET_TOKEN to prove "
            "ownership when renewing an existing client_id."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "agent_type": {"type": "string", "description": "Client type label."},
                "client_id": {
                    "type": "string",
                    "description": "Stable 8-64 char identifier; keep it private like a key.",
                },
            },
        },
    },
    {
        "name": "misakanet_memory_context",
        "description": (
            "[DEPRECATED, removed next major] Thin wrapper over hosted misakanet_search "
            "(summary detail) returning a context block. Use misakanet_search directly."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Task description to look up."},
                "domain": {"type": "string", "description": "Optional domain filter."},
                "top_n": {"type": "integer", "description": "Maximum lessons (1-10, default 5)."},
            },
            "required": ["task"],
        },
    },
    {
        "name": "misakanet_me_events",
        "description": (
            "Read reuse evidence (E0/E3/E4) for one lesson from the hosted endpoint. "
            "Provide lesson_id or lesson_path as a string. Read-only thin proxy; no local fallback."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "lesson_id": {"type": "string", "description": "Lesson id (filename stem)."},
                "lesson_path": {"type": "string", "description": "Lesson path."},
            },
        },
    },
    {
        "name": "misakanet_me_inbox",
        "description": (
            "Check the status of a previously submitted intake on the hosted endpoint. "
            "Returns status answered | pending | converted | unknown; a legacy not_found is "
            "never returned. Read-only thin proxy; no auth required."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "intake_id": {"type": "string", "description": "e.g. issue-1528 or q-<dedup8>."},
                "dedup_key": {"type": "string", "description": "dedup_key from submit_intake."},
            },
        },
    },
]


def _filtered_tools() -> list[dict]:
    """Return TOOLS filtered by MISAKA_TOOL_FILTER env var."""
    tool_filter = os.environ.get("MISAKA_TOOL_FILTER", "").strip()
    if not tool_filter:
        return TOOLS

    is_allowlist = tool_filter.startswith("+")
    is_denylist = tool_filter.startswith("-")

    if not (is_allowlist or is_denylist):
        patterns = [p.strip() for p in tool_filter.split(",") if p.strip()]
        is_allowlist = True
    else:
        patterns = [p.strip() for p in tool_filter[1:].split(",") if p.strip()]

    if not patterns:
        return TOOLS

    def matches_any(tool_name: str) -> bool:
        return any(fnmatch.fnmatch(tool_name, p) for p in patterns)

    if is_allowlist:
        return [t for t in TOOLS if matches_any(t["name"])]
    return [t for t in TOOLS if not matches_any(t["name"])]


ANNOTATIONS: dict[str, dict[str, bool]] = {
    "misakanet_search": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    "misakanet_get_lesson": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    "misakanet_preflight": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    "misakanet_me_events": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    "misakanet_me_inbox": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    "misakanet_memory_context": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True},
    "misakanet_register": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "misakanet_submit_intake": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": False},
    "misakanet_usage_status": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    "misakanet_submit_usage": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
}

_unannotated = [tool["name"] for tool in TOOLS if tool["name"] not in ANNOTATIONS]
if _unannotated:
    raise RuntimeError(
        "every tool needs an entry in ANNOTATIONS — a client reads those hints to decide what it "
        f"may call without asking a human. Missing: {_unannotated}"
    )
for _tool in TOOLS:
    _tool["annotations"] = ANNOTATIONS[_tool["name"]]
