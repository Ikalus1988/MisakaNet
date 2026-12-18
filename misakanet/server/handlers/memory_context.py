"""Memory context handler — proactive lesson injection at task start."""
from __future__ import annotations

import math

from .search import _exclude_drafts, _fallback_search, _get_search_state

_DEFAULT_TOP_N = 5
_MAX_TOP_N = 10


def _normalize_top_n(raw) -> int:
    """Coerce `top_n` into a safe integer in ``[1, _MAX_TOP_N]``.

    ``bool`` is rejected explicitly because it is an ``int`` subclass; non-numeric
    values and blanks fall back to the default, matching search's `top` handling
    with memory_context's smaller 10-lesson ceiling.
    """
    if raw is None or isinstance(raw, bool):
        return _DEFAULT_TOP_N
    if isinstance(raw, (int, float)):
        if isinstance(raw, float) and not math.isfinite(raw):
            return _DEFAULT_TOP_N
        value = int(raw)
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return _DEFAULT_TOP_N
        try:
            parsed = float(text)
        except ValueError:
            return _DEFAULT_TOP_N
        if not math.isfinite(parsed):
            return _DEFAULT_TOP_N
        value = int(parsed)
    else:
        return _DEFAULT_TOP_N
    return max(1, min(value, _MAX_TOP_N))


def handle_memory_context(args: dict) -> dict:
    """Pull relevant lessons as context for a task description.

    Intended to be called at the start of a task, so the agent has
    failure-memory injected into its context before it begins work.
    """
    if not isinstance(args, dict):
        return {
            "error": "arguments must be an object",
            "voice": "failure-warning",
        }

    raw_task = args.get("task")
    if raw_task is None:
        task = ""
    elif isinstance(raw_task, str):
        task = raw_task.strip()
    else:
        return {
            "error": "task must be a string",
            "hint": (
                "Describe the task you are about to perform as a string"
                " (e.g. 'set up ChromaDB RAG pipeline')."
            ),
            "voice": "failure-warning",
        }

    if not task:
        return {
            "error": "task is required",
            "hint": (
                "Describe the task you are about to perform"
                " (e.g. 'set up ChromaDB RAG pipeline')."
            ),
            "voice": "failure-warning",
        }

    raw_domain = args.get("domain")
    domain = raw_domain.strip() if isinstance(raw_domain, str) else None
    if not domain:
        domain = None
    top_n = _normalize_top_n(args.get("top_n"))
    # Backends apply LIMIT before we can exclude drafts, so over-fetch and
    # truncate to the caller's bound after filtering (same contract as search).
    fetch_n = top_n * 3

    HAS_SAG, SAG_DB, HAS_BM25, sag_search = _get_search_state()

    # Reuse the existing search infrastructure
    if HAS_SAG:
        results = sag_search(SAG_DB, task, domain=domain, top=fetch_n)
    elif HAS_BM25:
        from misakanet.search.engine import LESSONS, _load_docs_cached, _search_cached

        docs = _load_docs_cached(LESSONS, is_lesson=True)
        if domain:
            docs = [d for d in docs if (d.domain or "").lower() == domain.lower()]
        scored = _search_cached(task, docs)
        results = []
        for score, doc in scored[:fetch_n]:
            results.append({
                "title": doc.title,
                "path": str(doc.filepath),
                "score": round(score, 3),
                "domain": doc.domain,
                "status": doc.status,
            })
    else:
        results = _fallback_search(task, domain=domain, top=fetch_n)
        if results is None:
            results = []

    if results:
        results = _exclude_drafts(results)
        results = results[:top_n]

    # Build condensed context block for agent injection
    context_lines = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "Untitled")
        lesson_id = r.get("id") or r.get("path", "")
        problem = r.get("problem", "")
        fix = r.get("fix", "")
        entry = f"{i}. [{title}] ({lesson_id})"
        if problem:
            entry += f"\n   Problem: {problem[:200]}"
        if fix:
            entry += f"\n   Fix: {fix[:200]}"
        context_lines.append(entry)

    context_block = (
        "\n".join(context_lines)
        if context_lines
        else "(No matching lessons found)"
    )

    return {
        "task": task,
        "lesson_count": len(results),
        "lessons": results,
        "context_block": (
            f"## Relevant MisakaNet Lessons ({len(results)} found)\n"
            f"Task: {task}\n\n{context_block}\n\n"
            "Use these lessons to avoid known pitfalls. "
            "Search MisakaNet for more details if needed."
        ),
        "voice": "lesson-found" if results else "failure-warning",
    }
