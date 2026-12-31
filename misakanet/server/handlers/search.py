"""MisakaNet search handler with progressive disclosure."""
from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime, timezone
from pathlib import Path

from .. import _config
from .._config import _init_search

REPO_ROOT = _config.REPO_ROOT
_INITIAL_REPO_ROOT = REPO_ROOT


def _repo_root():
    """Repo root that follows monkeypatches on either this module or ``_config``."""
    if REPO_ROOT != _INITIAL_REPO_ROOT:
        return REPO_ROOT
    return _config.REPO_ROOT

# ── Query-intent routing (Issue #1441) ──
_LESSON_INTENT_RE = re.compile(
    r"(lesson|lessons|learned|踩坑|记录|经验|memory|remember|preference)",
    re.IGNORECASE,
)
_EVIDENCE_INTENT_RE = re.compile(
    r"(evidence|被用过|多少人|E4|验证|verification|引用次数|usage\s*(?:count|of|number|次数|数))",
    re.IGNORECASE,
)


#: Mirrors the hosted worker's `SEARCH_TOP_MAX`: MCP `top` is bounded to the
#: same 40-row window as a top-k enrichment page (D1 batches of 40).
MAX_SEARCH_TOP = 40
DEFAULT_SEARCH_TOP = 5
#: Bound oversized free-text queries before intent regex / tokenisation work.
MAX_SEARCH_QUERY_LENGTH = 2000


def _normalize_top(raw) -> int:
    """Coerce `top` into a safe integer in ``[1, MAX_SEARCH_TOP]``.

    ``True``/``False`` are rejected explicitly because ``bool`` is an ``int``
    subclass in Python. Non-integers (and non-numeric strings) fall back to the
    default, matching the hosted worker's ``clampSearchTop`` semantics.
    """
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


def _detect_kind(query: str, explicit_kind: str | None = None) -> str:
    """Detect search kind from query intent or explicit parameter.

    Priority: explicit > auto-detected > 'all'.
    """
    if not isinstance(query, str):
        query = ""
    if isinstance(explicit_kind, str) and explicit_kind and explicit_kind != "all":
        return explicit_kind
    if _LESSON_INTENT_RE.search(query):
        return "lessons"
    if _EVIDENCE_INTENT_RE.search(query):
        return "evidence"
    return "all"

# Gap analysis: log zero-result queries (Issue #1164)
#
# The path is overridable because a *test* drives this handler for real: `tests/test_mcp_server.py` is a
# smoke script that calls `handle_request` directly, and before this override existed every one of its
# no-result searches appended a line to the developer's own `data/search_gaps.jsonl`. That file is the
# local input for "which lessons are missing" (`scripts/demand_board.py`), and it had reached 278 rows
# whose largest entries were test traffic — `quantum computing error correction` ×105 and
# `draft test lesson` ×49 — so the signal it exists to provide was mostly noise. `tests/conftest.py`
# points this at a per-session temporary directory, and the smoke script points it at one for itself when
# it is run directly rather than under pytest.
GAP_LOG_ENV = "MISAKANET_GAP_LOG"
_GAPS_FILE = Path(os.environ.get(GAP_LOG_ENV) or (REPO_ROOT / "data" / "search_gaps.jsonl"))


