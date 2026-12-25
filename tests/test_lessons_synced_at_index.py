#!/usr/bin/env python3
"""`SELECT MAX(synced_at) AS last FROM lessons` must be answered by an index, not a scan (2026-12-26).

The corpus-change fingerprint that `refreshSearchIndex` reads to decide "did the corpus change" ran
as a full scan of every lesson row: `lessons` shipped with indexes on domain/status/updated/created
but none on `synced_at`. Measured on production over 24h with `wrangler d1 insights`:

    SELECT MAX(synced_at) AS last FROM lessons
      132 calls · 179,323 rows read · 1,358 rows/call · 4.4s · 7.5% of the worker's top-10 D1 time

The fix is an index, which a string assertion cannot prove — a test that greps for the index name
only proves the name is there, not that the planner uses it. So this file runs SQLite's own query
planner against the **real** schema and asserts the plan, the way `tests/test_d1_read_hotspots.py`
does for the E4 count. It also proves the index is load-bearing: the same query without it scans,
with it is a one-entry covering-index lookup.

And it pins that the worker creates the index itself: the schema workflow is dispatched by hand, so
if the index lived only in `schema.sql` the fix would depend on somebody remembering to run it.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WORKER = REPO / "workers" / "register-proxy-sw.js"
SCHEMA = REPO / "workers" / "d1" / "schema.sql"

MAX_QUERY = "SELECT MAX(synced_at) AS last FROM lessons"


def _plan(db: sqlite3.Connection, sql: str) -> str:
    rows = db.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
    return "\n".join(str(row[-1]) for row in rows)


def _seed(db: sqlite3.Connection, n: int = 300) -> None:
    for i in range(n):
        day = (i % 28) + 1
        db.execute(
            "INSERT INTO lessons (id, title, updated, synced_at) VALUES (?, ?, ?, ?)",
            (f"lesson-{i}", "title", f"2026-12-{day:02d}", f"2026-12-{day:02d}T00:00:00"),
        )
    db.commit()


def _replica_with_schema() -> sqlite3.Connection:
    """Production shape, built from the worker's own schema file (not a retyped copy)."""
    db = sqlite3.connect(":memory:")
    db.executescript(SCHEMA.read_text(encoding="utf-8"))
    _seed(db)
    return db


def test_the_schema_ships_the_synced_at_index():
    assert "idx_lessons_synced_at" in SCHEMA.read_text(encoding="utf-8"), (
        "workers/d1/schema.sql no longer creates idx_lessons_synced_at — the index that makes "
        "MAX(synced_at) a lookup instead of a full corpus scan")


def test_max_synced_at_is_answered_by_the_covering_index():
    plan = _plan(_replica_with_schema(), MAX_QUERY)
    assert "idx_lessons_synced_at" in plan, (
        f"the fingerprint is not using idx_lessons_synced_at and will scan every lesson row:\n{plan}")
    # A covering-index MIN/MAX is a `SEARCH ... USING COVERING INDEX`; a plain table scan is not.
    assert "COVERING INDEX" in plan, plan
    assert "SCAN lessons" not in plan, plan


def test_without_the_index_the_query_scans_every_row():
    """The other half: prove the index is load-bearing, not decoration.

    Without `idx_lessons_synced_at` the planner has no choice but to touch the table for every row —
    this is the pre-fix shape the production numbers above were measured on.
    """
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE lessons (id TEXT PRIMARY KEY, title TEXT, updated TEXT, synced_at TEXT)")
    _seed(db)
    plan = _plan(db, MAX_QUERY)
    assert "idx_lessons_synced_at" not in plan, plan
    assert "USING COVERING INDEX" not in plan, plan


def test_the_worker_creates_the_index_itself_so_a_deploy_alone_is_enough():
    """The schema workflow is run by hand; the worker must ensure the index or a deploy alone misses it."""
    worker = WORKER.read_text(encoding="utf-8")
    start = worker.find("async function ensureLessonsSyncedAtIndex(")
    assert start != -1, "the worker no longer ensures idx_lessons_synced_at at runtime"
    end = worker.find("\n}", start)
    function = worker[start:end]
    assert "idx_lessons_synced_at" in function, (
        "idx_lessons_synced_at must be created by ensureLessonsSyncedAtIndex, or a deploy alone "
        "will not create it")
    # And it must actually ride the fingerprint read rather than sit in dead code.
    fetch_start = worker.find("async function fetchD1SyncStamp(")
    assert fetch_start != -1, "fetchD1SyncStamp is gone"
    fetch_end = worker.find("\n}", fetch_start)
    assert "ensureLessonsSyncedAtIndex" in worker[fetch_start:fetch_end], (
        "fetchD1SyncStamp must call ensureLessonsSyncedAtIndex before its MAX(synced_at) read")


if __name__ == "__main__":  # pragma: no cover
    for _name, _fn in list(globals().items()):
        if _name.startswith("test_") and callable(_fn):
            print(f"  {_name} ... ", end="", flush=True)
            _fn()
            print("ok")
