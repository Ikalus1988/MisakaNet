#!/usr/bin/env python3
"""Isolated stage-2 end-to-end: submit -> review -> publish -> read -> roundtrip -> backup manifest.

Runs entirely against a temporary SQLite database created from ``workers/d1/schema.sql`` (the same
schema ``sync-d1`` applies) with synthetic fixture text. No network, no wrangler, no production
database: the point is to prove the chain the stage-2 prerequisite-7 asks for works as one flow,
and that the B3/B4 manifest now covers the append-only revision/audit tables (schema 2) while old
snapshots (``revisions: null`` / schema 1) still compare cleanly.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import d1_revisions as rev
from scripts import sync_lessons_to_d1 as sync
from scripts import verify_source_roundtrip as vsr

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "workers" / "d1" / "schema.sql"
MANIFEST_SCRIPT = REPO / "scripts" / "d1_backup_manifest.py"

LESSON_PATH = "lessons/core/fixture-stage2-e2e.md"
LESSON_ID = "fixture-stage2-e2e"
BASE_TEXT = (
    "---\n"
    '{"title": "Stage 2 baseline", "domain": "devops", "tags": ["stage2", "fixture"], '
    '"summary": "Baseline lesson for the isolated stage 2 e2e."}\n'
    "---\n\n"
    "## Problem\n\nBaseline problem.\n\n"
    "## Root Cause\n\nBaseline root cause.\n\n"
    "## Solution\n\nBaseline solution.\n\n"
    "## Verification\n\nBaseline verification.\n"
)
UPDATED_TEXT = BASE_TEXT.replace("Stage 2 baseline", "Stage 2 updated").replace(
    "Baseline problem.", "Updated problem after review.")

T0 = "2026-12-29T04:00:00Z"
T1 = "2026-12-29T04:10:00Z"


def _connect(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    con.commit()
    return con


def _rows(con: sqlite3.Connection, sql: str, params: tuple = ()) -> list[dict]:
    cur = con.execute(sql, params)
    columns = [d[0] for d in cur.description]
    return [dict(zip(columns, row)) for row in cur.fetchall()]


def _count(con: sqlite3.Connection, table: str) -> int:
    return con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _result_set(rows: list[dict] | None = None, *extra: list[dict]) -> str:
    results = [] if rows is None else rows
    payload = [{"success": True, "results": results}]
    payload.extend({"success": True, "results": r} for r in extra)
    return json.dumps(payload, ensure_ascii=False)


def _write_result_set(path: Path, rows: list[dict]) -> Path:
    path.write_text(_result_set(rows), encoding="utf-8")
    return path


def _seed_and_publish(tmp_path: Path, monkeypatch) -> dict:
    """Replay schema, seed one baseline lesson, submit + approve an updated revision."""
    db_path = tmp_path / "stage2.db"
    con = _connect(db_path)
    # Avoid shelling out to git for the lesson_sync_log row; the seed is a fixture.
    monkeypatch.setattr(sync, "git_head", lambda: "stage2-e2e-fixture")
    fm_raw, body, has_fm = sync.split_source(BASE_TEXT)
    baseline = sync.project_lesson(LESSON_PATH, BASE_TEXT)
    baseline_source = {
        "path": LESSON_PATH,
        "id": LESSON_ID,
        "content_full": body,
        "frontmatter_raw": fm_raw,
        "has_frontmatter": 1 if has_fm else 0,
        "source_sha256": _sha(BASE_TEXT),
    }
    con.executescript(sync.upsert_sql([baseline], [baseline_source]))
    con.commit()

    seeded_lesson = _rows(con, "SELECT * FROM lessons WHERE id = ?", (LESSON_ID,))[0]
    seeded_source = _rows(con, "SELECT * FROM lesson_source WHERE path = ?", (LESSON_PATH,))[0]

    submitted = rev.submit_revision(con, LESSON_PATH, UPDATED_TEXT, "alice", now=T0)
    con.commit()
    before_publish = {
        "lesson": _rows(con, "SELECT * FROM lessons WHERE id = ?", (LESSON_ID,))[0],
        "source": _rows(con, "SELECT * FROM lesson_source WHERE path = ?", (LESSON_PATH,))[0],
        "lessons_rows": _count(con, "lessons"),
        "source_rows": _count(con, "lesson_source"),
        "revisions_rows": _count(con, "lesson_revisions"),
        "decisions_rows": _count(con, "lesson_revision_decisions"),
        "audit_rows": _count(con, "lesson_audit_log"),
        "audit": _rows(con, "SELECT * FROM lesson_audit_log ORDER BY event_id"),
    }

    approved = rev.approve_revision(
        con, submitted["revision_id"], "reviewer-bob", submitted["digest"],
        "stage2-e2e-approve-1", reason="isolated stage 2 e2e", now=T1)
    con.commit()
    return {
        "con": con,
        "db_path": db_path,
        "baseline": baseline,
        "seeded_lesson": seeded_lesson,
        "seeded_source": seeded_source,
        "submitted": submitted,
        "before_publish": before_publish,
        "approved": approved,
    }


def test_isolated_stage2_submit_review_publish_read_roundtrip(tmp_path, monkeypatch):
    state = _seed_and_publish(tmp_path, monkeypatch)
    con = state["con"]
    baseline = state["baseline"]
    seeded_lesson = state["seeded_lesson"]
    seeded_source = state["seeded_source"]
    submitted = state["submitted"]
    before = state["before_publish"]
    approved = state["approved"]

    # 2. Baseline was seeded through the sync projection + upsert semantics.
    assert seeded_lesson["synced_at"], "baseline lessons.synced_at must be stamped"
    assert seeded_source["archived_at"], "baseline lesson_source.archived_at must be stamped"
    assert seeded_source["source_sha256"] == _sha(BASE_TEXT)
    assert vsr.reconstruct(seeded_source) == BASE_TEXT
    assert baseline["title"] == "Stage 2 baseline"

    # 3. Submission wrote only append-only revision/audit rows; the live projection is untouched.
    assert submitted["deduplicated"] is False
    assert before["lesson"] == seeded_lesson, "submit must not change the lessons projection"
    assert before["source"] == seeded_source, "submit must not change lesson_source"
    assert before["lessons_rows"] == 1 and before["source_rows"] == 1
    assert before["revisions_rows"] == 1
    assert before["decisions_rows"] == 0
    assert before["audit_rows"] == 1
    [submit_audit] = before["audit"]
    assert submit_audit["action"] == "revision_submitted"
    assert submit_audit["revision_id"] == submitted["revision_id"]
    assert submit_audit["digest"] == submitted["digest"]

    # Approval (bound to expected_digest) publishes the new projection + source row.
    assert approved["decision"] == "approve" and approved["published"] is True
    assert approved["idempotent"] is False
    expected_projection = sync.project_lesson(LESSON_PATH, UPDATED_TEXT)
    [published_lesson] = _rows(con, "SELECT * FROM lessons WHERE id = ?", (LESSON_ID,))
    for column, value in expected_projection.items():
        assert published_lesson[column] == value, f"lessons.{column} drifted from project_lesson"
    assert published_lesson["synced_at"] == T1
    assert published_lesson["title"] == "Stage 2 updated"
    assert published_lesson["checksum"] == sync.lesson_checksum(UPDATED_TEXT)
    assert published_lesson["checksum"] != seeded_lesson["checksum"]

    [published_source] = _rows(con, "SELECT * FROM lesson_source WHERE path = ?", (LESSON_PATH,))
    assert published_source["source_sha256"] == _sha(UPDATED_TEXT)
    assert published_source["source_sha256"] != seeded_source["source_sha256"]
    assert published_source["archived_at"] == T1
    assert vsr.reconstruct(published_source) == UPDATED_TEXT

    decisions = _rows(con, "SELECT * FROM lesson_revision_decisions ORDER BY decision_id")
    assert len(decisions) == 1
    assert decisions[0]["revision_id"] == submitted["revision_id"]
    assert decisions[0]["digest"] == submitted["digest"]
    assert decisions[0]["decision"] == "approve"
    assert decisions[0]["reviewer"] == "reviewer-bob"
    assert decisions[0]["idempotency_key"] == "stage2-e2e-approve-1"

    audits = _rows(con, "SELECT * FROM lesson_audit_log ORDER BY event_id")
    assert [a["action"] for a in audits] == [
        "revision_submitted", "revision_approved", "lesson_published"]
    assert _count(con, "lesson_revisions") == 1
    assert _count(con, "lesson_revision_decisions") == 1
    assert _count(con, "lesson_audit_log") == 3
    assert _count(con, "lessons") == 1 and _count(con, "lesson_source") == 1

    # A replay of the same approval changes nothing in the append-only tables.
    replay = rev.approve_revision(
        con, submitted["revision_id"], "reviewer-bob", submitted["digest"],
        "stage2-e2e-approve-1", now="2026-12-29T04:20:00Z")
    con.commit()
    assert replay["idempotent"] is True
    assert _count(con, "lesson_revisions") == 1
    assert _count(con, "lesson_revision_decisions") == 1
    assert _count(con, "lesson_audit_log") == 3

    # 4. Roundtrip verifier reads the published lesson_source row back from the SQLite file.
    con.close()
    sources = vsr.fetch_sqlite_sources(state["db_path"])
    assert sources is not None and set(sources) == {LESSON_PATH}
    row = sources[LESSON_PATH]
    reconstructed = vsr.reconstruct(row)
    assert reconstructed == UPDATED_TEXT
    assert hashlib.sha256(reconstructed.encode("utf-8")).hexdigest() == row["source_sha256"]
    assert row["source_sha256"] == _sha(UPDATED_TEXT)
    report = vsr.verify_selfcontained(sources)
    assert report["summary"]["verified"] == 1
    assert report["summary"]["blocking"] == 0
    assert report["blocking_paths"] == []


def _facts_from_db(con: sqlite3.Connection, out_dir: Path) -> dict[str, Path]:
    """Write the four wrangler-shaped result-set files for a database."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lessons = _rows(con, "SELECT COUNT(*) AS lessons, MAX(synced_at) AS max_synced_at FROM lessons")
    source_count = _rows(con, "SELECT COUNT(*) AS lesson_source_rows FROM lesson_source")
    source_rows = _rows(con, "SELECT path, source_sha256 FROM lesson_source ORDER BY path")
    revisions = _rows(
        con,
        "SELECT (SELECT COUNT(*) FROM lesson_revisions) AS lesson_revisions, "
        "(SELECT COUNT(*) FROM lesson_revision_decisions) AS lesson_revision_decisions, "
        "(SELECT COUNT(*) FROM lesson_audit_log) AS lesson_audit_log")
    return {
        "lessons": _write_result_set(out_dir / "lessons.json", lessons),
        "source_count": _write_result_set(out_dir / "source_count.json", source_count),
        "source_rows": _write_result_set(out_dir / "source_rows.json", source_rows),
        "revisions": _write_result_set(out_dir / "revision-counts.json", revisions),
    }


