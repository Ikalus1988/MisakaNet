#!/usr/bin/env python3
"""`answer_acceptances` is the quarantine table for #6686 B.

The file is re-applied to production on every lessons push and daily by `sync-d1.yml`, so the
first assertion is not stylistic: a table created without `IF NOT EXISTS`, or altered here, fails
the second apply and takes the D1 sync job down with it. The columns are pinned because the script
and the schema are edited in different files and nothing else stops a SQL parameter from naming a
column that does not exist until the first write.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "workers" / "d1" / "schema.sql"

COLUMNS = (
    "id", "surface", "question_key", "issue_number", "dedup_hash", "comment_id", "comment_url",
    "author_login", "author_id", "author_association", "answer_created_at", "answered_at",
    "accepted_at", "promotion_path", "observation_until", "policy_version", "rules_json",
    "structure_json", "body_sha256", "answer_snapshot", "confirmation_points",
    "confirmations_json", "reporters_json", "evidence_urls_json", "negative_reports_json",
    "status", "promoted_at", "revoked_at", "revoked_reason", "last_checked_at", "created",
    "updated",
)


def _schema() -> str:
    return SCHEMA.read_text(encoding="utf-8")


def _table_sql() -> str:
    match = re.search(
        r"CREATE TABLE IF NOT EXISTS answer_acceptances\s*\((.*?)\n\);",
        _schema(), re.DOTALL)
    assert match, "workers/d1/schema.sql must declare answer_acceptances (#6686 B)"
    return match.group(1)


def test_the_table_is_created_with_if_not_exists():
    assert re.search(r"CREATE TABLE IF NOT EXISTS answer_acceptances\b", _schema())


def test_every_column_the_design_fixes_is_declared():
    body = _table_sql()
    for column in COLUMNS:
        assert re.search(rf"^\s*{column}\s", body, re.MULTILINE), (
            f"answer_acceptances.{column} is part of the agreed storage shape but is not declared")


def test_comment_id_is_the_idempotency_key():
    body = _table_sql()
    assert re.search(r"comment_id\s+INTEGER\s+NOT\s+NULL\s+UNIQUE", body, re.IGNORECASE), (
        "comment_id must be UNIQUE: a retried event must update one row, not add a second")


def test_only_one_promoted_candidate_per_question():
    sql = _schema()
    assert "idx_answer_acceptances_promoted_question" in sql, (
        "the partial unique index is what keeps one promoted candidate per question")
    assert re.search(
        r"CREATE UNIQUE INDEX IF NOT EXISTS idx_answer_acceptances_promoted_question\s+"
        r"ON answer_acceptances\(surface, question_key\)\s+"
        r"WHERE status = 'promoted'", sql), (
        "only promoted rows are unique: a weak first quarantine must not block a real answer")
    assert "WHERE status IN ('quarantined','promoted')" not in sql, (
        "quarantined must be allowed to accumulate; PR2 chooses the best candidate")


def test_the_status_machine_is_the_only_three_states():
    body = _table_sql()
    assert re.search(
        r"CHECK \(status IN \('quarantined','promoted','revoked'\)\)", body), (
        "the state machine is quarantined -> promoted -> revoked; "
        "another value needs a design change")


def test_no_alter_or_drop_targets_the_table():
    sql = _schema()
    for verb in ("ALTER TABLE", "DROP TABLE"):
        for match in re.finditer(rf"{verb}\s+(IF EXISTS\s+)?(\w+)", sql, re.IGNORECASE):
            assert match.group(2) != "answer_acceptances", (
                f"{verb} answer_acceptances found — schema.sql is applied repeatedly to production")
