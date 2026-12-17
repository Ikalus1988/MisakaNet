#!/usr/bin/env python3
"""CLI thin wrapper — core implementation in misakanet/search/engine.py

Search modes:
    python3 search_knowledge.py "pip timeout"            # local repo BM25 (needs clone)
    python3 search_knowledge.py "pip timeout" --remote   # D1 service (PRD ④, no clone)

Ecosystem links:
    from misakanet_core import BM25, tokenize, rrf
"""
import contextlib
import io
import json
import sys
import time
import re
from pathlib import Path
from typing import Optional

# ── 生态核心声明 ──
from misakanet_core import BM25 as _  # noqa: F401  (ecosystem assertion)

try:
    from misakanet.search.engine import *
except ImportError as e:
    if "misakanet_core" in str(e):
        print("Error: 'misakanet-core' is required. Run: pip install misakanet-core", file=sys.stderr)
        sys.exit(1)
    raise
from misakanet.cli.heal import _read_log, heal
from misakanet.tools.lesson_scorer import DEFAULT_TELEMETRY, format_lesson_scores, score_lessons
from misakanet.cli.remote import _load_docs_anywhere, _load_remote_docs
from misakanet.cli.typo import (
    _edit_distance,
    _find_closest_matches,
    _log_zero_result,
    _smart_fallback,
    _suggest_relaxed_query,
    _typo_retry_search,
)


def _json_result(score, doc, query: str = "", verbose: bool = False) -> dict:
    """Convert a ranked document to the stable public JSON schema."""
    from misakanet.search.engine import (
        REPO,
        _classify_confidence,
        _classify_result_type,
        _get_match_reason,
        _get_preview,
        _get_why_matched,
        _highlight_plain,
        _score_breakdown,
    )

    try:
        path = doc.filepath.relative_to(REPO).as_posix()
    except ValueError:
        path = doc.filepath.as_posix()
    preview = _get_preview(doc.content, max_chars=120)
    result = {
        "title": doc.title,
        "domain": doc.domain,
        "tags": list(doc.tags),
        "score": round(float(score), 6),
        "path": path,
        "preview": preview,
    }
    if query:
        from misakanet.search.engine import _get_search_boost, _get_signal_level
        match_reason = _get_match_reason(query, doc, score)
        result["match_reason"] = match_reason
        result["preview_highlighted"] = _highlight_plain(preview, query)
        confidence = _classify_confidence(doc, query, match_reason, score)
        result_type = _classify_result_type(doc, confidence)
        signal_level = _get_signal_level(doc, confidence)
        result["confidence"] = confidence
        result["result_type"] = result_type
        result["signal_level"] = signal_level
        result["search_boost"] = round(_get_search_boost(signal_level, confidence), 2)
        result["why_matched"] = _get_why_matched(match_reason)
    if verbose and query:
        result["score_breakdown"] = _score_breakdown(query, doc)
    # Freshness badge (tier info)
    try:
        from misakanet.freshness import compute_freshness_from_content
        freshness = compute_freshness_from_content(doc.content)
        result["freshness"] = {
            "score": freshness["score"],
            "tier": freshness["tier"]["tier"],
            "badge": freshness["tier"]["badge"],
        }
    except Exception:
        pass  # freshness is non-critical
    return result


def _print_json_error(message: str) -> None:
    """Emit a machine-readable error without contaminating it with CLI prose."""
    print(json.dumps({"error": message}, ensure_ascii=False))


def _hook_result_from_doc(score, doc, query: str, min_level: str, min_rank: int) -> dict:
    from misakanet.evidence import EVIDENCE_LEVELS, describe, normalize_evidence_level
    from misakanet.search.engine import REPO, _get_preview

    level = normalize_evidence_level(getattr(doc, "evidence_level", "") or "E0")
    rank = EVIDENCE_LEVELS.index(level)
    meets = rank >= min_rank
    info = describe(level)
    try:
        rel_path = doc.filepath.relative_to(REPO).as_posix()
    except (ValueError, AttributeError):
        rel_path = doc.filepath.as_posix()
    return {
        "id": Path(rel_path).stem,
        "title": getattr(doc, "title", ""),
        "path": rel_path,
        "domain": getattr(doc, "domain", ""),
        "status": getattr(doc, "status", ""),
        "tags": list(getattr(doc, "tags", []) or []),
        "evidence_level": level,
        "evidence_label": info["label"],
        "evidence_how": info["how_to_achieve"],
        "evidence_weight": info["weight"],
        "min_evidence": min_level,
        "meets_min_evidence": meets,
        "auto_apply": bool(meets and level in ("E2", "E3", "E4")),
        "score": round(float(score), 6),
        "preview": _get_preview(getattr(doc, "content", ""), max_chars=240),
    }