def _run_manifest(args: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(MANIFEST_SCRIPT)] + args,
        capture_output=True, text=True, encoding="utf-8", errors="replace")


def _build_args(dump: Path, schema: Path, facts: dict[str, Path], out: Path) -> list[str]:
    return [
        "build", "--date", "2026-12-29", "--source-commit", "deadbeef",
        "--created-at", "2026-12-29T05:00:00Z",
        "--schema", str(schema), "--dump", str(dump),
        "--lessons-json", str(facts["lessons"]),
        "--source-count-json", str(facts["source_count"]),
        "--source-rows-json", str(facts["source_rows"]),
        "--revisions-json", str(facts["revisions"]),
        "--out", str(out),
    ]


def _compare_args(manifest: Path, facts: dict[str, Path], revisions: Path | None = None) -> list[str]:
    args = [
        "compare", "--manifest", str(manifest),
        "--lessons-json", str(facts["lessons"]),
        "--source-count-json", str(facts["source_count"]),
        "--source-rows-json", str(facts["source_rows"]),
    ]
    if revisions is not None:
        args += ["--revisions-json", str(revisions)]
    return args


def _replay_into_fresh_scratch(source: sqlite3.Connection, scratch_path: Path) -> sqlite3.Connection:
    scratch = _connect(scratch_path)
    for table, columns in (
        ("lessons", rev.LESSON_COLUMNS),
        ("lesson_source", rev.SOURCE_COLUMNS),
        ("lesson_revisions", rev.REVISION_COLUMNS),
        ("lesson_revision_decisions", rev.DECISION_COLUMNS),
        ("lesson_audit_log", rev.AUDIT_COLUMNS),
    ):
        rows = source.execute(f"SELECT {', '.join(columns)} FROM {table}").fetchall()
        if rows:
            scratch.executemany(
                f"INSERT INTO {table} ({', '.join(columns)}) VALUES "
                f"({', '.join('?' for _ in columns)})",
                rows,
            )
    scratch.commit()
    return scratch


