"""Local incremental SQLite FTS5 search + hook entry point (#6767 follow-up).

Pins the storage shape, incremental build behaviour, CJK bigram column, recall parity
against the old pure-Python BM25 path, the low-evidence guardrail, and the rollback
switch (--no-fts / MISAKANET_NO_FTS).
"""
from __future__ import annotations

import json
import os
import sqlite3
import statistics
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from misakanet.search import engine  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_fts_cache(tmp_path, monkeypatch):
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setattr(engine, "_CACHE_DIR", cache_dir)
    monkeypatch.setattr(engine, "_CACHE_DB", cache_dir / "search_cache.db")
    monkeypatch.setattr(engine, "_L2_CONN", None)
    monkeypatch.setattr(engine, "_L2_CONN_PATH", None)
    monkeypatch.setattr(engine, "_LOCAL_FTS_READY_PATHS", set())
    monkeypatch.setattr(engine, "_LOCAL_FTS_RESULT_CACHE", {})
    monkeypatch.setattr(engine, "_LOCAL_FTS_EXPAND_CACHE", {})
    monkeypatch.setattr(engine, "_LOCAL_FTS_FILELIST_CACHE", {})
    monkeypatch.setattr(engine, "_LOCAL_FTS_GENERATION", 0)
    monkeypatch.delenv("MISAKANET_NO_FTS", raising=False)
    monkeypatch.delenv("MISAKANET_FTS", raising=False)
    monkeypatch.delenv("MISAKANET_FTS_DISABLE", raising=False)
    yield cache_dir
    try:
        if engine._L2_CONN is not None:
            engine._L2_CONN.close()
    except Exception:
        pass
    monkeypatch.setattr(engine, "_L2_CONN", None)
    monkeypatch.setattr(engine, "_L2_CONN_PATH", None)


def _write_lesson(path: Path, title: str, domain: str, body: str,
                  evidence_level: str = "E2", tags=None, tags_style: str = "inline",
                  status: str = "published") -> None:
    tags_line = ""
    if tags:
        if tags_style == "multiline":
            tags_line = "tags:\n" + "".join(f"  - {json.dumps(t)}\n" for t in tags)
        elif tags_style == "multiline_zero_indent":
            tags_line = "tags:\n" + "".join(f"- {t}\n" for t in tags)
        else:
            tags_line = f"tags: {json.dumps(tags)}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"domain: {domain}\n"
        f"status: {status}\n"
        f"evidence_level: {evidence_level}\n"
        f"{tags_line}"
        "---\n\n"
        f"{body}\n",
        encoding="utf-8",
    )


def _reset_local_fts_state_for_fresh_build(cache_dir: Path) -> None:
    """Point the module at an empty cache dir and drop every process-local connection/cache."""
    if engine._L2_CONN is not None:
        try:
            engine._L2_CONN.close()
        except Exception:
            pass
    engine._CACHE_DIR = cache_dir
    engine._CACHE_DB = cache_dir / "search_cache.db"
    engine._L2_CONN = None
    engine._L2_CONN_PATH = None
    engine._LOCAL_FTS_READY_PATHS = set()
    engine._LOCAL_FTS_RESULT_CACHE = {}
    engine._LOCAL_FTS_EXPAND_CACHE = {}
    engine._LOCAL_FTS_FILELIST_CACHE = {}
    engine._LOCAL_FTS_GENERATION = 0