def _run_hook_search(query, scoring_query, *, domain, min_evidence, top_k,
                     status_filter, lang, tags_filter, no_fts, remote):
    from misakanet.evidence import EVIDENCE_LEVELS
    from misakanet.search import engine

    min_level = engine._normalize_min_evidence(min_evidence)
    min_rank = EVIDENCE_LEVELS.index(min_level)
    t0 = time.perf_counter()
    if not remote and engine.local_fts_enabled(no_fts):
        engine.build_local_fts_index()
        results = engine.search_local_fts(
            scoring_query, domain=domain, min_evidence=min_level, top=top_k,
            status=status_filter, language=lang, tags_filter=tags_filter or None,
        )
        payload = engine.build_hook_payload(
            query, results, domain=domain, min_evidence=min_level,
            backend="local-fts5", elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        )
        return payload

    docs = _load_docs_anywhere(remote)
    if domain:
        docs = [d for d in docs if d.domain and d.domain.lower() == domain]
    if lang:
        docs = [d for d in docs if d.language == lang]
    if status_filter:
        docs = [d for d in docs if d.status and d.status.lower() == status_filter]
    if tags_filter:
        docs = [d for d in docs if d.tags and all(t.lower() in [x.lower() for x in d.tags] for t in tags_filter)]
    ranked = _rank_docs(scoring_query, docs, titles_only=False, broad_only=False)
    results = []
    for score, doc in ranked[:max(int(top_k), 0)]:
        if score < 0.1:
            continue
        results.append(_hook_result_from_doc(score, doc, query, min_level, min_rank))
    return engine.build_hook_payload(
        query, results, domain=domain, min_evidence=min_level,
        backend="local-bm25", elapsed_ms=(time.perf_counter() - t0) * 1000.0,
    )


def _scoring_query(query: str) -> str:
    """The string handed to the ranker (#1780).

    Alias expansion is applied at the CLI's query entry so the local path and production
    agree: `_expand_query` is the *shared* implementation (it reads
    data/query-aliases.json — the same file the Worker's `expandQueryAliases` inlines),
    and `MISAKANET_QUERY_ALIASES=0` disables it in both, so "found locally, not found in
    production" cannot come from this layer.

    `_rank_docs` also expands (`engine._expand_query`, the entry point for every other
    caller), so a CLI search reaches the layer twice: the second entry is what picks up a
    translation that landed on a word with its own co-occurrence entry (`超时` → `timeout`
    → `ssl proxy`), the same two-step effect Feature #532's token-keyed map had. Applying
    it twice only ever *adds* terms, and the offline eval measures exactly this string
    (`scripts/eval_query_aliases.py`'s after column is the expanded query going through
    `_rank_docs`), so the local CLI and the eval agree term for term.

    The original `query` stays in the caller for display, highlighting, `match_reason` and
    gap logging: the user asked their question, not our rewrite of it. `--remote` ranks
    locally through the same path.
    """
    expanded = _expand_query(query)
    return expanded or query


_SEARCH_VALUE_FLAGS = {
    "--top", "--lang", "--domain", "--status", "--tags", "--env", "--format",
    "--min-evidence",
}


