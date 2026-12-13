#!/usr/bin/env python3
"""`digest_questions` must be a plain `CREATE TABLE IF NOT EXISTS` — this file is re-applied.

Why this gate exists (2026-12-12, #6390 stage 2)
------------------------------------------------
`workers/d1/schema.sql` is not a migration history. `sync-d1.yml` applies the whole file to
production on every push to `lessons/**` and on a daily schedule, so every statement in it runs
again and again against a live database. That makes three shapes legal and one shape dangerous:

* `CREATE TABLE IF NOT EXISTS` — idempotent, and it is how all seven existing tables got here;
* `CREATE INDEX IF NOT EXISTS` — same;
* *(nothing else touches a table's shape)*.

An `ALTER TABLE` is not idempotent (the second apply fails), and a
`create-new → INSERT SELECT → DROP → RENAME` block is worse than a failure: it is a data-loss
window that reopens on every apply. When a question started being filed as a comment on a weekly
digest (#6390), `questions.issue_number INTEGER UNIQUE NOT NULL` could no longer key the row, so
the shape had to change — and the design comment on that issue chose a **sibling table** over a
rebuild for exactly this reason. This test is what keeps a future edit from "fixing" that choice
with an `ALTER`.

It also asserts the columns, because the worker and the schema are edited in different files by
different means (one is deployed, the other is applied by a workflow) and nothing else stops a SQL
column from being used before it is declared — a runtime error on the request path, in production.
Same argument as `tests/test_d1_counters_schema.py`.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "workers" / "d1" / "schema.sql"
WORKER = REPO / "workers" / "register-proxy-sw.js"

#: The design comment on #6390 fixes this shape; changing it is a decision, not an edit.
DIGEST_COLUMNS = (
    "id", "dedup_hash", "digest_issue", "comment_id", "problem", "source", "status", "answer",
    "answer_comment_id", "issue_url", "created", "answered_at", "updated",
)


def _schema() -> str:
    return SCHEMA.read_text(encoding="utf-8")


def _table_sql() -> str:
    match = re.search(
        r"CREATE TABLE IF NOT EXISTS digest_questions\s*\((.*?)\n\);", _schema(), re.DOTALL)
    assert match, (
        "workers/d1/schema.sql must declare digest_questions — a question filed as a comment on a "
        "weekly digest has no issue_number to key `questions` on (#6390 stage 2)")
    return match.group(1)


def test_the_table_is_created_with_if_not_exists():
    """The whole file is applied repeatedly, so the guard is the contract."""
    assert re.search(r"CREATE TABLE IF NOT EXISTS digest_questions\b", _schema()), (
        "digest_questions must be created with IF NOT EXISTS: schema.sql is re-applied to "
        "production on every push to lessons/** and daily")


def test_every_column_the_design_fixes_is_declared():
    body = _table_sql()
    for column in DIGEST_COLUMNS:
        assert re.search(rf"^\s*{column}\s", body, re.MULTILINE), (
            f"digest_questions.{column} is part of the agreed storage shape but is not declared")


def test_the_dedup_hash_is_the_key_and_is_unique_not_nullable():
    """One row per question. `dedup_hash` replaces the `issue_number` that a digest cannot give."""
    body = _table_sql()
    assert re.search(r"dedup_hash\s+TEXT\s+UNIQUE\s+NOT\s+NULL", body, re.IGNORECASE), (
        "digest_questions is keyed by dedup_hash; it must be UNIQUE NOT NULL so a re-submission "
        "updates the row instead of adding a second one")
    assert not re.search(r"issue_number", body), (
        "the digest table deliberately has no issue_number — that column is what forces one row "
        "per issue in `questions`, and a digest holds N questions")


def test_the_two_indexes_a_reader_needs_exist():
    sql = _schema()
    assert "idx_digest_questions_status" in sql, (
        "the answer sync and the digest population both read `WHERE status = 'pending'`")
    assert "idx_digest_questions_digest" in sql, (
        "`me_inbox` and a digest re-render read rows by the week's issue")


def test_no_alter_or_drop_targets_the_table():
    """A table rebuild here would be a data-loss window on every apply, not a migration."""
    sql = _schema()
    for verb in ("ALTER TABLE", "DROP TABLE"):
        for match in re.finditer(rf"{verb}\s+(IF EXISTS\s+)?(\w+)", sql, re.IGNORECASE):
            target = match.group(2)
            assert target != "digest_questions", (
                f"{verb} digest_questions found — schema.sql is applied repeatedly to production, "
                "so this is not a migration path (#6390 stage 2 design comment)")
    # And no column of this table may be altered under any other name either: an ALTER on the
    # sibling `questions` table to make `issue_number` nullable is the other way this shape gets
    # "simplified", and it has the same idempotency problem.
    assert not re.search(r"ALTER\s+TABLE\s+questions\b", sql, re.IGNORECASE), (
        "`questions.issue_number` is UNIQUE NOT NULL on purpose; a digest question lives in "
        "digest_questions, and relaxing the column needs a migration mechanism this repo lacks")


def test_the_worker_writes_only_declared_columns():
    """The submit path's INSERT and the reader's SELECT name the columns this file declares."""
    worker = WORKER.read_text(encoding="utf-8")
    insert = re.search(r"INSERT INTO digest_questions\s*\((.*?)\)", worker, re.DOTALL)
    assert insert, "the worker no longer inserts into digest_questions — did the digest path go?"
    for column in (c.strip() for c in insert.group(1).split(",")):
        assert column in DIGEST_COLUMNS, f"digest_questions.{column} is written but not declared"
    read = re.search(r"FROM digest_questions WHERE dedup_hash", worker)
    assert read, "me_inbox's q-<dedup8> lookup must read the digest table"
    for column in ("digest_issue", "dedup_hash", "status", "answer", "issue_url", "answered_at"):
        assert column in DIGEST_COLUMNS, f"{column} is read but not declared"
