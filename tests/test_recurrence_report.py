#!/usr/bin/env python3
"""The recurrence KPI: its arithmetic, its two failure shapes, and the SQL it really runs.

The recurrence number is the KPI of line A, and this module is the **single source** of it
(`scripts/recurrence_report.py`): the window, the threshold, the normalization, the shape predicate
and the probe exclusion are all defined there. Two definitions had drifted apart before
2026-12-04 — the owner's 2026-10-28 decision read `lesson_usage`, this reader read
`search_signals` — so the tests below pin **one** definition, including the query's selection
semantics, which are checked against `sqlite3` and the worker's own DDL rather than against
production D1 (the one thing no local test can read).
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import recurrence_report as rr  # noqa: E402

#: The day the fixture reading is about. The window ends on it, like the heartbeat's.
DAY = "2026-12-03"


def _search_signals_table(db: sqlite3.Connection) -> None:
    """The worker's own DDL, so a column rename breaks these tests rather than the query."""
    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    create = re.search(r"CREATE TABLE IF NOT EXISTS search_signals \(([\s\S]*?)\)`", worker)
    assert create, "the worker no longer declares search_signals where this test looks"
    db.execute(f"CREATE TABLE search_signals ({create.group(1)})")
    for column in ("query_hash TEXT", "client_hint TEXT", "agent TEXT", "version TEXT", "os TEXT",
                   "latency_ms INTEGER"):
        db.execute(f"ALTER TABLE search_signals ADD COLUMN {column}")


def _counters_table(db: sqlite3.Connection) -> None:
    """The `counters` DDL from the repository's schema file."""
    schema = (REPO / "workers" / "d1" / "schema.sql").read_text(encoding="utf-8")
    create = re.search(r"CREATE TABLE IF NOT EXISTS counters \(([\s\S]*?)\n\);", schema)
    assert create, "workers/d1/schema.sql no longer declares counters where this test looks"
    db.execute(f"CREATE TABLE counters ({create.group(1)})")


def _row(summary: dict) -> tuple:
    """The summary row, as the SQL returns it."""
    return (summary["distinct_queries"], summary["recurring_queries"],
            summary["recurring_same_lesson_pairs"], summary["window_rows"],
            summary["unshapeable_rows"], summary["probe_rows_excluded"])


# ── the arithmetic ───────────────────────────────────────────────────────────────────────────

def test_the_rate_is_recurring_questions_over_distinct_questions():
    summary = rr.summarize({"distinct_queries": 1043, "recurring_queries": 12,
                            "recurring_same_lesson_pairs": 7, "window_rows": 8410,
                            "unshapeable_rows": 3102, "probe_rows_excluded": 96,
                            "newest": "2026-12-03T09:00:00Z"})
    assert summary["rate"] == 12 / 1043
    assert summary["recurring_same_lesson_pairs"] == 7
    assert summary["probe_rows_excluded"] == 96


def test_a_zero_denominator_is_no_rate_not_zero_percent():
    summary = rr.summarize({"distinct_queries": 0, "recurring_queries": 0})
    assert summary["rate"] is None
    out = "\n".join(rr.render({"recurrence": summary}, 30, 3))
    assert "—" in out
    assert "0.0%" not in out


def test_a_failed_read_is_not_a_zero():
    """`None` in, `None` out — the heartbeat has to be able to tell the two apart."""
    assert rr.summarize(None) == {}
    assert rr.gap_summary(None) == {}


def test_a_stale_table_says_so_instead_of_reporting_a_normal_rate():
    old = (rr.date.today().replace(year=rr.date.today().year - 1)).isoformat()
    result = {"recurrence": rr.summarize({"distinct_queries": 100, "recurring_queries": 5,
                                           "newest": old})}
    out = "\n".join(rr.render(result, 30, 3))
    assert "days old" in out
    assert "not today" in out


def test_wrangler_envelopes_and_bare_arrays_both_parse():
    rows = [{"distinct_queries": 1, "recurring_queries": 0}]
    assert rr.result_rows('[{"results": ' + str(rows).replace("'", '"') + ', "success": true}]') == rows
    assert rr.result_rows(str(rows).replace("'", '"')) == rows


def test_both_readings_read_the_telemetry_database(monkeypatch):
    """The main database's `search_signals` and `counters` are frozen copies (#4696)."""
    seen = []

    def fake_wrangler_json(database, sql):
        seen.append(database)
        return [{}]

    monkeypatch.setattr(rr, "wrangler_json", fake_wrangler_json)
    rr.main([])
    assert seen == ["misakanet-ops", "misakanet-ops", "misakanet-ops"]


# ── ② and ③: the owner's 2026-10-28 decisions, carried over unchanged ────────────────────────

