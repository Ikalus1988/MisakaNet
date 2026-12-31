"""Memory context handler — proactive lesson injection at task start."""
from __future__ import annotations

import math
import os
from pathlib import Path

from .search import _exclude_drafts, _fallback_search, _get_search_state

_DEFAULT_TOP_N = 5
_MAX_TOP_N = 10
_LOCAL_ONLY_ENV = "MISAKANET_SERVER_LOCAL_ONLY"
_TRUTHY = {"1", "true", "yes", "on"}
_REMOTE_TIMEOUT_SECONDS = 30
_REMOTE_UNAVAILABLE_HINT = (
    "Clone the repository for local lessons, check MISAKANET_ENDPOINT, "
    "or set MISAKANET_SERVER_LOCAL_ONLY=1 to force local-only behavior"
)
# Keep only the search-result fields the context surface uses. In particular
# `content` is deliberately not passed through, even if a hosted payload has it.
_REMOTE_RESULT_FIELDS = (
    "id",
    "title",
    "path",
    "status",
    "domain",
    "problem",
    "fix",
    "summary",
    "tags",
    "score",
    "freshness",
    "evidence_level",
    "kind",
)


def _local_only() -> bool:
    """Whether the operator forced local-only behavior (air-gapped/test runs)."""
    raw = os.environ.get(_LOCAL_ONLY_ENV)
    if raw is not None:
        return raw.strip().lower() in _TRUTHY
    from misakanet.server import _config

    shared = getattr(_config, "local_only", None)
    if callable(shared):
        try:
            return bool(shared())
        except Exception:
            return False
    if isinstance(shared, bool):
        return shared
    return False


def _has_local_corpus() -> bool:
    """Whether this checkout carries a local lesson corpus to search.

    An installed wheel has neither `lessons/` nor `data/lessons.json`; asking the
    local backends then returns an empty result that looks like a real miss.
    The check is read-only and does not create any directory.
    """
    from misakanet.server import _config

    shared = getattr(_config, "has_local_corpus", None)
    if callable(shared):
        try:
            return bool(shared())
        except Exception:
            pass
    elif isinstance(shared, bool):
        return shared

    root = getattr(_config, "REPO_ROOT", None)
    if root is None:
        return False
    try:
        root = Path(root)
        lessons_dir = root / "lessons"
        if lessons_dir.is_dir() and any(
            path.is_file() for path in lessons_dir.rglob("*.md")
        ):
            return True
        return (root / "data" / "lessons.json").is_file()
    except OSError:
        return False


def _hosted_unavailable(message: str, *, code: str = "hosted_endpoint_unavailable") -> dict:
    return {
        "error": message,
        "code": code,
        "hint": _REMOTE_UNAVAILABLE_HINT,
        "voice": "failure-warning",
    }


def _is_draft_result(result: dict) -> bool:
    status = result.get("status")
    if isinstance(status, str) and status.strip().lower() == "draft":
        return True
    path = result.get("path")
    if isinstance(path, str):
        segments = path.replace("\\", "/").lower().split("/")
        if "draft" in segments or "drafts" in segments:
            return True
    return False


def _clean_remote_result(result: dict) -> dict:
    cleaned = {key: result[key] for key in _REMOTE_RESULT_FIELDS if key in result}
    if not cleaned.get("id") and cleaned.get("path"):
        cleaned["id"] = cleaned["path"]
    return cleaned


def _handle_remote_memory_context(task: str, domain: str | None, top_n: int) -> dict:
    """Proxy memory_context to the hosted search when there is no local corpus."""
    from misakanet import remote

    arguments = {"query": task, "top": top_n, "detail": "summary"}
    if domain:
        arguments["domain"] = domain
    try:
        payload = remote.call(
            "misakanet_search",
            arguments,
            timeout=_REMOTE_TIMEOUT_SECONDS,
        )
    except remote.RemoteError as exc:
        return _hosted_unavailable(f"hosted search unavailable: {exc}")
    except Exception as exc:
        return _hosted_unavailable(f"hosted search unavailable: {exc}")

    if not isinstance(payload, dict):
        return _hosted_unavailable("hosted search returned an unreadable response")

    if payload.get("error"):
        error = payload.get("error")
        if not isinstance(error, str):
            error = str(error)
        raw_code = payload.get("code")
        code = (
            raw_code
            if isinstance(raw_code, str) and raw_code
            else "hosted_endpoint_unavailable"
        )
        raw_hint = payload.get("hint")
        hint = (
            raw_hint
            if isinstance(raw_hint, str) and raw_hint
            else _REMOTE_UNAVAILABLE_HINT
        )
        return {
            "error": error,
            "code": code,
            "hint": hint,
            "voice": "failure-warning",
        }

    raw_results = payload.get("results")
    if not isinstance(raw_results, list):
        return _hosted_unavailable("hosted search returned no results list")

    results = []
    for raw_result in raw_results:
        if not isinstance(raw_result, dict):
            continue
        if _is_draft_result(raw_result):
            continue
        results.append(_clean_remote_result(raw_result))
        if len(results) >= top_n:
            break

    context_lines = []
    for i, result in enumerate(results, 1):
        title = result.get("title") or "Untitled"
        lesson_id = result.get("id") or result.get("path", "")
        problem = result.get("problem") or ""
        fix = result.get("fix") or ""
        if not isinstance(problem, str):
            problem = str(problem)
        if not isinstance(fix, str):
            fix = str(fix)
        entry = f"{i}. [{title}] ({lesson_id})"
        if problem:
            entry += f"\n   Problem: {problem[:200]}"
        if fix:
            entry += f"\n   Fix: {fix[:200]}"
        context_lines.append(entry)

    context_body = (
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
            f"Task: {task}\n\n{context_body}\n\n"
            "Use these lessons to avoid known pitfalls. "
            "Search MisakaNet for more details if needed."
        ),
        "voice": "lesson-found" if results else "failure-warning",
    }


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

    if not _has_local_corpus() and not _local_only():
        return _handle_remote_memory_context(task, domain, top_n)

    # Backends apply LIMIT before we can exclude drafts, so over-fetch and
    # truncate to the caller's bound after filtering (same contract as search).
    fetch_n = top_n * 3

    HAS_SAG, SAG_DB, HAS_BM25, sag_search = _get_search_state()

    # Reuse the existing search infrastructure
    if HAS_SAG:
        results = sag_search(SAG_DB, task, domain=domain, top=fetch_n)
    elif HAS_BM25:
        from misakanet.search.engine import _load_docs_cached, _search_cached
        from misakanet.server import _config

        lessons_dir = _config.local_corpus_root() / "lessons"
        docs = _load_docs_cached(lessons_dir, is_lesson=True)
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