@pytest.mark.live_corpus
def test_first_build_and_incremental_second_load_on_canonical_corpus(tmp_path):
    """Build timing is judged by medians over independent cold builds, not one noisy sample.

    CI's ubuntu-latest 3.11 leg measured a single first build at 1008.6 ms against a 1000 ms
    assertion, while Windows cold-disk runs showed ~1300-1700 ms in the engine phase itself.
    Those are single-sample scheduling/filesystem stalls, not engine regressions. Three fresh
    builds per run (each with its own empty cache dir) make a single stall harmless; the warm
    incremental reload is timed three times and must stay dramatically cheaper than the first
    build, so a real regression in either direction still fails.

    Thresholds are documented rather than guessed: the engine budget is 1.5 s on POSIX / 2.5 s
    on Windows (a ~4-7x margin over the ~0.34 s warm engine phase measured locally, still far
    below a full rebuild regression), non-Windows first-build wall time is 2 s, Windows
    filesystem I/O (cold-cache) is 20 s, and the incremental engine phase must be under 500 ms
    AND under 25% of the first build's engine phase (floor 50 ms for timer noise).
    """
    from misakanet.lesson_index import canonical_lessons

    expected_docs = len(canonical_lessons(engine.LESSONS))
    assert expected_docs > 0, "canonical corpus resolved to zero lessons"

    first_runs = []
    for sample in range(3):
        cache_dir = tmp_path / f"sample-{sample}"
        cache_dir.mkdir()
        _reset_local_fts_state_for_fresh_build(cache_dir)

        t0 = time.perf_counter()
        first = engine.build_local_fts_index()
        elapsed_first_ms = (time.perf_counter() - t0) * 1000.0
        assert first["docs"] == expected_docs, (first, expected_docs)
        assert first["added"] == expected_docs, (first, expected_docs)
        assert first["changed"] == expected_docs, (first, expected_docs)
        phases = first["phase_ms"]
        engine_first_ms = phases["parse_ms"] + phases["sqlite_ms"]
        filesystem_first_ms = phases["list_ms"] + phases["stat_ms"] + phases["read_ms"]
        first_runs.append({
            "elapsed_ms": elapsed_first_ms,
            "engine_ms": engine_first_ms,
            "filesystem_ms": filesystem_first_ms,
            "phases": phases,
        })

    first_elapsed_ms = statistics.median(run["elapsed_ms"] for run in first_runs)
    first_engine_ms = statistics.median(run["engine_ms"] for run in first_runs)
    first_filesystem_ms = statistics.median(run["filesystem_ms"] for run in first_runs)
    first_engine_budget_ms = 2500.0 if sys.platform == "win32" else 1500.0
    assert first_engine_ms < first_engine_budget_ms, (
        f"first build engine phase median took {first_engine_ms:.0f} ms "
        f"(budget {first_engine_budget_ms:.0f} ms); runs={[round(r['engine_ms'], 1) for r in first_runs]}"
    )
    if sys.platform == "win32":
        assert first_filesystem_ms < 20000, (
            f"first build Windows filesystem I/O median took {first_filesystem_ms:.0f} ms "
            f"(budget 20000 ms); runs={[round(r['filesystem_ms'], 1) for r in first_runs]}"
        )
    else:
        assert first_elapsed_ms < 2000, (
            f"first build median took {first_elapsed_ms:.0f} ms (budget 2000 ms); "
            f"runs={[round(r['elapsed_ms'], 1) for r in first_runs]}"
        )

    # The final sample's cache is now warm: time the incremental no-op load three times.
    second_runs = []
    for _ in range(3):
        t1 = time.perf_counter()
        second = engine.build_local_fts_index()
        elapsed_second_ms = (time.perf_counter() - t1) * 1000.0
        assert second["docs"] == expected_docs, (second, expected_docs)
        assert second["changed"] == 0, second
        second_phases = second["phase_ms"]
        second_engine_ms = second_phases["parse_ms"] + second_phases["sqlite_ms"]
        second_runs.append({
            "elapsed_ms": elapsed_second_ms,
            "engine_ms": second_engine_ms,
            "phases": second_phases,
        })

    second_elapsed_ms = statistics.median(run["elapsed_ms"] for run in second_runs)
    second_engine_ms = statistics.median(run["engine_ms"] for run in second_runs)
    assert second_engine_ms < 500, (
        f"incremental second load engine phase median took {second_engine_ms:.0f} ms "
        f"(budget 500 ms); runs={[round(r['engine_ms'], 1) for r in second_runs]}"
    )
    if sys.platform == "win32":
        assert second_elapsed_ms < 2000, (
            f"incremental second load on Windows median took {second_elapsed_ms:.0f} ms "
            f"(budget 2000 ms); runs={[round(r['elapsed_ms'], 1) for r in second_runs]}"
        )
    else:
        assert second_elapsed_ms < 500, (
            f"incremental second load median took {second_elapsed_ms:.0f} ms "
            f"(budget 500 ms); runs={[round(r['elapsed_ms'], 1) for r in second_runs]}"
        )
    assert second_elapsed_ms <= max(100.0, first_elapsed_ms * 0.5), (
        f"incremental second load ({second_elapsed_ms:.0f} ms) is not substantially faster than "
        f"the first build ({first_elapsed_ms:.0f} ms)"
    )
    assert second_engine_ms <= max(50.0, first_engine_ms * 0.25), (
        f"incremental second load engine phase ({second_engine_ms:.0f} ms) is not substantially "
        f"faster than the first build engine phase ({first_engine_ms:.0f} ms)"
    )

    conn = engine._l2()
    assert str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 5000
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'local_fts_fts'"
    ).fetchone()[0]
    assert "fts5" in ddl.lower() and "cjk" in ddl.lower() and "unicode61" in ddl.lower(), ddl


def test_local_fts_meta_parses_multiline_yaml_tags_shapes():
    content = (
        "---\n"
        'title: "Quoted title"\n'
        "domain: ops\n"
        "tags:   # REQUIRED comment after the key\n"
        '  - "alpha"\n'
        "  - 'beta'   # trailing comment\n"
        "  - project:hermes-agent\n"
        '  - "a # b"\n'
        "  - plain value # note\n"
        "status: published\n"
        "---\n\nbody\n"
    )
    meta = engine._local_fts_meta_from_content(content)
    assert meta["title"] == "Quoted title"
    assert meta["status"] == "published"
    assert meta["tags"] == [
        "alpha", "beta", "project:hermes-agent", "a # b", "plain value"
    ], meta

    # Column-0 dash lists used by older lessons, and a following top-level key must stop the list.
    zero_indent = (
        "---\n"
        "title: Zero indent\n"
        "domain: agent-network\n"
        "tags:\n"
        "- node:zka\n"
        "- project:hermes-agent\n"
        "- severity:critical\n"
        "status: published\n"
        "---\n"
    )
    assert engine._local_fts_meta_from_content(zero_indent)["tags"] == [
        "node:zka", "project:hermes-agent", "severity:critical"
    ]

    # Inline flow array (single quotes must not be turned into double quotes) still works.
    inline = (
        "---\n"
        "title: Inline\n"
        "tags: [quality, 'lesson-lifecycle', \"ci\"]\n"
        "---\n"
    )
    assert engine._local_fts_meta_from_content(inline)["tags"] == [
        "quality", "lesson-lifecycle", "ci"
    ]

    # Pretty-printed JSON frontmatter followed by extra YAML lines (real lessons have this).
    pretty_json = (
        "---\n"
        "{\n"
        '  "title": "JSON title",\n'
        '  "domain": "devops",\n'
        '  "tags": ["lock", "pid", "cron"],\n'
        '  "status": "published"\n'
        "}\n"
        "provenance:\n"
        '  source: "external"\n'
        "---\n"
    )
    meta_json = engine._local_fts_meta_from_content(pretty_json)
    assert meta_json["title"] == "JSON title"
    assert meta_json["tags"] == ["lock", "pid", "cron"]