def test_the_shape_predicate_and_threshold_are_the_decisions_that_were_taken():
    assert (rr.MIN_QUERY_LENGTH, rr.MAX_QUERY_LENGTH) == (12, 120)
    assert rr.MIN_RECURRING_DAYS == 3
    assert rr.WINDOW_DAYS == 30


def test_the_sql_carries_the_predicate_the_threshold_and_the_window():
    sql = rr.summary_sql()
    assert "LENGTH(q) BETWEEN 12 AND 120" in sql
    assert "INSTR(q, char(10)) = 0" in sql
    assert "HAVING COUNT(DISTINCT day) >= 3" in sql
    assert "LOWER(TRIM(query))" in sql


def test_the_window_ends_on_the_reported_day_not_on_the_day_the_digest_is_read():
    """The heartbeat reports the day that just ended; its window has to end on that day."""
    start, end = rr.window_bounds(30, DAY)
    assert end == DAY
    assert start == "2026-11-04"
    sql = rr.summary_sql(30, 3, (), DAY)
    assert "'2026-11-04 00:00:00'" in sql
    assert "datetime('2026-12-03', '+1 day')" in sql


def test_the_query_selects_exactly_what_the_predicate_claims():
    """The SQL's selection semantics, run against `sqlite3` and the worker's own DDL.

    A question counts when it comes back on three or more distinct days; a probe does not count at
    all; an anonymous caller (`NULL` `client_hint`) is not a probe and must survive; a pasted
    prompt and a one-word literal are not questions; an unanswered search is not a question that
    came back.
    """
    db = sqlite3.connect(":memory:")
    _search_signals_table(db)
    _counters_table(db)
    hints = rr.probe_client_hints()
    db.executemany(
        "INSERT INTO search_signals (solved, query, top_id, client_hint, created_at) "
        "VALUES (?, ?, ?, ?, ?)", [
            # a real question, back on three days, answered by the same lesson
            (1, "pip install timeout", "lessons/a.md", None, "2026-12-01 10:00:00"),
            (1, "pip install timeout", "lessons/a.md", None, "2026-12-02 10:00:00"),
            (1, "pip install timeout", "lessons/a.md", None, "2026-12-03 10:00:00"),
            # back on two days only → in the denominator, not in the numerator
            (1, "npm run build fails locally", "lessons/b.md", None, "2026-12-01 10:00:00"),
            (1, "npm run build fails locally", "lessons/b.md", None, "2026-12-02 10:00:00"),
            # our own probe: the same fixed question every day → excluded
            (1, "wsl2 landlock 文件系统沙箱", "lessons/c.md", hints[0], "2026-12-01 10:00:00"),
            (1, "wsl2 landlock 文件系统沙箱", "lessons/c.md", hints[0], "2026-12-02 10:00:00"),
            (1, "wsl2 landlock 文件系统沙箱", "lessons/c.md", hints[0], "2026-12-03 10:00:00"),
            # an anonymous caller: a NULL hint is not a probe and must not be dropped with them
            (1, "anonymous recurring question", "lessons/d.md", None, "2026-12-01 11:00:00"),
            (1, "anonymous recurring question", "lessons/d.md", None, "2026-12-02 11:00:00"),
            (1, "anonymous recurring question", "lessons/d.md", None, "2026-12-03 11:00:00"),
            # a one-word literal → not a question
            (1, "x", None, None, "2026-12-01 11:00:00"),
            (1, "x", None, None, "2026-12-02 11:00:00"),
            (1, "x", None, None, "2026-12-03 11:00:00"),
            # a pasted prompt (it carries a newline) → not a question
            (1, "you are a helpful agent please read the repo\nand tell me why", "lessons/e.md",
             None, "2026-12-01 11:00:00"),
            (1, "you are a helpful agent please read the repo\nand tell me why", "lessons/e.md",
             None, "2026-12-02 11:00:00"),
            (1, "you are a helpful agent please read the repo\nand tell me why", "lessons/e.md",
             None, "2026-12-03 11:00:00"),
            # an unanswered search → not a question that came back
            (0, "never answered question here", None, None, "2026-12-01 11:00:00"),
            (0, "never answered question here", None, None, "2026-12-02 11:00:00"),
            (0, "never answered question here", None, None, "2026-12-03 11:00:00"),
            # outside the window → not counted at all
            (1, "an old recurring question here", "lessons/f.md", None, "2026-01-01 10:00:00"),
            (1, "an old recurring question here", "lessons/f.md", None, "2026-01-02 10:00:00"),
            (1, "an old recurring question here", "lessons/f.md", None, "2026-01-03 10:00:00"),
        ])
    db.executemany("INSERT INTO counters (scope, bucket, period, count) VALUES (?, ?, ?, ?)", [
        ("gap", "docker exit 137", "2026-12-01", 1),
        ("gap", "docker exit 137", "2026-12-02", 1),
        ("gap", "docker exit 137", "2026-12-03", 1),
        ("gap", "short", "2026-12-01", 1),          # too short to be a question
        ("gap", "docker exit 137", "2026-01-01", 1),  # outside the window
    ])
    cursor = db.execute(rr.summary_sql(30, 3, hints, DAY))
    names = [column[0] for column in cursor.description]
    summary = rr.summarize(dict(zip(names, cursor.fetchone())))
    assert _row(summary) == (3, 2, 2, 17, 6, 3), (
        "the summary SQL no longer selects (distinct, recurring, same_lesson, window_rows, "
        "unshapeable, probe_rows) the way the predicate is described")
    assert summary["rate"] == 2 / 3

    listed = db.execute(rr.recurring_list_sql(30, 3, hints, 10, DAY)).fetchall()
    assert listed == [("anonymous recurring question", 3, 1), ("pip install timeout", 3, 1)]

    cursor = db.execute(rr.gap_sql(30, 3, DAY))
    names = [column[0] for column in cursor.description]
    gap = rr.gap_summary(dict(zip(names, cursor.fetchone())))
    assert (gap["buckets_total"], gap["recurring_buckets"], gap["bucket_days"]) == (1, 1, 3)


