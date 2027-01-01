#!/usr/bin/env python3
"""Isolated revision + audit data model (stage 2 prerequisite 4, decision 2026-12-27).

``docs/maintainer/decision-2026-12-27-d1-sole-source.md`` forbids enabling the production D1
write/review API before the owner decides review auth and surface, but asks for the data model up
front: append-only revision/audit tables, approval bound to a candidate revision + full-field
digest, stale approvals refused, retries idempotent, and every publish recording
``lesson_id + revision/digest + reviewer + time + decision``.

Everything here runs against an in-memory SQLite database replaying ``workers/d1/schema.sql`` — the
same file ``sync-d1.yml`` applies — with synthetic fixture text only (no production access, no
network, no corpus). The model lives in ``scripts/d1_revisions.py``.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import sqlite3
from pathlib import Path

import pytest

from scripts import d1_revisions as rev
from scripts import sync_lessons_to_d1 as sync
from scripts import verify_source_roundtrip as vsr

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "workers" / "d1" / "schema.sql"
MODULE = REPO / "scripts" / "d1_revisions.py"

LESSON_PATH = "lessons/core/fixture-revision-lesson.md"
LESSON_ID = "fixture-revision-lesson"
LESSON_TEXT = (
    "---\n"
    '{"title": "Fixture revision lesson", "domain": "devops", "tags": ["d1", "fixture"], '
    '"summary": "A fixture lesson for the isolated revision model."}\n'
    "---\n\n"
    "## Problem\n\n"
    "A candidate lesson was approved while a newer revision of the same file already existed.\n\n"
    "## Root Cause\n\n"
    "The approval was not bound to the revision digest or to the newest candidate.\n\n"
    "## Solution\n\n"
    "Bind every decision to the revision digest and refuse approvals of stale revisions.\n\n"
    "## Verification\n\n"
    "Ran the fixture suite and the stale approval is refused with `stale_revision`.\n"
)

T0 = "2026-12-29T01:00:00Z"
T1 = "2026-12-29T01:10:00Z"
T2 = "2026-12-29T01:20:00Z"

NEW_TABLES = ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log")


@pytest.fixture()
def conn():
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    try:
        yield con
    finally:
        con.close()


def _count(conn, table: str) -> int:
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _rows(conn, sql: str, params: tuple = ()) -> list[dict]:
    cur = conn.execute(sql, params)
    columns = [d[0] for d in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


def _table_sql(table: str) -> str:
    match = re.search(
        rf"CREATE TABLE IF NOT EXISTS {table}\s*\((.*?)\n\);",
        SCHEMA.read_text(encoding="utf-8"), re.DOTALL)
    assert match, f"workers/d1/schema.sql must declare {table}"
    return match.group(1)


class TestSchemaShape:
    """The three tables are create-only and carry the columns the model writes."""

    def test_the_three_tables_are_created_with_if_not_exists(self):
        sql = SCHEMA.read_text(encoding="utf-8")
        for table in NEW_TABLES:
            assert re.search(rf"CREATE TABLE IF NOT EXISTS {table}\s*\(", sql), (
                f"{table} must be create-only: schema.sql is replayed on every sync-d1 run")

    def test_no_alter_or_drop_targets_the_new_tables(self):
        sql = SCHEMA.read_text(encoding="utf-8")
        for verb in ("ALTER TABLE", "DROP TABLE"):
            for match in re.finditer(rf"{verb}\s+(IF EXISTS\s+)?(\w+)", sql, re.IGNORECASE):
                assert match.group(2) not in NEW_TABLES, (
                    f"{verb} {match.group(2)} found — schema.sql is replayed on production")

    def test_lesson_revisions_columns(self):
        body = _table_sql("lesson_revisions")
        for column in (
            "revision_id", "lesson_path", "lesson_id", "content_full", "frontmatter_raw",
            "has_frontmatter", "source_sha256", "digest", "projection_json", "submitted_by",
            "submitted_at",
        ):
            assert re.search(rf"^\s*{column}\s", body, re.MULTILINE), (
                f"lesson_revisions.{column} is part of the agreed storage shape")
        assert re.search(r"revision_id\s+TEXT\s+PRIMARY\s+KEY", body)
        sql = SCHEMA.read_text(encoding="utf-8")
        assert re.search(
            r"CREATE INDEX IF NOT EXISTS idx_lesson_revisions_lesson_submitted\s+"
            r"ON lesson_revisions\(lesson_id, submitted_at\)", sql), (
            "the revision history must be indexed by (lesson_id, submitted_at)")

    def test_lesson_revision_decisions_columns(self):
        body = _table_sql("lesson_revision_decisions")
        for column in (
            "decision_id", "revision_id", "lesson_id", "digest", "decision", "reviewer",
            "reason", "decided_at", "idempotency_key",
        ):
            assert re.search(rf"^\s*{column}\s", body, re.MULTILINE), (
                f"lesson_revision_decisions.{column} is part of the agreed storage shape")
        assert re.search(
            r"decision_id\s+INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", body, re.IGNORECASE)
        assert re.search(r"idempotency_key\s+TEXT\s+NOT\s+NULL\s+UNIQUE", body, re.IGNORECASE), (
            "idempotency_key must be UNIQUE: a retried review must resolve to one decision row")
        assert re.search(r"CHECK\s*\(\s*decision\s+IN\s*\(\s*'approve'\s*,\s*'reject'\s*\)\s*\)",
                         body), "decision is closed to approve/reject"
        assert re.search(r"^\s*digest\s+TEXT\s+NOT\s+NULL", body, re.MULTILINE), (
            "the approval must be bound to the digest it approved")
        sql = SCHEMA.read_text(encoding="utf-8")
        assert re.search(
            r"CREATE UNIQUE INDEX IF NOT EXISTS idx_lesson_revision_decisions_revision\s+"
            r"ON lesson_revision_decisions\(revision_id\)", sql), (
            "one revision must get at most one decision (unique index is the concurrent-write backstop)")

    def test_the_decision_unique_index_is_actually_enforced(self, conn):
        conn.execute(
            "INSERT INTO lesson_revision_decisions (revision_id, lesson_id, digest, decision, "
            "reviewer, reason, decided_at, idempotency_key) VALUES (?,?,?,?,?,?,?,?)",
            ("rev_dup", "x", "d", "approve", "bob", "", T0, "k-dup-1"))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO lesson_revision_decisions (revision_id, lesson_id, digest, decision, "
                "reviewer, reason, decided_at, idempotency_key) VALUES (?,?,?,?,?,?,?,?)",
                ("rev_dup", "x", "d", "reject", "carol", "", T1, "k-dup-2"))

    def test_the_production_migration_creates_the_unique_index(self):
        migration = REPO / "workers" / "d1" / "2027-01-02_lesson_revision_decisions_unique.sql"
        text = migration.read_text(encoding="utf-8")
        assert "DROP INDEX IF EXISTS idx_lesson_revision_decisions_revision" in text
        assert re.search(
            r"CREATE UNIQUE INDEX IF NOT EXISTS idx_lesson_revision_decisions_revision\s+"
            r"ON lesson_revision_decisions\(revision_id\)", text), (
            "a non-unique index with the same name already exists in production; "
            "CREATE UNIQUE IF NOT EXISTS must follow a DROP")

    def test_lesson_audit_log_columns(self):
        body = _table_sql("lesson_audit_log")
        for column in (
            "event_id", "at", "action", "lesson_id", "revision_id", "digest", "actor", "detail",
            "idempotency_key",
        ):
            assert re.search(rf"^\s*{column}\s", body, re.MULTILINE), (
                f"lesson_audit_log.{column} is part of the agreed storage shape")
        assert re.search(
            r"event_id\s+INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", body, re.IGNORECASE)
        assert re.search(r"idempotency_key\s+TEXT\s+UNIQUE", body, re.IGNORECASE)
        assert re.search(r"^\s*actor\s+TEXT\s+NOT\s+NULL", body, re.MULTILINE)

    def test_the_decision_check_rejects_unknown_values(self, conn):
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO lesson_revision_decisions (revision_id, lesson_id, digest, decision, "
                "reviewer, reason, decided_at, idempotency_key) VALUES (?,?,?,?,?,?,?,?)",
                ("rev_x", "x", "d", "maybe", "bob", "", T0, "k-check"),
            )

    def test_the_columns_constants_match_the_schema_and_the_sync_scripts(self):
        assert rev.SOURCE_COLUMNS == vsr.SOURCE_COLUMNS + ("archived_at",), (
            "lesson_source columns must stay aligned with verify_source_roundtrip")
        assert rev.LESSON_COLUMNS == (
            "id", "title", "domain", "status", "language", "tags", "path", "problem",
            "root_cause", "solution", "verification", "content_md", "frontmatter", "summary",
            "created", "updated", "checksum", "synced_at",
        ), "lessons columns must stay aligned with upsert_sql"


class TestCandidateAndDigest:
    def test_a_candidate_carries_the_source_split_and_the_projection(self):
        candidate = rev.build_candidate(LESSON_PATH, LESSON_TEXT)
        fm_raw, body, has_fm = sync.split_source(LESSON_TEXT)
        assert candidate["lesson_path"] == LESSON_PATH
        assert candidate["lesson_id"] == LESSON_ID
        assert candidate["source"] == {
            "path": LESSON_PATH,
            "id": LESSON_ID,
            "content_full": body,
            "frontmatter_raw": fm_raw,
            "has_frontmatter": 1 if has_fm else 0,
            "source_sha256": hashlib.sha256(LESSON_TEXT.encode("utf-8")).hexdigest(),
        }
        assert json.loads(candidate["projection_json"]) == candidate["projection"]
        assert candidate["revision_id"] == rev.revision_id_for(LESSON_ID, candidate["digest"])

    def test_the_revision_id_is_deterministic_and_content_addressed(self):
        first = rev.build_candidate(LESSON_PATH, LESSON_TEXT)
        again = rev.build_candidate(LESSON_PATH, LESSON_TEXT)
        assert first["revision_id"] == again["revision_id"]
        assert first["digest"] == again["digest"]
        changed = rev.build_candidate(LESSON_PATH, LESSON_TEXT + "\n")
        assert changed["digest"] != first["digest"]
        assert changed["revision_id"] != first["revision_id"]

    @pytest.mark.parametrize(
        "label,path,text",
        [
            ("body", LESSON_PATH, LESSON_TEXT.replace("refused with", "refused loudly with")),
            ("frontmatter_raw", LESSON_PATH,
             LESSON_TEXT.replace('"Fixture revision lesson"', '"Fixture revision lesson v2"')),
            ("has_frontmatter", LESSON_PATH,
             LESSON_TEXT.split("---\n", 2)[2].lstrip("\n")),
            ("path", "lessons/contrib/other-dir/fixture-revision-lesson.md", LESSON_TEXT),
        ],
    )
    def test_every_field_change_flips_the_digest(self, label, path, text):
        base = rev.build_candidate(LESSON_PATH, LESSON_TEXT)
        other = rev.build_candidate(path, text)
        assert other["digest"] != base["digest"], f"changing {label} must flip the digest"

    def test_a_projection_field_change_alone_flips_the_digest(self):
        candidate = rev.build_candidate(LESSON_PATH, LESSON_TEXT)
        source = candidate["source"]
        projection = dict(candidate["projection"])
        base = rev.content_digest(source, projection)
        assert base == candidate["digest"]
        for field in ("title", "tags", "content_md", "problem", "frontmatter", "checksum", "path"):
            tweaked = dict(projection)
            tweaked[field] = f"{projection[field]} (tweaked)"
            assert rev.content_digest(source, tweaked) != base, (
                f"changing projection field {field} must flip the digest")

    def test_every_source_field_change_alone_flips_the_digest(self):
        candidate = rev.build_candidate(LESSON_PATH, LESSON_TEXT)
        source = candidate["source"]
        projection = candidate["projection"]
        base = rev.content_digest(source, projection)
        for field, value in (
            ("path", "lessons/core/other.md"),
            ("id", "other"),
            ("content_full", source["content_full"] + "\nmore"),
            ("frontmatter_raw", source["frontmatter_raw"] + " "),
            ("has_frontmatter", 0),
            ("source_sha256", "0" * 64),
        ):
            tweaked = dict(source)
            tweaked[field] = value
            assert rev.content_digest(tweaked, projection) != base, (
                f"changing source field {field} must flip the digest")

    def test_empty_text_is_refused(self):
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.build_candidate(LESSON_PATH, "   \n")
        assert excinfo.value.code == rev.EMPTY_CONTENT


class TestSubmit:
    def test_submitting_a_candidate_writes_one_revision_and_one_audit_event(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        assert submitted["deduplicated"] is False
        assert submitted["lesson_path"] == LESSON_PATH
        assert submitted["lesson_id"] == LESSON_ID
        assert submitted["submitted_by"] == "alice"
        assert submitted["submitted_at"] == T0
        assert _count(conn, "lesson_revisions") == 1
        audits = _rows(conn, "SELECT * FROM lesson_audit_log ORDER BY event_id")
        assert [a["action"] for a in audits] == ["revision_submitted"]
        assert audits[0]["lesson_id"] == LESSON_ID
        assert audits[0]["revision_id"] == submitted["revision_id"]
        assert audits[0]["digest"] == submitted["digest"]
        assert audits[0]["actor"] == "alice"
        assert audits[0]["at"] == T0
        assert audits[0]["idempotency_key"] == f"submit:{submitted['revision_id']}"

    def test_resubmitting_the_same_candidate_is_idempotent_and_silent(self, conn):
        first = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        second = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T1)
        assert second["deduplicated"] is True
        assert second["revision_id"] == first["revision_id"]
        assert second["digest"] == first["digest"]
        assert second["submitted_at"] == T0, "the stored revision must not be rewritten"
        assert _count(conn, "lesson_revisions") == 1
        assert _count(conn, "lesson_audit_log") == 1, "no second audit event on a dedup submit"

    def test_submit_never_touches_lessons_or_lesson_source(self, conn):
        rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        assert _count(conn, "lessons") == 0
        assert _count(conn, "lesson_source") == 0
        assert _count(conn, "lesson_revision_decisions") == 0


class TestApprovePublish:
    def test_approval_publishes_the_parse_lesson_projection(self, conn, tmp_path, monkeypatch):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        result = rev.approve_revision(
            conn, submitted["revision_id"], "reviewer-bob", submitted["digest"], "approve-key-1",
            reason="looks right", now=T1)
        assert result["decision"] == "approve"
        assert result["published"] is True
        assert result["idempotent"] is False
        assert result["reviewer"] == "reviewer-bob"
        assert result["decided_at"] == T1
        assert result["digest"] == submitted["digest"]

        # The projection row must equal what parse_lesson derives for the same text, field by field.
        monkeypatch.setattr(sync, "REPO", tmp_path)
        lesson_file = tmp_path / LESSON_PATH
        lesson_file.parent.mkdir(parents=True)
        lesson_file.write_text(LESSON_TEXT, encoding="utf-8")
        expected = sync.parse_lesson(lesson_file)
        assert expected is not None
        assert set(expected) == set(rev.LESSON_COLUMNS) - {"synced_at"}
        rows = _rows(conn, "SELECT * FROM lessons WHERE id = ?", (LESSON_ID,))
        assert len(rows) == 1
        published = rows[0]
        for column, value in expected.items():
            assert published[column] == value, f"lessons.{column} drifted from parse_lesson"
        assert published["synced_at"] == T1
        assert published["path"] == LESSON_PATH

    def test_approval_publishes_a_byte_exact_roundtrippable_source_row(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        rev.approve_revision(
            conn, submitted["revision_id"], "reviewer-bob", submitted["digest"], "approve-key-1",
            now=T1)
        rows = _rows(conn, "SELECT * FROM lesson_source WHERE path = ?", (LESSON_PATH,))
        assert len(rows) == 1
        source = rows[0]
        assert source["id"] == LESSON_ID
        assert source["archived_at"] == T1
        assert source["source_sha256"] == hashlib.sha256(LESSON_TEXT.encode("utf-8")).hexdigest()
        assert vsr.reconstruct(source) == LESSON_TEXT, (
            "lesson_source must rebuild the candidate text byte-for-byte")
        report = vsr.verify_selfcontained({LESSON_PATH: source})
        assert report["summary"]["verified"] == 1
        assert report["summary"]["blocking"] == 0
        assert report["blocking_paths"] == []

    def test_approval_records_decision_and_audit_rows(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        rid = submitted["revision_id"]
        rev.approve_revision(
            conn, rid, "reviewer-bob", submitted["digest"], "approve-key-1",
            reason="matches the decision doc", now=T1)

        decisions = _rows(conn, "SELECT * FROM lesson_revision_decisions")
        assert len(decisions) == 1
        decision = decisions[0]
        assert decision["revision_id"] == rid
        assert decision["lesson_id"] == LESSON_ID
        assert decision["digest"] == submitted["digest"]
        assert decision["decision"] == "approve"
        assert decision["reviewer"] == "reviewer-bob"
        assert decision["reason"] == "matches the decision doc"
        assert decision["decided_at"] == T1
        assert decision["idempotency_key"] == "approve-key-1"

        audits = _rows(conn, "SELECT * FROM lesson_audit_log ORDER BY event_id")
        assert [a["action"] for a in audits] == [
            "revision_submitted", "revision_approved", "lesson_published"]
        by_action = {a["action"]: a for a in audits}
        approved = by_action["revision_approved"]
        assert approved["lesson_id"] == LESSON_ID
        assert approved["revision_id"] == rid
        assert approved["digest"] == submitted["digest"]
        assert approved["actor"] == "reviewer-bob"
        assert approved["at"] == T1
        detail = json.loads(approved["detail"])
        assert detail["decision"] == "approve"
        assert detail["decision_id"] == decision["decision_id"]
        published = by_action["lesson_published"]
        assert published["lesson_id"] == LESSON_ID
        assert published["revision_id"] == rid
        assert published["digest"] == submitted["digest"]
        assert published["actor"] == "reviewer-bob"
        assert published["at"] == T1
        assert published["idempotency_key"] == f"publish:{rid}"
        assert json.loads(published["detail"])["source_sha256"] == submitted["source_sha256"]

    def test_republishing_a_newer_revision_updates_the_same_rows(self, conn):
        first = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        rev.approve_revision(conn, first["revision_id"], "bob", first["digest"], "k-1", now=T1)
        newer_text = LESSON_TEXT + "\n## Notes\n\nThe newer candidate.\n"
        newer = rev.submit_revision(conn, LESSON_PATH, newer_text, "alice", now=T2)
        rev.approve_revision(conn, newer["revision_id"], "bob", newer["digest"], "k-2",
                             now="2026-12-29T01:30:00Z")
        assert _count(conn, "lessons") == 1, "lessons is keyed by id, the projection is replaced"
        assert _count(conn, "lesson_source") == 1, "lesson_source is keyed by path"
        source = _rows(conn, "SELECT * FROM lesson_source WHERE path = ?", (LESSON_PATH,))[0]
        assert vsr.reconstruct(source) == newer_text
        lesson = _rows(conn, "SELECT * FROM lessons WHERE id = ?", (LESSON_ID,))[0]
        assert lesson["content_md"] == sync.split_source(newer_text)[1].strip()
        assert lesson["synced_at"] == "2026-12-29T01:30:00Z"
        assert _count(conn, "lesson_revisions") == 2
        assert _count(conn, "lesson_revision_decisions") == 2


class TestGuards:
    def test_unknown_revision_is_refused(self, conn):
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.approve_revision(conn, "rev_does_not_exist", "bob", "d" * 64, "k-unknown", now=T1)
        assert excinfo.value.code == rev.UNKNOWN_REVISION
        assert _count(conn, "lesson_revision_decisions") == 0
        assert _count(conn, "lessons") == 0

    def test_a_mismatched_expected_digest_is_refused(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.approve_revision(
                conn, submitted["revision_id"], "bob", "0" * 64, "k-mismatch", now=T1)
        assert excinfo.value.code == rev.DIGEST_MISMATCH
        assert _count(conn, "lesson_revision_decisions") == 0
        assert _count(conn, "lessons") == 0
        assert _count(conn, "lesson_source") == 0
        assert _count(conn, "lesson_audit_log") == 1

    def test_a_mismatched_digest_is_refused_on_reject_too(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.reject_revision(
                conn, submitted["revision_id"], "bob", "0" * 64, "k-mismatch", now=T1)
        assert excinfo.value.code == rev.DIGEST_MISMATCH
        assert _count(conn, "lesson_revision_decisions") == 0

    def test_approving_an_older_revision_after_a_newer_candidate_is_refused(self, conn):
        older = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        newer_text = LESSON_TEXT + "\n## Notes\n\nA newer candidate arrived.\n"
        newer = rev.submit_revision(conn, LESSON_PATH, newer_text, "alice", now=T1)
        assert newer["revision_id"] != older["revision_id"]
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.approve_revision(
                conn, older["revision_id"], "bob", older["digest"], "k-stale", now=T2)
        assert excinfo.value.code == rev.STALE_REVISION
        assert _count(conn, "lesson_revision_decisions") == 0
        assert _count(conn, "lessons") == 0
        assert _count(conn, "lesson_source") == 0
        assert _count(conn, "lesson_audit_log") == 2, "only the two submit events"
        # The newer candidate is still approvable.
        result = rev.approve_revision(
            conn, newer["revision_id"], "bob", newer["digest"], "k-fresh", now=T2)
        assert result["published"] is True

    def test_a_newer_candidate_at_another_path_does_not_make_this_one_stale(self, conn):
        first = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        other_path = "lessons/contrib/fixture-revision-lesson.md"
        rev.submit_revision(conn, other_path, LESSON_TEXT, "alice", now=T1)
        result = rev.approve_revision(
            conn, first["revision_id"], "bob", first["digest"], "k-other-path", now=T2)
        assert result["published"] is True

    def test_publish_refuses_to_overwrite_a_different_lesson_with_the_same_id(self, conn):
        conn.execute(
            "INSERT INTO lessons (id, path, title, content_md) VALUES (?, ?, ?, ?)",
            (LESSON_ID, "lessons/core/" + LESSON_ID + ".md", "Existing lesson", "existing"))
        conn.commit()
        submitted = rev.submit_revision(conn, LESSON_PATH.replace("core", "contrib"),
                                        LESSON_TEXT, "alice", now=T0)
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.approve_revision(conn, submitted["revision_id"], "bob", submitted["digest"],
                                 "k-collide", now=T1)
        assert excinfo.value.code == rev.LESSON_ID_CONFLICT
        assert _count(conn, "lessons") == 1
        existing = _rows(conn, "SELECT path, title FROM lessons WHERE id = ?", (LESSON_ID,))[0]
        assert existing["path"].startswith("lessons/core/"), "the existing lesson must be untouched"
        assert _count(conn, "lesson_revision_decisions") == 0, "a refused publish records no decision"

    def test_missing_idempotency_key_is_refused(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.approve_revision(conn, submitted["revision_id"], "bob", submitted["digest"], "",
                                 now=T1)
        assert excinfo.value.code == rev.MISSING_IDEMPOTENCY_KEY
        assert _count(conn, "lesson_revision_decisions") == 0

    def test_reusing_an_idempotency_key_for_another_revision_is_refused(self, conn):
        first = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        rev.approve_revision(conn, first["revision_id"], "bob", first["digest"], "shared-key",
                             now=T1)
        second = rev.submit_revision(
            conn, LESSON_PATH, LESSON_TEXT + "\n## Notes\n\nsecond\n", "alice", now=T2)
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.approve_revision(
                conn, second["revision_id"], "bob", second["digest"], "shared-key", now=T2)
        assert excinfo.value.code == rev.IDEMPOTENCY_KEY_CONFLICT
        assert _count(conn, "lesson_revision_decisions") == 1


class TestIdempotency:
    def test_retrying_with_the_same_key_returns_the_recorded_decision(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        first = rev.approve_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "approve-key-1", now=T1)
        snapshot = {
            table: _count(conn, table)
            for table in ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log",
                          "lessons", "lesson_source")
        }
        retry = rev.approve_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "approve-key-1",
            reason="ignored on replay", now=T2)
        assert retry["idempotent"] is True
        assert retry["decision_id"] == first["decision_id"]
        assert retry["decided_at"] == first["decided_at"], "the retry must not re-stamp the time"
        assert retry["reason"] == first["reason"]
        assert retry["decision"] == "approve"
        assert retry["published"] is True
        assert {table: _count(conn, table)
                for table in snapshot} == snapshot, "no row was added by the retry"

    def test_reapproving_an_approved_revision_with_a_new_key_adds_no_rows(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        first = rev.approve_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "approve-key-1", now=T1)
        snapshot = {
            table: _count(conn, table)
            for table in ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log",
                          "lessons", "lesson_source")
        }
        again = rev.approve_revision(
            conn, submitted["revision_id"], "carol", submitted["digest"], "approve-key-2", now=T2)
        assert again["idempotent"] is True
        assert again["decision_id"] == first["decision_id"]
        assert again["reviewer"] == "bob", "the recorded decision stands"
        assert {table: _count(conn, table) for table in snapshot} == snapshot
        assert _count(conn, "lesson_audit_log") == 3


class TestReject:
    def test_reject_records_the_decision_without_publishing(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        result = rev.reject_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "reject-key-1",
            reason="duplicate of an existing lesson", now=T1)
        assert result["decision"] == "reject"
        assert result["published"] is False
        assert result["idempotent"] is False
        assert _count(conn, "lessons") == 0
        assert _count(conn, "lesson_source") == 0
        decisions = _rows(conn, "SELECT * FROM lesson_revision_decisions")
        assert len(decisions) == 1
        assert decisions[0]["decision"] == "reject"
        assert decisions[0]["reviewer"] == "bob"
        assert decisions[0]["reason"] == "duplicate of an existing lesson"
        audits = _rows(conn, "SELECT * FROM lesson_audit_log ORDER BY event_id")
        assert [a["action"] for a in audits] == ["revision_submitted", "revision_rejected"]
        rejected = audits[-1]
        assert rejected["lesson_id"] == LESSON_ID
        assert rejected["revision_id"] == submitted["revision_id"]
        assert rejected["digest"] == submitted["digest"]
        assert rejected["actor"] == "bob"
        assert rejected["at"] == T1
        assert json.loads(rejected["detail"])["decision"] == "reject"

    def test_a_rejected_revision_cannot_be_approved(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        rev.reject_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "reject-key-1", now=T1)
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.approve_revision(
                conn, submitted["revision_id"], "carol", submitted["digest"], "approve-key-1",
                now=T2)
        assert excinfo.value.code == rev.ALREADY_REJECTED
        assert _count(conn, "lessons") == 0
        assert _count(conn, "lesson_source") == 0
        assert _count(conn, "lesson_revision_decisions") == 1
        assert _count(conn, "lesson_audit_log") == 2

    def test_retrying_reject_with_the_same_key_is_idempotent(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        first = rev.reject_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "reject-key-1", now=T1)
        again = rev.reject_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "reject-key-1", now=T2)
        assert again["idempotent"] is True
        assert again["decision_id"] == first["decision_id"]
        assert _count(conn, "lesson_revision_decisions") == 1
        assert _count(conn, "lesson_audit_log") == 2

    def test_an_approved_revision_cannot_be_rejected(self, conn):
        submitted = rev.submit_revision(conn, LESSON_PATH, LESSON_TEXT, "alice", now=T0)
        rev.approve_revision(
            conn, submitted["revision_id"], "bob", submitted["digest"], "approve-key-1", now=T1)
        with pytest.raises(rev.RevisionError) as excinfo:
            rev.reject_revision(
                conn, submitted["revision_id"], "carol", submitted["digest"], "reject-key-1",
                now=T2)
        assert excinfo.value.code == rev.ALREADY_APPROVED
        assert _count(conn, "lesson_revision_decisions") == 1
        assert _count(conn, "lessons") == 1


class TestModuleIsolation:
    """Static guarantees: append-only on the new tables and no production/network writers."""

    def test_the_module_only_inserts_into_the_new_tables(self):
        source = MODULE.read_text(encoding="utf-8")
        upper = source.upper()
        assert "INSERT OR REPLACE" not in upper, "no replace-as-upsert anywhere in the model"
        assert "REPLACE INTO" not in upper
        for table in NEW_TABLES:
            assert f"INSERT INTO {table}" in source, f"the model must write {table} via INSERT"
            for pattern in (
                rf"\bUPDATE\s+{table}\b",
                rf"\bDELETE\s+FROM\s+{table}\b",
                rf"\bDROP\s+TABLE\s+(IF\s+EXISTS\s+)?{table}\b",
                rf"\bALTER\s+TABLE\s+{table}\b",
            ):
                assert not re.search(pattern, source, re.IGNORECASE), (
                    f"{pattern!r} found — the new tables are append-only")
        assert len(re.findall(r"ON\s+CONFLICT", source)) == 2, (
            "the only ON CONFLICT clauses are the existing lessons/lesson_source upserts; "
            "the new tables are plain INSERTs")
        assert "ON CONFLICT(id) DO UPDATE SET" in source
        assert "ON CONFLICT(path) DO UPDATE SET" in source

    def test_the_module_imports_no_network_or_wrangler_client(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        allowed = {"__future__", "contextlib", "hashlib", "json", "sys", "datetime", "pathlib",
                   "scripts"}
        assert imported <= allowed, (
            f"the isolated model may only use the standard library and the sync projection: "
            f"{sorted(imported - allowed)}")
        assert imported & {"urllib", "http", "requests", "subprocess", "socket"} == set()

    def test_the_schema_block_says_append_only_and_not_enabled_in_production(self):
        sql = SCHEMA.read_text(encoding="utf-8")
        marker = sql.index("CREATE TABLE IF NOT EXISTS lesson_revisions")
        block = sql[max(0, marker - 3000):marker]
        assert "Append-only" in block
        assert "not enabled" in block
        assert "decision-2026-12-27-d1-sole-source.md" in block
        assert "Create-only" in block or "create-only" in block
