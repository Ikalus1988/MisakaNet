"""Local incremental SQLite FTS5 search + hook entry point (#6767 follow-up).

Pins the storage shape, incremental build behaviour, CJK bigram column, recall parity
against the old pure-Python BM25 path, the low-evidence guardrail, and the rollback
switch (--no-fts / MISAKANET_NO_FTS).
"""
from __future__ import annotations

import json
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
                  evidence_level: str = "E2", tags=None) -> None:
    tags_line = ""
    if tags:
        tags_line = f"tags: {json.dumps(tags)}\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "---\n"
        f"title: {json.dumps(title, ensure_ascii=False)}\n"
        f"domain: {domain}\n"
        f"status: published\n"
        f"evidence_level: {evidence_level}\n"
        f"{tags_line}"
        "---\n\n"
        f"{body}\n",
        encoding="utf-8",
    )


def test_first_build_and_incremental_second_load_on_canonical_corpus():
    t0 = time.perf_counter()
    first = engine.build_local_fts_index()
    elapsed_first_ms = (time.perf_counter() - t0) * 1000.0
    assert first["docs"] == 1335, first
    assert first["added"] == 1335, first
    assert first["changed"] == 1335, first
    # Acceptance target: first build < 1s on the 1335 canonical lessons. Keep a
    # little host-jitter tolerance while failing a real full-corpus rescan/rebuild.
    assert elapsed_first_ms < 1500, f"first build took {elapsed_first_ms:.0f} ms"

    t1 = time.perf_counter()
    second = engine.build_local_fts_index()
    elapsed_second_ms = (time.perf_counter() - t1) * 1000.0
    assert second["docs"] == 1335, second
    assert second["changed"] == 0, second
    assert elapsed_second_ms < 500, f"incremental second load took {elapsed_second_ms:.0f} ms"

    conn = engine._l2()
    assert str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 5000
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'local_fts_fts'"
    ).fetchone()[0]
    assert "fts5" in ddl.lower() and "cjk" in ddl.lower() and "unicode61" in ddl.lower(), ddl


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


def test_chinese_query_uses_cjk_bigram_column_and_finds_lesson():
    engine.build_local_fts_index()
    results = engine.search_local_fts("中文乱码怎么解决", top=5)
    assert results, "Chinese query returned nothing"
    assert any(r["path"].endswith("python-gbk-encoding-error.md") for r in results), results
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
    timings = []
    for query in queries:
        engine._LOCAL_FTS_RESULT_CACHE.clear()
        t0 = time.perf_counter()
        results = engine.search_local_fts(query, domain="fanuc", min_evidence="E2", top=5)
        timings.append((time.perf_counter() - t0) * 1000.0)
        for row in results:
            if row["evidence_level"] in ("E0", "E1"):
                assert row["auto_apply"] is False, row
    # Warm/hook path: median well under the 5 ms acceptance budget.
    assert statistics.median(timings) < 5.0, timings
    assert max(timings) < 25.0, timings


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