def test_multiline_tags_are_stored_filterable_and_sorted(tmp_path):
    lessons_dir = tmp_path / "lessons"
    _write_lesson(
        lessons_dir / "contrib" / "alpha.md", "Zebratag root cause", "ops",
        "zebratag timeout fix alpha", evidence_level="E2",
        tags=["alpha", "beta"], tags_style="multiline",
    )
    _write_lesson(
        lessons_dir / "contrib" / "gamma.md", "Zebratag deeper", "ops",
        "zebratag zebratag zebratag timeout gamma", evidence_level="E2",
        tags=["beta", "gamma"], tags_style="multiline_zero_indent",
    )
    _write_lesson(
        lessons_dir / "contrib" / "upper.md", "Zebratag upper tags", "ops",
        "zebratag timeout upper", evidence_level="E2",
        tags=["ALPHA", "Beta"], tags_style="inline",
    )
    engine.build_local_fts_index(lessons_dir)

    conn = engine._l2()
    stored = {
        row[0].replace("\\", "/").rsplit("/", 1)[-1]: json.loads(row[1] or "[]")
        for row in conn.execute("SELECT path, tags FROM local_fts_docs").fetchall()
    }
    assert stored["alpha.md"] == ["alpha", "beta"], stored
    assert stored["gamma.md"] == ["beta", "gamma"], stored
    assert stored["upper.md"] == ["ALPHA", "Beta"], stored

    # Case-insensitive tag filter, AND semantics across multiple tags.
    alphabeta = engine.search_local_fts(
        "zebratag", min_evidence="E2", top=10, tags_filter=["alpha", "beta"]
    )
    assert {r["path"].rsplit("/", 1)[-1] for r in alphabeta} == {"alpha.md", "upper.md"}, alphabeta
    assert all("alpha" in [t.lower() for t in r["tags"]] for r in alphabeta)
    assert all("beta" in [t.lower() for t in r["tags"]] for r in alphabeta)

    # Filtering happens before top truncation: the only gamma-tagged doc returns even with top=1.
    gamma = engine.search_local_fts(
        "zebratag", min_evidence="E2", top=1, tags_filter=["gamma"]
    )
    assert len(gamma) == 1 and gamma[0]["path"].endswith("gamma.md"), gamma
    assert gamma[0]["tags"] == ["beta", "gamma"], gamma

    # Ordering contract after filtering: composite score descends.
    all_hits = engine.search_local_fts("zebratag", min_evidence="E2", top=10)
    scores = [r["score"] for r in all_hits]
    assert scores == sorted(scores, reverse=True), all_hits
    filtered_scores = [r["score"] for r in alphabeta]
    assert filtered_scores == sorted(filtered_scores, reverse=True), alphabeta


@pytest.mark.live_corpus
def test_canonical_corpus_tags_are_populated_not_dropped():
    engine.build_local_fts_index()
    rows = engine._l2().execute("SELECT tags FROM local_fts_docs").fetchall()
    assert rows
    parsed = [json.loads(row[0] or "[]") for row in rows]
    tagged = sum(1 for tags in parsed if tags)
    # Regression guard for the multiline-YAML drop: only a tiny fraction of canonical lessons
    # have no tags; before the fix ~96% of rows came back with [] (1,284/1,335).
    assert tagged >= int(len(rows) * 0.9), (
        f"only {tagged}/{len(rows)} local_fts_docs carry parsed tags — multiline YAML tags dropped"
    )
    assert any("project:hermes-agent" in tags for tags in parsed), (
        "a known multiline tag (project:hermes-agent) is missing from local_fts_docs"
    )


@pytest.mark.live_corpus
def test_cli_format_hook_tags_filter_uses_multiline_tags(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **{
        k: v for k, v in __import__("os").environ.items()
    }}
    cli = REPO / "search_knowledge.py"
    cmd = [sys.executable, str(cli), "cronjob duplicate execution",
           "--tags", "project:hermes-agent", "--min-evidence", "E2",
           "--format", "hook", "--top", "5"]
    proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["backend"] == "local-fts5", payload
    assert payload["results"], payload
    assert all(
        "project:hermes-agent" in [str(t).lower() for t in row["tags"]]
        for row in payload["results"]
    ), payload["results"]
    assert any(
        row["path"] == "lessons/core/cronjob-one-shot-race-condition-duplicate-execution.md"
        for row in payload["results"]
    ), payload["results"]
    scores = [row["score"] for row in payload["results"]]
    assert scores == sorted(scores, reverse=True), payload["results"]