def _parse_search_args(args):
    """Parse search CLI arguments in one pass without losing flag values.

    The old two-pass parser removed every token equal to the query string from the flag list, so
    `search_knowledge.py fanuc --domain fanuc --format hook` deleted the value of `--domain`; an
    empty or `--`-prefixed query also printed human help instead of a hook JSON error/empty payload.
    """
    parsed = {
        "query": None,
        "json_output": False,
        "mode": "all",
        "titles_only": False,
        "broad_only": False,
        "top_k": 10,
        "use_semantic": False,
        "use_rerank": False,
        "suggest": False,
        "explain": False,
        "verbose": False,
        "agent_mode": False,
        "strict": False,
        "use_feedback": False,
        "remote": False,
        "env_filter": None,
        "lang": None,
        "domain": None,
        "status_filter": None,
        "tags_filter": [],
        "format_mode": None,
        "min_evidence": "E2",
        "no_fts": False,
    }

    def parse_tags(raw):
        return [t.strip().lower() for t in str(raw).split(",") if t.strip()]

    i = 0
    after_terminator = False
    while i < len(args):
        arg = args[i]
        i += 1
        if after_terminator:
            if parsed["query"] is None:
                parsed["query"] = arg
            continue
        if arg == "--":
            after_terminator = True
            continue
        if arg == "--json":
            parsed["json_output"] = True
        elif arg == "--ref":
            parsed["mode"] = "ref"
        elif arg == "--lessons":
            parsed["mode"] = "lessons"
        elif arg == "--titles":
            parsed["titles_only"] = True
        elif arg == "--broad":
            parsed["broad_only"] = True
        elif arg == "--suggest":
            parsed["suggest"] = True
        elif arg == "--semantic":
            parsed["use_semantic"] = True
        elif arg == "--rerank":
            parsed["use_rerank"] = True
        elif arg == "--explain":
            parsed["explain"] = True
        elif arg == "--verbose":
            parsed["verbose"] = True
            parsed["explain"] = True
        elif arg == "--agent":
            parsed["agent_mode"] = True
        elif arg == "--strict":
            parsed["strict"] = True
        elif arg == "--feedback":
            parsed["use_feedback"] = True
        elif arg == "--no-fts":
            parsed["no_fts"] = True
        elif arg == "--remote":
            parsed["remote"] = True
        elif arg.startswith("--top="):
            try:
                parsed["top_k"] = int(arg.split("=", 1)[1])
            except ValueError:
                pass
        elif arg.startswith("--lang="):
            parsed["lang"] = arg.split("=", 1)[1]
        elif arg.startswith("--domain="):
            parsed["domain"] = arg.split("=", 1)[1].lower()
        elif arg.startswith("--status="):
            parsed["status_filter"] = arg.split("=", 1)[1].lower()
        elif arg.startswith("--tags="):
            parsed["tags_filter"] = parse_tags(arg.split("=", 1)[1])
        elif arg.startswith("--env="):
            parsed["env_filter"] = arg.split("=", 1)[1].lower()
        elif arg.startswith("--format="):
            parsed["format_mode"] = arg.split("=", 1)[1].strip().lower()
        elif arg.startswith("--min-evidence="):
            parsed["min_evidence"] = arg.split("=", 1)[1].strip()
        elif arg in _SEARCH_VALUE_FLAGS:
            if i >= len(args) or args[i].startswith("--"):
                # Missing value: leave the next token for its own flag handling instead of
                # swallowing a flag name as the value.
                continue
            value = args[i]
            i += 1
            if arg == "--top":
                try:
                    parsed["top_k"] = int(value)
                except ValueError:
                    pass
            elif arg == "--lang":
                parsed["lang"] = value
            elif arg == "--domain":
                parsed["domain"] = value.lower()
            elif arg == "--status":
                parsed["status_filter"] = value.lower()
            elif arg == "--tags":
                parsed["tags_filter"] = parse_tags(value)
            elif arg == "--env":
                parsed["env_filter"] = value.lower()
            elif arg == "--format":
                parsed["format_mode"] = value.strip().lower()
            elif arg == "--min-evidence":
                parsed["min_evidence"] = value.strip()
        elif arg.startswith("--"):
            # Unknown flags are ignored, matching the previous parser's tolerance.
            continue
        elif parsed["query"] is None:
            parsed["query"] = arg

    if parsed["format_mode"] is None:
        parsed["format_mode"] = "json" if parsed["json_output"] else "text"
    if parsed["format_mode"] == "json":
        parsed["json_output"] = True
    return parsed