def test_manifest_schema2_covers_revision_audit_tables_and_restores_compare_clean(
        tmp_path, monkeypatch):
    state = _seed_and_publish(tmp_path, monkeypatch)
    con = state["con"]

    dump = tmp_path / "db.sql"
    dump.write_text("INSERT INTO lessons VALUES (1);\n", encoding="utf-8")
    facts = _facts_from_db(con, tmp_path / "live")
    manifest_path = tmp_path / "manifest.json"

    proc = _run_manifest(_build_args(dump, SCHEMA, facts, manifest_path))
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(proc.stdout)
    assert manifest == json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["schema"] == 2
    assert manifest["revisions"] == {
        "lesson_revisions": 1,
        "lesson_revision_decisions": 1,
        "lesson_audit_log": 3,
    }
    assert manifest["corpus"]["lessons"] == 1
    assert manifest["corpus"]["max_synced_at"] == T1
    assert manifest["corpus"]["lesson_source_rows"] == 1
    assert manifest["corpus"]["source_digest"] == hashlib.sha256(
        f"{LESSON_PATH}\t{_sha(UPDATED_TEXT)}".encode("utf-8")).hexdigest()

    # Restore the same rows into a clean scratch database (schema.sql + replay).
    scratch = _replay_into_fresh_scratch(con, tmp_path / "scratch.db")
    assert _count(scratch, "lessons") == 1
    assert _count(scratch, "lesson_source") == 1
    assert _count(scratch, "lesson_revisions") == 1
    assert _count(scratch, "lesson_revision_decisions") == 1
    assert _count(scratch, "lesson_audit_log") == 3
    restored_facts = _facts_from_db(scratch, tmp_path / "restored")

    proc = _run_manifest(_compare_args(manifest_path, restored_facts, restored_facts["revisions"]))
    assert proc.returncode == 0, proc.stderr
    assert "revision tables absent" not in proc.stdout

    # Any revision/audit count drift is a manifest mismatch (exit 1, not a tool failure).
    drifted = json.loads(restored_facts["revisions"].read_text(encoding="utf-8"))
    drifted[0] = dict(drifted[0])
    drifted[0]["results"] = [dict(drifted[0]["results"][0], lesson_audit_log=4)]
    drifted_path = tmp_path / "revision-counts-drifted.json"
    drifted_path.write_text(json.dumps(drifted), encoding="utf-8")
    proc = _run_manifest(_compare_args(manifest_path, restored_facts, drifted_path))
    assert proc.returncode == 1
    assert "::error::restored corpus differs from manifest: revisions.lesson_audit_log" in proc.stderr

    # A schema-2 manifest declaring `revisions: null` (snapshot before the tables existed) skips
    # the revision comparison even when scratch has counts.
    old = dict(manifest)
    old["revisions"] = None
    old_path = tmp_path / "manifest-old-null.json"
    old_path.write_text(json.dumps(old), encoding="utf-8")
    wrong_counts = _write_result_set(tmp_path / "revision-counts-wrong.json", [{
        "lesson_revisions": 0, "lesson_revision_decisions": 0, "lesson_audit_log": 0}])
    proc = _run_manifest(_compare_args(old_path, restored_facts, wrong_counts))
    assert proc.returncode == 0, proc.stderr
    assert "revision tables absent in this snapshot — skipped" in proc.stdout

    # A schema-1 manifest (no revisions key at all) skips just the same.
    schema1 = dict(manifest)
    schema1["schema"] = 1
    schema1.pop("revisions")
    schema1_path = tmp_path / "manifest-schema1.json"
    schema1_path.write_text(json.dumps(schema1), encoding="utf-8")
    proc = _run_manifest(_compare_args(schema1_path, restored_facts))
    assert proc.returncode == 0, proc.stderr
    assert "revision tables absent in this snapshot — skipped" in proc.stdout

    # A manifest that carries revision counts requires --revisions-json (exit 2, could not run).
    proc = _run_manifest(_compare_args(manifest_path, restored_facts))
    assert proc.returncode == 2 and "--revisions-json is required" in proc.stderr

    scratch.close()
    con.close()