def test_incremental_update_add_and_keep_cjk_bigram_column(tmp_path):
    lessons_dir = tmp_path / "lessons"
    _write_lesson(lessons_dir / "contrib" / "one.md", "One timeout lesson", "ops",
                  "pip timeout behind a corporate proxy", evidence_level="E3")
    _write_lesson(lessons_dir / "contrib" / "two.md", "Two disk lesson", "ops",
                  "disk space cleanup old text")
    built = engine.build_local_fts_index(lessons_dir)
    assert built["docs"] == 2, built
    assert built["added"] == 2, built

    _write_lesson(lessons_dir / "contrib" / "one.md", "One timeout lesson", "ops",
                  "freshly updated token zebracorn", evidence_level="E3")
    _write_lesson(lessons_dir / "contrib" / "three.md", "Three new lesson", "ops",
                  "brand new quokkatoken body", evidence_level="E2")
    (lessons_dir / "contrib" / "two.md").unlink()

    changed = engine.build_local_fts_index(lessons_dir)
    assert changed["updated"] == 1, changed
    assert changed["added"] == 1, changed
    assert changed["removed"] == 1, changed
    assert changed["changed"] == 3, changed

    result = engine.search_local_fts("zebracorn", top=5)
    assert result and result[0]["path"].endswith("contrib/one.md"), result
    result2 = engine.search_local_fts("quokkatoken", top=5)
    assert result2 and result2[0]["path"].endswith("contrib/three.md"), result2
    gone = engine.search_local_fts("old text disk cleanup", top=5)
    assert all(not r["path"].endswith("two.md") for r in gone), gone


@pytest.mark.live_corpus
def test_chinese_query_uses_cjk_bigram_column_and_finds_lesson():
    engine.build_local_fts_index()
    results = engine.search_local_fts("中文乱码怎么解决", top=5)
    assert results, "Chinese query returned nothing"
    assert any(r["path"].endswith("python-gbk-encoding-error.md") for r in results), results
    # Audit P0 regressions: CJK floor must not count single chars (cjk column is bigrams) as
    # max-IDF unknowns; these production-shaped Chinese queries must keep hits.
    for query in ("公司代理导致 SSL 证书校验失败", "git 推送被拒", "wsl2 无法连接网络"):
        hits = engine.search_local_fts(query, min_evidence="E2", top=5)
        assert hits, f"CJK query zeroed by relevance floor: {query!r}"
    # ... while a common word + unknown term still fails the floor.
    assert engine.search_local_fts("timeout zzznonsenseword", min_evidence="E2", top=5) == []
    # The CJK column is fed to unicode61 with spaced bigrams.
    assert engine._cjk_bigram_column("中文乱码") == "中文 文乱 乱码"


def test_hook_payload_evidence_labels_and_low_evidence_guardrail(tmp_path):
    lessons_dir = tmp_path / "fixture_lessons"
    for level in ("E0", "E1", "E2", "E3", "E4"):
        _write_lesson(
            lessons_dir / "contrib" / f"fanuc-{level}.md",
            f"Fanuc error code ASBN-082 {level}",
            "fanuc",
            f"ASBN-082 robot alarm SRVO fix evidence {level}",
            evidence_level=level,
        )
    engine.build_local_fts_index(lessons_dir)
    payload = engine.local_fts_hook_search(
        "ASBN-082 SRVO fanuc alarm", domain="fanuc", min_evidence="E2", top=10, sync=False,
    )
    assert payload["backend"] == "local-fts5", payload
    assert payload["min_evidence"] == "E2", payload
    assert set(payload["evidence_levels"]) == {"E0", "E1", "E2", "E3", "E4"}
    by_level = {r["evidence_level"]: r for r in payload["results"]}
    assert set(by_level) == {"E0", "E1", "E2", "E3", "E4"}, payload["results"]
    for level in ("E0", "E1"):
        assert by_level[level]["auto_apply"] is False, by_level[level]
        assert by_level[level]["meets_min_evidence"] is False, by_level[level]
        assert by_level[level]["evidence_label"], by_level[level]
    for level in ("E2", "E3", "E4"):
        assert by_level[level]["auto_apply"] is True, by_level[level]
        assert by_level[level]["meets_min_evidence"] is True, by_level[level]
    assert payload["guardrail"]["low_evidence_auto_apply"] is False


def test_fanuc_hook_queries_are_fast_and_mark_e0_e1_non_auto_apply():
    engine.build_local_fts_index()
    queries = ["ASBN-082", "SRVO", "RMIT-036", "gbk", "FANUC IO marker M instruction",
               "robot alarm", "MOTN", "INTP-316", "PROG", "SYST"]

    def _run(query: str) -> float:
        # Uncached query path: the hook/search CLI starts with an empty result cache.
        engine._LOCAL_FTS_RESULT_CACHE.clear()
        t0 = time.perf_counter()
        results = engine.search_local_fts(query, domain="fanuc", min_evidence="E2", top=5)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        for row in results:
            if row["evidence_level"] in ("E0", "E1"):
                assert row["auto_apply"] is False, row
        return elapsed_ms

    # Warm the SQLite connection and page cache before timing; still verify the
    # E0/E1 non-auto-apply marking on every path.
    for query in queries:
        _run(query)

    # Take several samples per query and judge each query by its median: Windows CI
    # runners occasionally stall a single sample for tens of ms, which is scheduler
    # noise rather than an engine regression.
    samples_per_query = 5
    per_query_medians = {}
    all_timings = []
    for query in queries:
        samples = [_run(query) for _ in range(samples_per_query)]
        per_query_medians[query] = statistics.median(samples)
        all_timings.extend(samples)

    # Warm/hook path: median well under the 5 ms acceptance budget.
    median_ms = statistics.median(all_timings)
    assert median_ms < 5.0, (
        f"median {median_ms:.3f} ms (budget 5 ms); medians={per_query_medians}"
    )
    # Robust slow-query cap: every query's own median must stay bounded, so a
    # single slow sample cannot fail the gate but a real regression still does.
    slowest_query = max(per_query_medians, key=per_query_medians.get)
    slowest_query_median = per_query_medians[slowest_query]
    assert slowest_query_median < 15.0, (
        f"slowest query {slowest_query!r} median {slowest_query_median:.3f} ms "
        f"(budget 15 ms); medians={per_query_medians}"
    )