def _ensure_utf8_stdout():
    """Write UTF-8 on **both** streams, whatever codec the host console advertises.

    stdout alone is not enough, and that was measured the hard way on 2026-11-30: the stage-upgrade
    notice goes to stderr, so on a cp936 host those bytes were GBK while every caller that read the
    process's output (scripts, tests, the MCP client wrappers) decodes UTF-8 — the notice arrived as
    replacement characters and `tests/test_stdio_stdout_is_only_json.py` failed looking for a word
    that had been mangled on the way out. The two streams are one decision; splitting them leaves a
    stream that still dies (or mangles) on its own output.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _feedback_log_path() -> Path:
    """Path for durable local search feedback (no PII; query + result ids only)."""
    return Path(__file__).resolve().parent / "data" / "search-feedback.jsonl"


def _collect_feedback(query: str, result_ids: list) -> None:
    """Prompt for search usefulness and append one JSONL record.

    Acceptance (issue #604):
    - Prompt: Was this helpful? (y/n/comment)
    - Log to data/search-feedback.jsonl: query, results shown, feedback, timestamp
    - No external dependencies; no PII beyond the free-text comment the user typed
    """
    import datetime

    print()
    try:
        answer = input("  Was this helpful? (y/n/comment): ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return

    if not answer:
        return

    # Normalize short answers; keep free-text comments capped
    if answer.lower() in ("y", "yes"):
        feedback = "helpful"
    elif answer.lower() in ("n", "no"):
        feedback = "not_helpful"
    else:
        feedback = answer[:200]

    # Stable result identifiers only (filenames / lesson ids — not user data)
    clean_ids: list[str] = []
    for rid in result_ids or []:
        s = str(rid).strip()
        if s:
            clean_ids.append(s[:200])

    record = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc)
        .isoformat()
        .replace("+00:00", "Z"),
        "query": (query or "")[:500],
        "results": clean_ids,
        "feedback": feedback,
    }

    try:
        log_path = _feedback_log_path()
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"  ✅ Feedback logged to {log_path.relative_to(Path(__file__).resolve().parent)}. Thank you!")
    except OSError as e:
        print(f"  ⚠️  Could not log feedback: {e}", file=sys.stderr)


def main():
    _ensure_utf8_stdout()
    args = sys.argv[1:]
    # ── Harvest mode: log → lesson draft prototype ──
    if "--harvest" in args or args[:1] == ["harvest"]:
        from misakanet.cli.harvest import run_harvest
        run_harvest(args)
        return
    # ── GraphQL mode: interactive query playground ──
    if "--graphql" in args:
        from misakanet.cli.graphql_repl import run_graphql_repl
        run_graphql_repl(args)
        return
    # ── Heal mode: diagnose error logs ──
    use_heal = "--heal" in args
    heal_source = ""
    for i, arg in enumerate(args):
        if arg == "--heal" and i + 1 < len(args) and not args[i + 1].startswith("--"):
            heal_source = args[i + 1]
        elif arg.startswith("--from-file="):
            heal_source = arg.split("=", 1)[1]
        elif arg == "--from-file" and i + 1 < len(args):
            heal_source = args[i + 1]

    if use_heal:
        write_fixtures = "--write" in args  # audit 2026-09-05 QW5: fixtures opt-in
        log = _read_log(heal_source)
        heal(log, write_fixtures=write_fixtures)
        return

    if "--score" in args:
        top_k = None
        telemetry_path = DEFAULT_TELEMETRY
        for i, arg in enumerate(args):
            if arg.startswith("--top="):
                try:
                    top_k = int(arg.split("=", 1)[1])
                except ValueError:
                    pass
            elif arg == "--top" and i + 1 < len(args):
                try:
                    top_k = int(args[i + 1])
                except ValueError:
                    pass
            elif arg.startswith("--telemetry="):
                telemetry_path = arg.split("=", 1)[1]
        print(format_lesson_scores(score_lessons(telemetry_path), limit=top_k))
        return

    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    parsed = _parse_search_args(args)
    query = parsed["query"]
    json_output = parsed["json_output"]
    mode = parsed["mode"]
    titles_only = parsed["titles_only"]
    broad_only = parsed["broad_only"]
    top_k = parsed["top_k"]
    use_semantic = parsed["use_semantic"]
    use_rerank = parsed["use_rerank"]
    suggest = parsed["suggest"]
    explain = parsed["explain"]
    verbose = parsed["verbose"]
    agent_mode = parsed["agent_mode"]
    strict = parsed["strict"]
    use_feedback = parsed["use_feedback"]
    remote = parsed["remote"]
    env_filter = parsed["env_filter"]
    lang = parsed["lang"]
    domain = parsed["domain"]
    status_filter = parsed["status_filter"]
    tags_filter = parsed["tags_filter"]
    format_mode = parsed["format_mode"]
    min_evidence = parsed["min_evidence"]
    no_fts = parsed["no_fts"]
    if not query:
        if format_mode == "hook":
            # Keep the hook JSON contract even when the hook had no error text: a complete empty
            # payload is readable; printing the human docstring broke every JSON consumer.
            from misakanet.search import engine
            backend = ("local-fts5"
                       if not remote and engine.local_fts_enabled(no_fts)
                       else "local-bm25")
            payload = engine.build_hook_payload(
                "", [], domain=domain, min_evidence=min_evidence,
                backend=backend, elapsed_ms=0.0,
            )
            print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
            return
        if json_output:
            _print_json_error("a search query is required")
        else:
            print(__doc__)
        sys.exit(1)
    # #1780: what the ranker scores (alias-expanded, switchable) vs what the user asked
    # (`query`, kept for display/highlighting/gap logs). See `_scoring_query`.
    scoring_query = _scoring_query(query)
    if format_mode == "hook":
        payload = _run_hook_search(
            query, scoring_query, domain=domain, min_evidence=min_evidence, top_k=top_k,
            status_filter=status_filter, lang=lang, tags_filter=tags_filter,
            no_fts=no_fts, remote=remote,
        )
        print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        return
    t0 = time.time()
    found_any = False
    # Result ids shown this run (for --feedback jsonl). Filenames only, no PII.
    shown_result_ids: list[str] = []

    # --suggest mode: list matching titles when query >= 2 chars
    if suggest and len(query) >= 2 and not json_output:
        q = query.lower()
        lessons_docs = _load_docs_anywhere(remote) if mode in ("all", "lessons") else []
        ref_docs = _load_docs(REFERENCES, is_lesson=False) if mode in ("all", "ref") else []
        all_docs = lessons_docs + ref_docs
        matches = []
        for d in all_docs:
            if q in d.title.lower() or q in d.domain.lower():
                matches.append(d)
        if matches:
            print("  Suggestions:")
            for d in matches[:top_k]:
                tag = f"[{d.domain}]" if d.domain else ""
                print(f"    {tag:<18} {d.title}")
        else:
            print(f"  (No matches)")
        _show_timing(time.time() - t0, len(all_docs))
        return

    # Cache migrations can report status to stdout. Capture those messages in
    # JSON mode so stdout remains directly pipeable to jq.
    output_context = contextlib.redirect_stdout(io.StringIO()) if json_output else contextlib.nullcontext()
    with output_context:
        lessons_docs = _load_docs_anywhere(remote) if mode in ("all", "lessons") else []
        ref_docs = _load_docs(REFERENCES, is_lesson=False) if mode in ("all", "ref") else []

    # Language filter
    if lang:
        lessons_docs = [d for d in lessons_docs if d.language == lang]
        ref_docs = [d for d in ref_docs if d.language == lang]
        if not json_output:
            print(f"  🌐 Filtering by language: {lang}")

    # Domain filter (fix #229)
    if domain:
        lessons_docs = [d for d in lessons_docs if d.domain and d.domain.lower() == domain]
        ref_docs = [d for d in ref_docs if d.domain and d.domain.lower() == domain]
        if not json_output:
            print(f"  🏷️  Filtering by domain: {domain}")

    # Environment filter (--env)
    if env_filter:
        lessons_docs = [d for d in lessons_docs if any(env_filter in t.lower() for t in d.tags)]
        ref_docs = [d for d in ref_docs if any(env_filter in t.lower() for t in d.tags)]
        if not json_output:
            print(f"  💻 Filtering by environment: {env_filter}")

    # Status filter (fix #308)
    if status_filter:
        lessons_docs = [d for d in lessons_docs if d.status and d.status.lower() == status_filter]
        ref_docs = [d for d in ref_docs if d.status and d.status.lower() == status_filter]
        if not json_output:
            print(f"  📋 Filtering by status: {status_filter}")

    # Tags filter (fix #308) - AND logic
    if tags_filter:
        lessons_docs = [d for d in lessons_docs if d.tags and all(t.lower() in [tag.lower() for tag in d.tags] for t in tags_filter)]
        ref_docs = [d for d in ref_docs if d.tags and all(t.lower() in [tag.lower() for tag in d.tags] for t in tags_filter)]
        if not json_output:
            print(f"  🏷️  Filtering by tags (AND): {', '.join(tags_filter)}")

    if json_output:
        all_docs = lessons_docs + ref_docs
        with contextlib.redirect_stdout(io.StringIO()):
            ranked = _rank_docs(scoring_query, all_docs, titles_only, broad_only)
        results = [
            _json_result(score, doc, query=query, verbose=verbose)
            for score, doc in ranked
            if score >= 0.1
        ]
        # Feature #314: Typo tolerance for JSON mode
        if not results and not strict:
            typo_results, corrected = _typo_retry_search(
                scoring_query, all_docs, titles_only, broad_only, top_k
            )
            if typo_results:
                results = [
                    _json_result(score, doc, query=corrected, verbose=verbose)
                    for score, doc in typo_results
                ]
                for r in results:
                    r["typo_corrected"] = True
                    r["original_query"] = query
                    r["corrected_query"] = corrected
        # Agent mode: only return actionable/high-confidence results
        if agent_mode:
            results = [r for r in results if r.get("result_type") == "actionable" and r.get("confidence") != "low"]
        results = results[:top_k]
        if results and not remote:
            from misakanet.profile import increment_search
            increment_search()
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    if use_semantic:
        try:
            from misakanet.search.embeddings import generate_embedding
            from misakanet.search.embeddings import embedding_service_health
            health = embedding_service_health()
            if health.get("status") == "ok":
                print("  🔬 Semantic search enabled")
            else:
                print(f"  ⚠️ --semantic degraded: {health.get('message', 'backend unavailable')}")
                print("  ⚠️ Falling back to BM25 — semantic search is not available")
                use_semantic = False
        except ImportError:
            print("  ⚠️ --semantic requires sentence-transformers and misakanet.search.embeddings")
            print("  ⚠️ Falling back to BM25")
            use_semantic = False
    MIN_SCORE_THRESHOLD = 0.1  # Minimum score to consider as "found"
    
    all_docs = lessons_docs + ref_docs
    if lessons_docs:
        ranked = _rank_docs(scoring_query, lessons_docs, titles_only, broad_only, rerank=use_rerank)
        # Only show results above threshold
        filtered = [(s, d) for s, d in ranked if s >= MIN_SCORE_THRESHOLD]
        for _score, doc in filtered[:top_k]:
            rid = getattr(doc, "filename", None) or getattr(doc, "title", None) or ""
            if rid:
                shown_result_ids.append(str(rid))
        found = _format_output(filtered, titles_only, top_k,
                               mode_label=f"lessons/  (All {len(lessons_docs)} items)",
                               query=query, explain=explain,
                               all_docs=all_docs)
        found_any = found_any or found
    if ref_docs:
        ranked = _rank_docs(scoring_query, ref_docs, titles_only, broad_only=False, rerank=use_rerank)
        # Only show results above threshold
        filtered = [(s, d) for s, d in ranked if s >= MIN_SCORE_THRESHOLD]
        for _score, doc in filtered[:top_k]:
            rid = getattr(doc, "filename", None) or getattr(doc, "title", None) or ""
            if rid:
                shown_result_ids.append(str(rid))
        found = _format_output(filtered, titles_only, top_k,
                               mode_label=f"reference/  (All {len(ref_docs)} items)",
                               query=query, explain=explain,
                               all_docs=all_docs)
        found_any = found_any or found
    total_docs = len(lessons_docs) + len(ref_docs)
    if not found_any and not strict:
        # Feature #314: Typo tolerance — retry with edit distance ≤2
        all_docs_for_typo = lessons_docs + ref_docs
        typo_results, corrected = _typo_retry_search(
            scoring_query, all_docs_for_typo, titles_only, broad_only, top_k
        )
        if typo_results:
            print(f"\n  🔍 Showing results for '{corrected}' (searched: '{query}')\n")
            for score, doc in typo_results:
                tag = f"[{doc.domain}]" if doc.domain else ""
                title = doc.title[:60] or doc.filename
                print(f"  {score:.3f}  {tag:<18} {title}")
                rid = getattr(doc, "filename", None) or title
                if rid:
                    shown_result_ids.append(str(rid))
            found_any = True
    if not found_any:
        # Feature #301: Smart fallback with closest matches
        _smart_fallback(query, lessons_docs + ref_docs)

        # Log zero-result query for gap analysis
        _log_zero_result(query)
    _show_timing(time.time() - t0, total_docs)
    if found_any and not suggest and not remote:
        from misakanet.profile import increment_search
        increment_search()
    if found_any:
        if remote:
            print(f"  💡 Full content: https://misakanet.org/lessons/<slug>/  (or MCP misakanet_get_lesson)")
        else:
            print(f"  💡 View full content: cat lessons/<filename>.md")
        print(f"  💡 Contribute new knowledge: python3 scripts/queue_lesson.py -t 'title' -d domain 'content...'")
        if use_feedback and not json_output:
            _collect_feedback(query, shown_result_ids)
        print()


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        if "--json" in sys.argv:
            _print_json_error(str(exc))
            raise SystemExit(1)
        raise