def _valid_build_artifacts(tmp_path: Path) -> dict[str, object]:
    dump = tmp_path / "dump.sql"
    dump.write_text("INSERT INTO lessons VALUES (1);\n", encoding="utf-8")
    schema = tmp_path / "schema.sql"
    schema.write_text(SCHEMA.read_text(encoding="utf-8"), encoding="utf-8")
    facts = {
        "lessons": _write_result_set(tmp_path / "lessons.json", [{
            "lessons": 1, "max_synced_at": "2026-12-29 04:10:00"}]),
        "source_count": _write_result_set(tmp_path / "source_count.json", [{
            "lesson_source_rows": 1}]),
        "source_rows": _write_result_set(tmp_path / "source_rows.json", [{
            "path": LESSON_PATH, "source_sha256": "aa"}]),
    }
    return {"dump": dump, "schema": schema, "facts": facts}


@pytest.mark.parametrize(
    "label,payload",
    [
        ("multi-row", _result_set([
            {"lesson_revisions": 1, "lesson_revision_decisions": 1, "lesson_audit_log": 3},
            {"lesson_revisions": 2, "lesson_revision_decisions": 1, "lesson_audit_log": 3},
        ])),
        ("missing-key", _result_set([{"lesson_revisions": 1, "lesson_revision_decisions": 1}])),
        ("non-integer", _result_set([{
            "lesson_revisions": "1", "lesson_revision_decisions": 1, "lesson_audit_log": 3}])),
        ("negative", _result_set([{
            "lesson_revisions": -1, "lesson_revision_decisions": 1, "lesson_audit_log": 3}])),
        ("not-json", "not json at all"),
        ("not-a-result-set", json.dumps({"success": True, "results": []})),
    ],
)
def test_build_refuses_malformed_revisions_result_sets(tmp_path, label, payload):
    art = _valid_build_artifacts(tmp_path)
    revisions = tmp_path / f"bad-{label}.json"
    revisions.write_text(payload, encoding="utf-8")
    facts = dict(art["facts"])
    facts["revisions"] = revisions
    out = tmp_path / "manifest.json"
    proc = _run_manifest(_build_args(art["dump"], art["schema"], facts, out))
    assert proc.returncode == 2, f"{label}: expected exit 2, got {proc.returncode}: {proc.stderr}"
    assert proc.stderr.startswith("2 "), proc.stderr
    assert not out.exists(), "a malformed revision result set must not produce a manifest"


def test_build_with_a_zero_row_revisions_result_set_records_null(tmp_path):
    art = _valid_build_artifacts(tmp_path)
    facts = dict(art["facts"])
    facts["revisions"] = _write_result_set(tmp_path / "zero.json", [])
    out = tmp_path / "manifest.json"
    proc = _run_manifest(_build_args(art["dump"], art["schema"], facts, out))
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(proc.stdout)
    assert manifest["schema"] == 2 and manifest["revisions"] is None

    # compare for such a manifest skips the revision block (exit 0, explanatory line).
    proc = _run_manifest(["compare", "--manifest", str(out),
                          "--lessons-json", str(facts["lessons"]),
                          "--source-count-json", str(facts["source_count"]),
                          "--source-rows-json", str(facts["source_rows"])])
    assert proc.returncode == 0, proc.stderr
    assert "revision tables absent in this snapshot — skipped" in proc.stdout
