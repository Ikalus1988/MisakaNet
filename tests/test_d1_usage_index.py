#!/usr/bin/env python3
"""`lesson_usage(event, created_at)` composite index for the 7-day analytics aggregates.

The `/api/analytics` 7-day queries filter `WHERE event = ? AND created_at >= datetime('now','-7 days')`.
Before this index the planner drove off `idx_usage_event(event)` and walked every row with that
event since the table began; `lesson_usage` has no retention, so the 7-day window kept shrinking
relative to the scanned range. The composite index lets the range stay inside `event + created_at`.

`workers/d1/schema.sql` is re-applied to production on every lessons push and daily by
`sync-d1.yml`, so the new statement must stay `CREATE INDEX IF NOT EXISTS` and the two older
single-column indexes (`idx_usage_event`, `idx_usage_created`) are kept for other readers.

The assertions run the real schema through an in-memory SQLite engine, because a name in the file
does not prove the index exists with the right column order and uniqueness. The plan itself is not
pinned here: as `docs/maintainer/d1-cost.md` records, `EXPLAIN QUERY PLAN` output is SQLite-version
dependent and must not become a generic CI gate.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "workers" / "d1" / "schema.sql"

NEW_INDEX = "idx_usage_event_created"
OLD_INDEXES = ("idx_usage_event", "idx_usage_created")
NEW_INDEX_DDL = (
    "CREATE INDEX IF NOT EXISTS idx_usage_event_created "
    "ON lesson_usage(event, created_at);"
)


def _schema() -> str:
    return SCHEMA.read_text(encoding="utf-8")


def _load(sql: str) -> sqlite3.Connection:
    """Apply a schema string to a fresh in-memory database, exactly as the workflow does."""
    db = sqlite3.connect(":memory:")
    db.executescript(sql)
    return db


def _usage_index_names(db: sqlite3.Connection) -> set[str]:
    return {
        row[1]
        for row in db.execute("PRAGMA index_list(lesson_usage)").fetchall()
    }


def _assert_usage_index(sql: str) -> None:
    """Fail if `idx_usage_event_created` is missing, unique, or not exactly `(event, created_at)`."""
    db = _load(sql)
    try:
        names = _usage_index_names(db)
        assert NEW_INDEX in names, (
            f"lesson_usage must carry {NEW_INDEX}; it serves the event + created_at 7-day range")
        assert "lesson_usage" in {
            row[0] for row in db.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }, "lesson_usage table disappeared from the schema"

        info = db.execute(f"PRAGMA index_list(lesson_usage)").fetchall()
        entry = next(row for row in info if row[1] == NEW_INDEX)
        # (seq, name, unique, origin, partial) — the index must not be UNIQUE.
        assert entry[2] == 0, f"{NEW_INDEX} must not be UNIQUE (lesson_usage has duplicate events)"
        assert entry[4] == 0, f"{NEW_INDEX} must not be a partial index"

        columns = [
            row[2]
            for row in db.execute(f"PRAGMA index_info({NEW_INDEX})").fetchall()
        ]
        assert columns == ["event", "created_at"], (
            f"{NEW_INDEX} must be ordered (event, created_at), got {columns!r}; "
            "the range predicate needs event first and created_at second")

        for old in OLD_INDEXES:
            assert old in names, (
                f"{old} is still used by other lesson_usage readers and must be kept")
    finally:
        db.close()


def test_schema_creates_the_usage_composite_index():
    _assert_usage_index(_schema())


def test_new_index_is_declared_with_if_not_exists():
    schema = _schema()
    assert NEW_INDEX_DDL in schema, (
        "the composite index must stay an idempotent CREATE INDEX IF NOT EXISTS: schema.sql is "
        "re-applied to production on every lessons push and daily")
    assert "DROP INDEX" not in schema.upper().replace("INDEX IF NOT EXISTS", ""), (
        "schema.sql has no DROP INDEX; the old single-column indexes remain in place")


def test_reapplying_the_whole_schema_twice_is_idempotent():
    """`sync-d1.yml` runs the file again and again against the live database."""
    db = sqlite3.connect(":memory:")
    try:
        schema = _schema()
        db.executescript(schema)
        db.executescript(schema)  # a second apply must not raise
        names = _usage_index_names(db)
        assert names == {NEW_INDEX, *OLD_INDEXES}
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='index' AND name=?",
            (NEW_INDEX,),
        ).fetchone()[0] == 1
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='lesson_usage'"
        ).fetchone()[0] == 1
    finally:
        db.close()


def test_removing_the_index_makes_the_check_fail():
    """Mutation self-test: deleting the DDL line must turn the real assertion red."""
    schema = _schema()
    mutated = schema.replace(NEW_INDEX_DDL, "")
    assert mutated != schema, "the mutation must actually remove the statement"
    with pytest.raises(AssertionError, match=NEW_INDEX):
        _assert_usage_index(mutated)


def test_renaming_the_index_makes_the_check_fail():
    schema = _schema()
    mutated = schema.replace(NEW_INDEX, "idx_usage_wrong_name")
    assert mutated != schema
    with pytest.raises(AssertionError, match=NEW_INDEX):
        _assert_usage_index(mutated)


def test_wrong_column_order_makes_the_check_fail():
    schema = _schema()
    mutated = schema.replace(
        "ON lesson_usage(event, created_at)",
        "ON lesson_usage(created_at, event)",
    )
    assert mutated != schema
    with pytest.raises(AssertionError, match="ordered \\(event, created_at\\)"):
        _assert_usage_index(mutated)


def test_unique_index_mutation_makes_the_check_fail():
    schema = _schema()
    mutated = schema.replace(
        "CREATE INDEX IF NOT EXISTS idx_usage_event_created",
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_usage_event_created",
    )
    assert mutated != schema
    with pytest.raises(AssertionError, match="must not be UNIQUE"):
        _assert_usage_index(mutated)


def test_dropping_an_old_single_column_index_makes_the_check_fail():
    schema = _schema()
    mutated = schema.replace("CREATE INDEX IF NOT EXISTS idx_usage_event ON lesson_usage(event);", "")
    assert mutated != schema
    with pytest.raises(AssertionError, match="idx_usage_event"):
        _assert_usage_index(mutated)