def test_hot_query_median_under_two_ms():
    engine.build_local_fts_index()
    queries = ["ASBN-082", "SRVO", "RMIT-036", "gbk", "DCO signoff",
               "pip install timeout SSL error", "database is locked SQLite"]
    for q in queries:
        engine.search_local_fts(q, min_evidence="E2", top=5)
    timings = []
    for _ in range(10):
        for q in queries:
            t0 = time.perf_counter()
            engine.search_local_fts(q, min_evidence="E2", top=5)
            timings.append((time.perf_counter() - t0) * 1000.0)
    median_ms = statistics.median(timings)
    assert median_ms < 2.0, f"hot query p50={median_ms:.3f} ms"
    assert median_ms < 0.5, f"hot query cache p50 target missed: {median_ms:.3f} ms"


@pytest.mark.live_corpus
def test_top5_recall_does_not_regress_against_old_local_bm25():
    engine.build_local_fts_index()
    docs = engine._load_docs(engine.LESSONS, is_lesson=True)
    regression = json.loads((REPO / "data" / "regression_queries.json").read_text(encoding="utf-8"))
    old_hits = new_hits = 0
    for entry in regression["queries"]:
        query = entry["query"]
        expected = entry["expected_lessons"]
        old_ranked = engine._rank_docs(query, docs, titles_only=False, broad_only=False)
        old_top = [d.filepath.relative_to(engine.REPO).as_posix()
                   for s, d in old_ranked if s >= 0.1][:5]
        new_top = [r["path"] for r in engine.search_local_fts(query, min_evidence="E2", top=5)]
        old_score = sum(1 for path in expected if path in old_top)
        new_score = sum(1 for path in expected if path in new_top)
        old_hits += old_score
        new_hits += new_score
        assert new_score >= old_score, (
            f"recall regressed for {query!r}: old={old_top}, new={new_top}, expected={expected}"
        )
    assert new_hits == old_hits and new_hits > 0, (old_hits, new_hits)


def test_search_local_fts_excludes_inactive_statuses_and_never_auto_applies(tmp_path):
    lessons_dir = tmp_path / "lessons"
    marker = "zebrastatus"
    _write_lesson(lessons_dir / "contrib" / "published.md", "Status published", "ops",
                  f"{marker} fix published", evidence_level="E3", status="published")
    _write_lesson(lessons_dir / "contrib" / "draft.md", "Status draft", "ops",
                  f"{marker} fix draft", evidence_level="E3", status="draft")
    _write_lesson(lessons_dir / "contrib" / "stale.md", "Status stale", "ops",
                  f"{marker} fix stale", evidence_level="E3", status="stale")
    _write_lesson(lessons_dir / "contrib" / "superseded.md", "Status superseded", "ops",
                  f"{marker} fix superseded", evidence_level="E3", status="superseded")
    engine.build_local_fts_index(lessons_dir)

    visible = engine.search_local_fts(marker, min_evidence="E2", top=10)
    assert [r["path"].rsplit("/", 1)[-1] for r in visible] == ["published.md"], visible
    assert visible[0]["auto_apply"] is True, visible[0]

    # An explicit --status can still inspect an inactive lesson, but never auto-applies it.
    for status in ("draft", "stale", "superseded"):
        rows = engine.search_local_fts(marker, min_evidence="E2", top=10, status=status)
        assert len(rows) == 1, (status, rows)
        assert rows[0]["path"].endswith(f"/{status}.md"), rows[0]
        assert rows[0]["meets_min_evidence"] is True, rows[0]
        assert rows[0]["auto_apply"] is False, rows[0]


@pytest.mark.live_corpus
def test_cli_no_fts_status_draft_never_auto_applies(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **os.environ}
    cli = REPO / "search_knowledge.py"
    cmd = [sys.executable, str(cli), "RAG Knowledge-Base Build SOP Anti-BSOD",
           "--status", "draft", "--min-evidence", "E2", "--top", "5",
           "--format", "hook", "--no-fts"]
    proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["backend"] == "local-bm25", payload
    assert payload["results"], payload
    assert all(row["status"].lower() == "draft" for row in payload["results"]), payload
    matched = [row for row in payload["results"]
               if row["id"] == "rag-kb-build-sop-anti-bsod"]
    assert matched, payload
    for row in matched:
        assert row["meets_min_evidence"] is True, row
        assert row["auto_apply"] is False, row