def _log_search_gap(query: str, source: str) -> None:
    """Log a zero-result search query for gap analysis."""
    try:
        entry = {
            "query": query,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "result_count": 0,
            "source": source,
        }
        _GAPS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(_GAPS_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception:
        pass  # Non-critical, don't break search


def _no_match_feedback(query: str) -> dict:
    """Return an actionable continuation for a query with no lesson match."""
    return {
        "no_match": True,
        "query": query,
        "suggestion": (
            "No MisakaNet lesson matched this query. Call "
            "misakanet_submit_intake with kind=\"missing_lesson\" to report "
            "the knowledge gap."
        ),
        "intake": {
            "tool": "misakanet_submit_intake",
            "args": {
                "kind": "missing_lesson",
                "problem": "<short description of the failure>",
                "error": query,
                "source": "mcp",
            },
        },
    }

# Lazy init on first call
_SEARCH_STATE = None


def _get_search_state():
    global _SEARCH_STATE
    if _SEARCH_STATE is None:
        _SEARCH_STATE = _init_search()
    return _SEARCH_STATE


def _fallback_search(query: str, domain: str = None, top: int = 5) -> list | None:
    """Lightweight keyword search from lessons.json — stdlib-only.

    Used when SAG-Lite and BM25 are both unavailable (e.g. Glama sandbox).
    Returns None if lessons.json is not found (caller should show error).
    Returns [] if lessons.json exists but no matches (caller should show empty results).
    """
    # Try multiple locations for lessons.json
    root = _repo_root()
    candidates = [
        root / "data" / "lessons.json",
        root / "lessons.json",
    ]
    snapshot = os.environ.get("MISAKANET_D1_CORPUS_DIR")
    if snapshot:
        candidates.insert(0, Path(snapshot).expanduser().resolve() / "lessons.json")
    lessons = None
    for path in candidates:
        if path.exists():
            try:
                lessons = json.loads(
                    path.read_text(encoding="utf-8", errors="replace")
                )
                break
            except Exception:
                continue

    if not lessons or not isinstance(lessons, list):
        return None

    q = query.lower()
    q_words = [w for w in q.split() if len(w) > 2]
    scored = []

    for lesson in lessons:
        if not isinstance(lesson, dict):
            continue
        lesson_domain_raw = lesson.get("domain", "")
        lesson_domain = (
            lesson_domain_raw.lower()
            if isinstance(lesson_domain_raw, str)
            else ""
        )
        if domain and lesson_domain != domain.lower():
            continue

        title = str(lesson.get("title") or "").lower()
        summary = str(lesson.get("summary") or "").lower()
        tags = (
            " ".join(lesson.get("tags", [])).lower()
            if isinstance(lesson.get("tags"), list)
            else ""
        )
        text = f"{title} {summary} {lesson_domain} {tags}"

        score = 0
        if q in text:
            score += 10
        for w in q_words:
            if w in text:
                score += 2
            if w in title:
                score += 1

        if score > 0:
            scored.append((score, lesson))

    scored.sort(key=lambda x: -x[0])
    return [
        {
            "title": entry.get("title", ""),
            "path": entry.get("url", entry.get("path", "")),
            # The fallback ranks on title/summary/domain/tags, but the compact shape used to omit
            # the summary — so a caller (and the relevance smoke test) saw a hit whose match was
            # invisible. Return it, trimmed to the compact budget, for every fallback result.
            "summary": (entry.get("summary") or "")[:280],
            "score": round(s, 3),
            "domain": entry.get("domain", ""),
            "status": entry.get("status", ""),
        }
        for s, entry in scored[:top]
    ]


def _extract_problem_fix(content: str) -> tuple[str, str]:
    """Extract one-line problem and fix from lesson markdown content."""
    import re

    problem = ""
    fix = ""
    # Look for ## Problem / ## Root Cause / ## Symptom sections
    for section_re in [
        r"##\s*(?:Problem|Root\s*Cause|Symptom)\s*\n(.*?)(?=\n##|\Z)",
    ]:
        m = re.search(section_re, content, re.DOTALL | re.IGNORECASE)
        if m:
            for line in m.group(1).strip().splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    problem = line[:120]
                    break
        if problem:
            break
    # Look for ## Solution / ## Fix / ## Workaround
    for section_re in [
        r"##\s*(?:Solution|Fix|Workaround|Resolution)\s*\n(.*?)(?=\n##|\Z)",
    ]:
        m = re.search(section_re, content, re.DOTALL | re.IGNORECASE)
        if m:
            for line in m.group(1).strip().splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    fix = line[:120]
                    break
        if fix:
            break
    return problem, fix


def _freshness(date_str: str) -> str:
    """Classify lesson freshness from date string."""
    if not date_str:
        return "unknown"
    try:
        dt = datetime.fromisoformat(date_str.replace(" UTC", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        days = (datetime.now(timezone.utc) - dt).days
        if days < 30:
            return "fresh"
        if days < 180:
            return "recent"
        if days < 365:
            return "aging"
        return "stale"
    except (ValueError, TypeError):
        return "unknown"


def _lesson_id(lesson: dict) -> str:
    """Derive a get_lesson-resolvable id for a search result.

    The backends disagree on what they carry: SAG-Lite returns ``path`` but no
    ``id``, the hosted worker returns ``id`` but no ``path``, and BM25 returns
    both. ``misakanet_get_lesson`` accepts either, so prefer an explicit id and
    fall back to the filename stem of the path.
    """
    lesson_id = lesson.get("id") or ""
    if lesson_id:
        return lesson_id
    path = lesson.get("path") or ""
    return Path(path).stem if path else ""


def _compact_result(lesson: dict) -> dict:
    """Build compact result (~80 tokens/lesson)."""
    result = {
        "id": _lesson_id(lesson),
        "title": lesson.get("title", ""),
        "problem": lesson.get("summary", "")[:120],
        "freshness": _freshness(
            lesson.get("updated", lesson.get("created", ""))
        ),
        "evidence_level": lesson.get("evidence_level", ""),
    }
    # `path` and `status` are load-bearing: get_lesson needs one of them to
    # fetch, and `status` is how a caller can tell a draft from a published
    # lesson. Dropping them made the documented search -> read flow impossible
    # against the SAG backend, which has no id of its own.
    if lesson.get("path"):
        result["path"] = lesson["path"]
    if lesson.get("status"):
        result["status"] = lesson["status"]
    return result


def _summary_result(lesson: dict, content: str = "") -> dict:
    """Build summary result (~200 tokens/lesson)."""
    result = _compact_result(lesson)
    if content:
        problem, fix = _extract_problem_fix(content)
        result["problem"] = problem or result.get("problem", "")
        result["fix"] = fix
    result["tags"] = lesson.get("tags", [])
    result["domain"] = lesson.get("domain", "")
    return result


def _apply_detail_level(results: list[dict], detail: str) -> list[dict]:
    """Transform search results to the requested detail level."""
    if detail == "summary":
        return [_summary_result(r) for r in results]
    # compact — keep core fields, trim verbose ones
    compact = []
    for r in results:
        entry = {
            "id": _lesson_id(r),
            "title": r.get("title", ""),
            "problem": r.get("summary", r.get("problem", ""))[:120],
            "freshness": r.get("freshness", ""),
            "evidence_level": r.get("evidence_level", ""),
        }
        # Preserve the fields that keep a result actionable: get_lesson needs
        # `path` (or `id`), and `status` distinguishes a draft from a lesson.
        if r.get("path"):
            entry["path"] = r["path"]
        if r.get("status"):
            entry["status"] = r["status"]
        if "score" in r:  # BM25/SAG rank
            entry["score"] = r["score"]
        compact.append(entry)
    return compact


def _exclude_drafts(results: list[dict]) -> list[dict]:
    """Drop draft lessons from the MCP search surface.

    docs/mcp.md promises "Drafts are excluded to avoid surfacing unverified
    content", and the BM25 engine enforces it (_search_cached filters
    ``is_draft``). The SAG-Lite and fallback backends do not, so without this
    the same query surfaces drafts or not depending on which backend answered.
    """
    return [r for r in results if r.get("status") != "draft"]


def _filter_by_kind(results: list[dict], kind: str) -> list[dict]:
    """Filter search results by kind.

    - lessons: results that are lesson files (have id/title, not pure evidence)
    - evidence: results with evidence_refs, high evidence_level, or verification
    - related: results with tag overlap or cross-references
    """
    if kind == "lessons":
        return [r for r in results if _is_lesson_result(r)]
    if kind == "evidence":
        return [r for r in results if _is_evidence_result(r)]
    if kind == "related":
        return [r for r in results if _is_related_result(r)]
    return results


def _is_lesson_result(r: dict) -> bool:
    """A result is a lesson if it has a title and path (standard lesson file)."""
    return bool(r.get("title") and r.get("path"))


def _is_evidence_result(r: dict) -> bool:
    """A result is evidence if it has evidence_refs, high evidence_level, or verification."""
    if r.get("evidence_refs"):
        return True
    ev = (r.get("evidence_level") or "").lower()
    if ev in ("verified", "confirmed", "high"):
        return True
    # Check for verification section in content
    content = (r.get("content") or r.get("summary") or "").lower()
    if "## verification" in content or "## verify" in content:
        return True
    return False


def _is_related_result(r: dict) -> bool:
    """A result is related if it has tags or cross-references."""
    if r.get("tags"):
        return True
    if r.get("related_lessons"):
        return True
    return False


def _classify_result_kind(r: dict) -> str:
    """Classify a result's kind when kind='all'."""
    if _is_evidence_result(r):
        return "evidence"
    if _is_related_result(r):
        return "related"
    return "lessons"


def _hosted_search_error(exc: BaseException) -> dict:
    return {
        "error": (
            "Local checkout corpus unavailable and hosted endpoint unreachable: "
            f"{exc}"
        ),
        "code": "hosted_endpoint_unavailable",
        "hint": (
            "Clone the repository for offline/local search, check MISAKANET_ENDPOINT, "
            "or set MISAKANET_SERVER_LOCAL_ONLY=1 to see the local-only error"
        ),
        "voice": "failure-warning",
    }


def _remote_search(remote_args: dict) -> dict:
    from misakanet import remote as remote_client

    try:
        payload = remote_client.call(
            "misakanet_search", remote_args, timeout=_config.remote_timeout()
        )
    except remote_client.RemoteError as exc:
        return _hosted_search_error(exc)
    if not isinstance(payload, dict):
        return _hosted_search_error(
            RuntimeError("hosted endpoint returned a non-object payload")
        )
    return payload


def handle_search(args: dict, search_state=None) -> dict:
    """Search MisakaNet lessons."""
    raw_query = args.get("query", "")
    query = raw_query.strip() if isinstance(raw_query, str) else ""
    raw_domain = args.get("domain")
    domain = raw_domain.strip() if isinstance(raw_domain, str) else None
    if not domain:
        domain = None
    top = _normalize_top(args.get("top", DEFAULT_SEARCH_TOP))
    explain = bool(args.get("explain", False))
    detail = args.get("detail", "compact")  # compact | summary | full
    if detail not in ("compact", "summary", "full"):
        detail = "compact"
    explicit_kind = args.get("kind")
    kind = _detect_kind(query, explicit_kind if isinstance(explicit_kind, str) else None)
    include_stale = bool(args.get("include_stale", False))

    # Per-request weight overrides (Issue #1001)
    weights = {}
    for wkey in ("bm25_weight", "metadata_weight", "baseline_weight"):
        val = args.get(wkey)
        if val is not None:
            try:
                parsed = float(val)
            except (ValueError, TypeError, OverflowError):
                continue
            if math.isfinite(parsed):
                weights[wkey] = parsed

    if len(query) > MAX_SEARCH_QUERY_LENGTH:
        return {
            "error": "query is too long",
            "hint": (
                f"Keep the query at or under {MAX_SEARCH_QUERY_LENGTH} characters."
            ),
            "max_length": MAX_SEARCH_QUERY_LENGTH,
            "voice": "failure-warning",
        }

    if not query:
        return {
            "error": "query is required",
            "hint": 'Try: {"query": "python async", "domain": "core"}',
            "examples": [
                '{"query": "machine learning"}',
                '{"query": "REST API", "top": 3}',
                '{"query": "tutorial", "domain": "core"}',
            ],
            "guidance": (
                "Provide a search term (e.g. 'tool call permission denied'). "
                "For broader results, try shorter keywords."
            ),
            "voice": "failure-warning",
        }

    if not _config.local_only() and not _config.has_local_corpus():
        remote_args = {
            "query": query,
            "top": top,
            "detail": detail,
            "kind": kind,
        }
        if domain:
            remote_args["domain"] = domain
        remote_args.update(weights)
        return _remote_search(remote_args)

    if search_state is None:
        search_state = _get_search_state()
    HAS_SAG, SAG_DB, HAS_BM25, sag_search = search_state  # noqa: N806

    source = ""
    results = []

    # Drafts and kind filters are applied below, but the backends apply LIMIT
    # before we can filter. Over-fetch so a draft or wrong-kind hit cannot
    # consume a slot the caller asked for; truncate back to `top` last.
    fetch_n = top * 3

    if HAS_SAG and not explain:
        results = sag_search(SAG_DB, query, domain=domain, top=fetch_n)
        source = "sag-lite"
    elif HAS_BM25:
        from misakanet.search.engine import (
            _load_docs_cached,
            _score_breakdown,
            _search_cached,
        )

        lessons_dir = _config.local_corpus_root(_repo_root()) / "lessons"
        docs = _load_docs_cached(lessons_dir, is_lesson=True)
        # Filter before ranking, as SAG and the fallback do. Filtering the ranked list would
        # make recall depend on the size of `_L1_CACHE`'s cached prefix.
        if domain:
            docs = [d for d in docs if (d.domain or "").lower() == str(domain).lower()]
        scored = _search_cached(query, docs, weights=weights or None, include_stale=include_stale)
        for score, doc in scored[:fetch_n]:
            result = {
                "title": doc.title,
                "path": str(doc.filepath),
                "score": round(score, 3),
                "domain": doc.domain,
                "tags": list(doc.tags),
                "status": doc.status,
            }
            if explain:
                result["score_breakdown"] = _score_breakdown(
                    query, doc, docs=docs
                )
            results.append(result)
        source = "bm25"
    else:
        # Fallback: lightweight keyword search from lessons.json
        results = _fallback_search(query, domain=domain, top=fetch_n)
        if results is None:
            return {
                "error": "Search engine unavailable — index not built",
                "action": (
                    # Two steps, in this order. `build_sag_index.py` reads the *tracked* OKF export
                    # (`data/okf/lessons.jsonl`), and that file has no writer in CI: measured
                    # 2026-09-25 it was last written 2026-07-07 and covered 179 of 458 lessons, so
                    # running only the second command built an index missing 61% of the corpus — and
                    # SAG is preferred over the complete BM25 path, which made recall *worse* than
                    # building nothing. See issue #2185.
                    "Run: python3 scripts/export_okf.py && python3 scripts/build_sag_index.py"
                    " to enable BM25/SAG search (the export refreshes data/okf/lessons.jsonl,"
                    " which build_sag_index.py reads)"
                ),
                "fallback": (
                    "Browse lessons via misaka://lessons/index"
                    " resource instead"
                ),
                "guidance": (
                    "To obtain a token or search lessons, refer to"
                    " docs/integrations/mcp-remote.md."
                ),
                "voice": "failure-warning",
            }
        source = "fallback"

    # ── Draft exclusion (docs/mcp.md search scope) ──
    # Applied before kind/detail transforms so every detail level and every
    # backend honours the same published-only contract. Kind filtering must
    # happen *before* the top slice: filtering after truncation starves recall
    # whenever the first `top` hits belong to another kind (Issue: handler
    # bounds review). The backends were asked for `top * 3`, so truncate last.
    if results:
        results = _exclude_drafts(results)

    # ── Kind filtering (Issue #1441) ──
    if results and kind != "all":
        results = _filter_by_kind(results, kind)

    if results:
        results = results[:top]

    # ── Progressive disclosure: transform by detail level ──

    if results and detail in ("compact", "summary"):
        results = _apply_detail_level(results, detail)

    # ── Gap analysis: log zero-result queries (Issue #1164) ──
    if not results:
        _log_search_gap(query, source)

    # Tag each result with its kind
    for r in results:
        if "kind" not in r:
            r["kind"] = kind if kind != "all" else _classify_result_kind(r)

    voice = "lesson-found" if results else "failure-warning"
    response = {
        "results": results,
        "source": source,
        "detail": detail,
        "kind": kind,
        "voice": voice,
    }
    if not results:
        response.update(_no_match_feedback(query))
    return response