def test_an_anonymous_caller_is_not_dropped_with_the_probes():
    """`NULL IN (...)` is NULL, not false — the probe test has to fold it into `0`."""
    db = sqlite3.connect(":memory:")
    _search_signals_table(db)
    hints = rr.probe_client_hints()
    db.executemany(
        "INSERT INTO search_signals (solved, query, top_id, client_hint, created_at) "
        "VALUES (?, ?, ?, ?, ?)", [
            (1, "anonymous recurring question", "lessons/d.md", None, "2026-12-01 11:00:00"),
            (1, "anonymous recurring question", "lessons/d.md", None, "2026-12-02 11:00:00"),
            (1, "anonymous recurring question", "lessons/d.md", None, "2026-12-03 11:00:00"),
        ])
    cursor = db.execute(rr.summary_sql(30, 3, hints, DAY))
    names = [column[0] for column in cursor.description]
    summary = rr.summarize(dict(zip(names, cursor.fetchone())))
    assert summary["distinct_queries"] == 1
    assert summary["recurring_queries"] == 1
    assert summary["probe_rows_excluded"] == 0


# ── our own probes: excluded on the read side, by name ────────────────────────────────────────

def test_the_probe_list_is_explicit_and_named():
    """The list is this file's own parameter, and it says which clients it holds."""
    assert rr.PROBE_CLIENT_IDS == ("misakanet-ttfb-bench", "misakanet-body-probe")


def test_the_probe_hashes_are_the_workers_own_hash():
    """The hashes are pinned, and they are the worker's hash — cross-checked against node.

    `workers/register-proxy-sw.js` hashes `"{salt}:{client_id}"` with FNV-1a/32 and stores it as
    `client_hint`. The values below were produced by running that file's own `hashString` in node;
    if the worker's hash or salt changes, these two change with it and the exclusion silently
    stops matching — which is why the panel prints how many rows it removed.
    """
    assert rr.SIGNAL_SALT == "misakanet-signal-v1"
    assert rr.probe_client_hints() == ("9fa07d12", "7cf36f9a")
    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    assert "0x811c9dc5" in worker and "0x01000193" in worker
    assert 'env?.MISAKANET_SIGNAL_SALT || "misakanet-signal-v1"' in worker


def test_the_exclusion_is_in_the_sql_and_the_reading_says_how_many_rows_it_removed():
    hints = rr.probe_client_hints()
    sql = rr.summary_sql(30, 3, hints, DAY)
    assert "client_hint IN ('9fa07d12', '7cf36f9a')" in sql
    summary = rr.summarize({"distinct_queries": 10, "recurring_queries": 1,
                            "probe_rows_excluded": 96, "window_rows": 200})
    out = "\n".join(rr.render({"recurrence": summary}, 30, 3))
    assert "our own probes excluded: **96**" in out


def test_the_gap_reading_is_not_the_kpi():
    """Two readings, one KPI: the gap panel says so in the text."""
    result = {"recurrence": rr.summarize({"distinct_queries": 10, "recurring_queries": 1}),
              "gap_recurrence": rr.gap_summary({"buckets_total": 100, "recurring_buckets": 4})}
    out = "\n".join(rr.render(result, 30, 3))
    assert "This is not the KPI." in out
    assert "gap_recurrence_rate = 4 / 100 = 4.0%" in out