def test_search_local_fts_relevance_floor_and_or_fallback_never_auto_apply(tmp_path):
    lessons_dir = tmp_path / "lessons"
    _write_lesson(lessons_dir / "contrib" / "both.md", "Both words", "ops",
                  "alphaword betaword gammaword timeout fix", evidence_level="E3")
    _write_lesson(lessons_dir / "contrib" / "partial.md", "Partial words", "ops",
                  "alphaword betaword timeout fix", evidence_level="E3")
    _write_lesson(lessons_dir / "contrib" / "noise.md", "Only timeout", "ops",
                  "timeout retry fix", evidence_level="E3")
    engine.build_local_fts_index(lessons_dir)

    # AND hit (all query terms) keeps auto_apply; the OR supplement is visible but never auto-applies.
    rows = engine.search_local_fts("alphaword betaword gammaword", min_evidence="E2", top=10)
    by_name = {r["path"].rsplit("/", 1)[-1]: r for r in rows}
    assert "both.md" in by_name, rows
    assert by_name["both.md"]["auto_apply"] is True, by_name["both.md"]
    if "partial.md" in by_name:
        assert by_name["partial.md"]["auto_apply"] is False, by_name["partial.md"]
    assert "noise.md" not in by_name, rows

    # An unknown word plus a common word must not pass the relevance floor just because "timeout"
    # matched: the unknown term carries max IDF, so coverage is below the floor -> no results.
    noise = engine.search_local_fts("timeout zzznonsenseword", min_evidence="E2", top=10)
    assert noise == [], noise


def test_local_fts_build_keeps_wal_and_never_uses_memory_or_synchronous_off():
    conn = engine._l2()
    statements = []
    conn.set_trace_callback(statements.append)
    try:
        engine.build_local_fts_index()
    finally:
        conn.set_trace_callback(None)
    joined = "\n".join(statements).lower()
    assert "journal_mode=memory" not in joined.replace(" ", ""), joined[-2000:]
    assert "synchronous=off" not in joined.replace(" ", ""), joined[-2000:]
    assert str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
    assert int(conn.execute("PRAGMA synchronous").fetchone()[0]) == 1  # NORMAL, not OFF (0)


def test_file_cache_preserves_evidence_level_and_migrates_old_schema(tmp_path, monkeypatch):
    old_db = tmp_path / "old_cache.db"
    old = sqlite3.connect(old_db)
    old.execute(
        "CREATE TABLE file_cache (path TEXT PRIMARY KEY, mtime REAL, size INT, title TEXT, "
        "domain TEXT, status TEXT, reference TEXT, scope TEXT, source TEXT, tags TEXT)"
    )
    old.commit()
    old.close()
    monkeypatch.setattr(engine, "_CACHE_DB", old_db)
    monkeypatch.setattr(engine, "REPO", tmp_path)
    monkeypatch.setattr(engine, "_L2_CONN", None)
    monkeypatch.setattr(engine, "_L2_CONN_PATH", None)
    conn = engine._l2()
    cols = {row[1] for row in conn.execute("PRAGMA table_info(file_cache)")}
    assert {"language", "evidence_level"} <= cols, cols

    lessons_dir = tmp_path / "fixture_lessons"
    _write_lesson(lessons_dir / "contrib" / "e3.md", "Evidence cached", "ops",
                  "cached evidence token", evidence_level="E3", status="published")
    first = engine._load_docs_cached(lessons_dir, is_lesson=False)
    assert [d.evidence_level for d in first] == ["E3"]
    second = engine._load_docs_cached(lessons_dir, is_lesson=False)
    assert [d.evidence_level for d in second] == ["E3"], (
        "the second lookup served file_cache without evidence_level and downgraded to E0"
    )


