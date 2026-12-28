#!/usr/bin/env python3
"""The B4 restore drill: a backup is only proven when a scheduled job actually restores it.

The drill (`.github/workflows/d1-restore-drill.yml`) picks a snapshot from `misakanet-d1-backup`,
hash-checks it against its manifest, restores it into a scratch D1 database (schema first, then the
data-only dump — the exact path an incident would take) and asserts the restored corpus against the
manifest, then replays the same dump into local SQLite and runs the B2 roundtrip verifier against
it. This file pins the shape, because a drill that quietly loses one of those four properties starts
proving less while staying green:

* the manifest hash check comes **before** any restore (never prove that a lie can be executed);
* schema application precedes the dump import (the dump is data-only by design — importing it
  without the schema "succeeds" into an empty corpus);
* the corpus is asserted against the manifest via the shared `d1_backup_manifest.py compare`;
* the scratch database is dropped `if: always()` — evidence for one run, garbage after it;
* evidence (manifest, compare output, verifier report) is kept on every outcome;
* a manual `snapshot` input is validated before it can become an R2 key or a database name.
"""
from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "d1-restore-drill.yml"


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def steps() -> list[dict]:
    return workflow()["jobs"]["drill"]["steps"]


def step_by_prefix(prefix: str) -> dict:
    for step in steps():
        if (step.get("name") or "").startswith(prefix):
            return step
    raise AssertionError(f"no step starting {prefix!r} in d1-restore-drill.yml")


def text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_the_drill_is_scheduled_and_manually_drillable():
    data = workflow()
    triggers = data.get("on") or data.get(True)
    assert triggers.get("schedule"), (
        "a drill that only runs when someone remembers will never run — this is B4's whole point")
    assert triggers.get("workflow_dispatch") is not None
    inputs = triggers["workflow_dispatch"].get("inputs") or {}
    assert "snapshot" in inputs


def test_the_manifest_is_hash_checked_before_anything_is_restored():
    fetch = step_by_prefix("Fetch the snapshot and check its manifest")["run"]
    assert "sha256" in fetch and "does not match the manifest" in fetch
    assert fetch.index("manifest.json") < fetch.index("db.sql")
    restore = text().index("Restore the corpus into the scratch database")
    assert text().index("Fetch the snapshot and check its manifest") < restore, (
        "never restore bytes that have not been checked against the manifest")


def test_the_restore_applies_the_schema_before_the_corpus_imports():
    restore = step_by_prefix("Restore the corpus into the scratch database")["run"]
    schema_at = restore.index("--file=d1/schema.sql")
    lessons_at = restore.index('--file="/tmp/drill-tables/$t.sql"')
    assert schema_at < lessons_at, (
        "the dump is data-only: importing it without the schema restores an empty corpus that "
        '"succeeds"')


def test_the_restore_imports_the_corpus_per_table_not_the_whole_dump():
    """Measured 2026-12-28: the whole 69 MB / 172k-statement dump stalled at 20,401 queries for
    ~55 minutes until the job timeout. The drill must not go back to one all-or-nothing import."""
    restore = step_by_prefix("Restore the corpus into the scratch database")["run"]
    assert "scripts/d1_dump_split.py" in restore
    assert "--tables lessons,lesson_source" in restore
    assert "--dump /tmp/drill-db.sql" in restore
    assert 'for t in lessons lesson_source' in restore
    assert '--file=/tmp/drill-db.sql' not in restore, (
        "importing the raw whole dump is the thing that stalled — it is not the drill's path anymore")
    assert "split.txt" in restore, "the split summary belongs in the evidence"


def test_a_cancelled_drill_alerts_too():
    """A timeout is reported as `cancelled`, not `failure` — `if: failure()` alone let the first
    timed-out drill pass with no issue at all."""
    alert = workflow()["jobs"]["alert"]
    assert "cancelled()" in alert.get("if", ""), alert.get("if")


def test_the_restored_corpus_is_asserted_against_the_manifest():
    assert_step = step_by_prefix("Assert the restored corpus")["run"]
    for needle in ("COUNT(*) AS lessons", "MAX(synced_at)", "lesson_source_rows",
                   "d1_backup_manifest.py compare"):
        assert needle in assert_step


def test_the_archive_is_verified_row_by_row_via_the_b2_verifier():
    verify_step = step_by_prefix("Verify the restored archive row by row")["run"]
    assert "executescript" in verify_step, "the dump must be replayed into local SQLite"
    assert "verify_source_roundtrip.py" in verify_step and "--sqlite /tmp/replay.db" in verify_step
    assert "--report" in verify_step, "the verifier report is the evidence"
    # `--selfcontained`: the git checkout is today's main, newer than the snapshot — comparing
    # against it reports drift as `missing_in_d1` (measured: 12 lessons on 2026-12-28).
    assert "--selfcontained" in verify_step
    # The whole dump must NOT be replayed: lesson_usage carries NUL bytes (measured 2026-12-28) and
    # Python's sqlite3 refuses SQL text with NUL. Only the corpus table files go in.
    assert 'open("/tmp/drill-db.sql"' not in verify_step
    assert 'for table in ("lessons", "lesson_source")' in verify_step
    assert 'f"/tmp/drill-tables/{table}.sql"' in verify_step
    assert "NUL" in verify_step


def test_the_scratch_database_is_always_dropped():
    drop = next(s for s in steps() if (s.get("name") or "").startswith("Drop the scratch database"))
    assert drop.get("if") == "always()", (
        "a failed drill that leaks its scratch database costs real money and pollutes the account")
    run = drop["run"]
    assert "d1/database/" in run and "warning" in run
    assert "-X DELETE" in run


def test_evidence_is_kept_whatever_the_outcome():
    keep = next(s for s in steps() if (s.get("name") or "").startswith("Keep the evidence"))
    assert keep.get("if") == "always()"
    assert keep.get("uses", "").startswith("actions/upload-artifact")
    assert keep["with"]["if-no-files-found"] == "error"
    assert "drill-evidence" in keep["with"]["path"]
    for needle in ("manifest.json", "roundtrip.json"):
        assert needle in text(), f"the drill must preserve {needle} as evidence"


def test_a_manual_snapshot_input_is_validated_before_it_becomes_a_key():
    pick = step_by_prefix("Pick the snapshot")["run"]
    assert "^[0-9]{4}-[0-9]{2}-[0-9]{2}$" in pick, (
        "`inputs.*` is interpolation, not shell quoting — validate before it touches an R2 key")
    assert "d1/$SNAPSHOT" in text()


def test_a_failed_drill_has_an_issue_reader():
    alert = workflow()["jobs"].get("alert")
    assert alert and alert.get("if") == "failure() || cancelled()" and alert.get("needs") == "drill"
    run = next(s for s in alert["steps"] if s.get("name"))["run"]
    assert "[d1-restore-drill]" in run and "gh issue create" in run
    assert "not proven" in run, "the alert must say what a failed drill actually means"