@pytest.mark.live_corpus
def test_cli_format_hook_keeps_domain_when_flag_value_equals_query(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **os.environ}
    cli = REPO / "search_knowledge.py"
    proc = subprocess.run(
        [sys.executable, str(cli), "fanuc", "--domain", "fanuc", "--format", "hook"],
        cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["query"] == "fanuc", payload
    assert payload["domain"] == "fanuc", payload
    assert payload["results"], payload
    assert all(str(r.get("domain", "")).lower() == "fanuc" for r in payload["results"]), (
        payload["results"]
    )


def test_cli_format_hook_empty_and_leading_dash_query_stay_json(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **os.environ}
    cli = REPO / "search_knowledge.py"
    empty = subprocess.run(
        [sys.executable, str(cli), "--format", "hook"],
        cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120,
    )
    assert empty.returncode == 0, empty.stderr
    payload = json.loads(empty.stdout)
    assert payload["query"] == "" and payload["results"] == [], payload
    assert payload["count"] == 0 and payload["auto_apply_allowed"] is False, payload
    assert payload["guardrail"]["low_evidence_auto_apply"] is False, payload
    assert set(payload["evidence_levels"]) == {"E0", "E1", "E2", "E3", "E4"}, payload

    dash = subprocess.run(
        [sys.executable, str(cli), "--format", "hook", "--", "--not-a-flag"],
        cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120,
    )
    assert dash.returncode == 0, dash.stderr
    dash_payload = json.loads(dash.stdout)
    assert dash_payload["query"] == "--not-a-flag", dash_payload
    assert dash_payload["backend"] == "local-fts5", dash_payload



def test_cli_format_hook_terminator_ignores_later_mode_flags(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **os.environ}
    cli = REPO / "search_knowledge.py"
    for flag in ("--json", "--heal"):
        proc = subprocess.run(
            [sys.executable, str(cli), "--format", "hook", "--", flag],
            cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=120,
        )
        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["query"] == flag, payload
        assert payload["backend"] == "local-fts5", payload



@pytest.mark.live_corpus
def test_cli_hook_does_not_double_expand_query(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **os.environ}
    cli = REPO / "search_knowledge.py"
    proc = subprocess.run(
        [sys.executable, str(cli), "pip install timeout", "--min-evidence", "E2",
         "--format", "hook", "--top", "200"],
        cwd=str(REPO), env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["backend"] == "local-fts5", payload
    direct = engine.search_local_fts("pip install timeout", min_evidence="E2", top=200)
    assert payload["count"] == len(direct), (payload["count"], len(direct))
    assert payload["count"] > 0, payload


def test_local_fts_uses_canonical_lessons(monkeypatch, tmp_path):
    import misakanet.lesson_index as lesson_index

    lessons_dir = tmp_path / "lessons"
    _write_lesson(lessons_dir / "core" / "same.md", "Core copy", "ops", "canonicaltoken core")
    _write_lesson(lessons_dir / "en" / "same.md", "Mirror copy", "ops", "canonicaltoken mirror")
    only = lessons_dir / "core" / "same.md"
    calls = []
    monkeypatch.setattr(lesson_index, "canonical_lessons",
                        lambda root: calls.append(root) or [only])
    built = engine.build_local_fts_index(lessons_dir)
    assert calls and calls[0] == lessons_dir, calls
    assert built["docs"] == 1, built
    rows = engine.search_local_fts("canonicaltoken", top=5)
    assert [r["path"].rsplit("/", 1)[-1] for r in rows] == ["same.md"], rows
    assert rows[0]["title"] == "Core copy", rows[0]


def test_local_fts_falls_back_to_memory_when_cache_dir_unwritable(tmp_path, monkeypatch):
    blocker = tmp_path / "cache_is_a_file"
    blocker.write_text("not a directory", encoding="utf-8")
    monkeypatch.setattr(engine, "_CACHE_DIR", blocker)
    monkeypatch.setattr(engine, "_CACHE_DB", blocker / "search_cache.db")
    monkeypatch.setattr(engine, "_L2_CONN", None)
    monkeypatch.setattr(engine, "_L2_CONN_PATH", None)
    monkeypatch.setattr(engine, "_LOCAL_FTS_READY_PATHS", set())

    lessons_dir = tmp_path / "lessons"
    _write_lesson(lessons_dir / "contrib" / "fallback.md", "Readonly fallback", "ops",
                  "readonlytoken fallback fix", evidence_level="E3")
    built = engine.build_local_fts_index(lessons_dir)
    assert built["docs"] == 1, built
    rows = engine.search_local_fts("readonlytoken", min_evidence="E2", top=5)
    assert rows and rows[0]["path"].endswith("fallback.md"), rows
    assert rows[0]["auto_apply"] is True, rows[0]
    assert not (blocker / "search_cache.db").exists(), "an unwritable cache must stay untouched"


@pytest.mark.live_corpus
def test_cli_no_fts_format_hook_twice_preserves_evidence_levels(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **os.environ}
    cli = REPO / "search_knowledge.py"
    cmd = [sys.executable, str(cli), "alembic upgrade head fails",
           "--min-evidence", "E2", "--format", "hook", "--no-fts"]
    runs = []
    for _ in range(2):
        proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120)
        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["backend"] == "local-bm25", payload
        runs.append([(r["path"], r["evidence_level"], r["auto_apply"])
                     for r in payload["results"]])
    assert runs[0] == runs[1], (runs[0], runs[1])
    assert any(level == "E3" and auto for _, level, auto in runs[0]), runs[0]


def test_cli_format_hook_and_rollback_no_fts(tmp_path):
    env = {"MISAKANET_CACHE_DIR": str(tmp_path / "cache"), **{
        k: v for k, v in __import__("os").environ.items()
    }}
    cli = REPO / "search_knowledge.py"
    cmd = [sys.executable, str(cli), "SRVO", "--domain", "fanuc",
           "--min-evidence", "E2", "--format", "hook"]
    proc = subprocess.run(cmd, cwd=str(REPO), env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["backend"] == "local-fts5", payload
    assert payload["domain"] == "fanuc" and payload["min_evidence"] == "E2"
    assert set(payload["evidence_levels"]) == {"E0", "E1", "E2", "E3", "E4"}
    for row in payload["results"]:
        if row["evidence_level"] in ("E0", "E1"):
            assert row["auto_apply"] is False, row

    env_off = dict(env, MISAKANET_NO_FTS="1")
    proc2 = subprocess.run(cmd, cwd=str(REPO), env=env_off, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
    assert proc2.returncode == 0, proc2.stderr
    fallback = json.loads(proc2.stdout)
    assert fallback["backend"] == "local-bm25", fallback
    for row in fallback["results"]:
        if row["evidence_level"] in ("E0", "E1"):
            assert row["auto_apply"] is False, row


@pytest.mark.live_corpus
def test_local_fts_result_cache_respects_query_alias_switch(monkeypatch):
    engine.build_local_fts_index()
    monkeypatch.delenv("MISAKANET_QUERY_ALIASES", raising=False)
    engine._LOCAL_FTS_RESULT_CACHE.clear()
    on = engine.search_local_fts("中文乱码", min_evidence="E2", top=5)
    assert on, "sanity: expanded query should return hits"
    monkeypatch.setenv("MISAKANET_QUERY_ALIASES", "0")
    off = engine.search_local_fts("中文乱码", min_evidence="E2", top=5)
    assert [r["id"] for r in off] != [r["id"] for r in on], (
        "the result cache key must include MISAKANET_QUERY_ALIASES; otherwise toggling the switch "
        "in-process is served the cached results from the other expansion mode"
    )


def test_local_fts_schema_version_mismatch_rebuilds_tables(tmp_path):
    lessons_dir = tmp_path / "lessons"
    _write_lesson(lessons_dir / "contrib" / "schema.md", "Schema row", "ops",
                  "schema-version-token fix", evidence_level="E3")
    first = engine.build_local_fts_index(lessons_dir)
    assert first["docs"] == 1, first
    conn = engine._l2()
    conn.execute("UPDATE local_fts_meta SET value='0' WHERE key='schema_version'")
    conn.commit()
    # Simulate a fresh process: the per-path ready cache is process-local.
    engine._LOCAL_FTS_READY_PATHS.clear()
    engine._ensure_local_fts_schema(conn)
    version = conn.execute(
        "SELECT value FROM local_fts_meta WHERE key='schema_version'"
    ).fetchone()[0]
    assert version == engine.LOCAL_FTS_SCHEMA_VERSION
    assert conn.execute("SELECT COUNT(*) FROM local_fts_docs").fetchone()[0] == 0, (
        "a schema version mismatch must drop/rebuild the derived FTS tables, not keep old rows"
    )
    rebuilt = engine.build_local_fts_index(lessons_dir)
    assert rebuilt["docs"] == 1 and rebuilt["added"] == 1, rebuilt


def test_cli_no_fts_status_stale_and_superseded_never_auto_apply(tmp_path, monkeypatch, capsys):
    import search_knowledge
    from misakanet.search.engine import CachedDoc

    docs = []
    for status in ("stale", "superseded"):
        filepath = tmp_path / "lessons" / "core" / f"{status}.md"
        docs.append(CachedDoc(
            filename=filepath.name,
            filepath=filepath,
            content=f"statustoken {status} fix body",
            title=f"{status} statustoken lesson",
            domain="ops",
            status=status,
            tags=["statustoken"],
            evidence_level="E3",
            is_lesson=True,
        ))
    monkeypatch.setattr(engine, "REPO", tmp_path)
    monkeypatch.setattr(engine, "_L1_CACHE", {})
    monkeypatch.setattr(search_knowledge, "_load_docs_anywhere", lambda remote=False: list(docs))
    monkeypatch.setattr(search_knowledge, "_ensure_utf8_stdout", lambda: None)

    for status in ("stale", "superseded"):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "search_knowledge.py",
                "statustoken",
                "--status",
                status,
                "--min-evidence",
                "E2",
                "--top",
                "5",
                "--format",
                "hook",
                "--no-fts",
            ],
        )
        search_knowledge.main()
        payload = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        assert payload["backend"] == "local-bm25", payload
        assert payload["results"], payload
        assert all(row["status"].lower() == status for row in payload["results"]), payload
        assert all(row["meets_min_evidence"] is True for row in payload["results"]), payload
        assert all(row["auto_apply"] is False for row in payload["results"]), payload


def test_filelist_cache_invalidates_when_git_index_changes(tmp_path):
    repo = tmp_path / "repo"
    lessons = repo / "lessons"
    _write_lesson(lessons / "core" / "first.md", "First lesson", "ops",
                  "firsttoken body", evidence_level="E3")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "add", "lessons/core/first.md"],
        check=True, capture_output=True,
    )
    # A pre-existing untracked lesson: git add changes only .git/index, not any directory mtime.
    _write_lesson(lessons / "core" / "second.md", "Second lesson", "ops",
                  "secondtoken body", evidence_level="E3")

    tracked_before = [p.name for p in engine._local_fts_fast_files(lessons)]
    assert tracked_before == ["first.md"], tracked_before
    dir_mtimes_before = {
        str(d): os.stat(d).st_mtime_ns
        for d in (lessons, lessons / "core")
    }
    index_path = repo / ".git" / "index"
    index_before = os.stat(index_path).st_mtime_ns

    subprocess.run(
        ["git", "-C", str(repo), "add", "lessons/core/second.md"],
        check=True, capture_output=True,
    )
    if os.stat(index_path).st_mtime_ns == index_before:
        # Filesystems with coarse timestamp resolution can land git add in the same tick.
        os.utime(index_path, ns=(os.stat(index_path).st_atime_ns, index_before + 1_000_000))

    dir_mtimes_after = {
        str(d): os.stat(d).st_mtime_ns
        for d in (lessons, lessons / "core")
    }
    assert dir_mtimes_after == dir_mtimes_before

    tracked_after = {p.name for p in engine._local_fts_fast_files(lessons)}
    assert tracked_after == {"first.md", "second.md"}, tracked_after


def test_tree_signature_follows_worktree_gitdir_pointer(tmp_path):
    repo = tmp_path / "repo"
    lessons = repo / "lessons"
    _write_lesson(lessons / "core" / "first.md", "First lesson", "ops",
                  "firsttoken body", evidence_level="E3")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(repo), "add", "lessons/core/first.md"],
        check=True, capture_output=True,
    )
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: ../repo/.git\n", encoding="utf-8")
    linked_lessons = linked / "lessons"
    linked_lessons.mkdir()

    signature = engine._local_fts_tree_signature(linked_lessons)
    marker, index_path, index_mtime_ns = signature[-1]
    assert marker == "__git_index__"
    assert Path(index_path).resolve() == (repo / ".git" / "index").resolve()
    assert index_mtime_ns is not None
