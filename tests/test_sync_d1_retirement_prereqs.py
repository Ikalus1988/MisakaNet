#!/usr/bin/env python3
"""Stage 4 S4-5 prereqs for retiring `sync-d1.yml` in Stage 5.

The write-freeze decoupling is covered by `tests/test_corpus_freeze.py`. This file pins the two
other things S4-5 promises before Stage 5 deletes `sync-d1.yml`:

* **schema application survives** — `apply-d1-schema.yml` applies the versioned
  `workers/d1/schema.sql` idempotently and reads back a table instead of trusting exit 0;
* **D1 health/backup assertions survive** — the daily R2 backup still exports `lesson_source` and
  the append-only revision/audit tables with a manifest, and the weekly restore drill still
  applies the schema, compares the restored counts/digest against the manifest, and runs the
  self-contained roundtrip verifier.
"""
from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _steps(document: dict, job: str) -> list[dict]:
    return document["jobs"][job]["steps"]


def test_apply_d1_schema_still_covers_schema_application_after_sync_d1_removal():
    document = _load("apply-d1-schema.yml")
    triggers = document.get("on") or document.get(True)
    assert "workflow_dispatch" in triggers, "schema application must stay manually dispatchable"
    job = document["jobs"]["apply"]
    assert job.get("environment") == "release", "schema changes stay behind the release approval"
    runs = "\n".join(step.get("run", "") for step in _steps(document, "apply"))
    assert "workers/d1/schema.sql" in runs or "d1/schema.sql" in runs
    assert "wrangler d1 execute misakanet-db --remote --file=d1/schema.sql" in runs, (
        "apply-d1-schema is the surviving schema application path after sync-d1 is retired")
    assert "SELECT name FROM sqlite_master WHERE type='table' AND name='counters'" in runs, (
        "the workflow must read the schema back rather than trusting exit 0")
    text = (WORKFLOWS / "apply-d1-schema.yml").read_text(encoding="utf-8")
    for var in ("CORPUS_FREEZE", "CORPUS_WRITE_FREEZE", "SITE_PUBLISH_FREEZE"):
        assert var not in text, "schema application must remain usable during both freezes"


def test_daily_backup_assertions_cover_the_tables_stage5_cannot_recreate_from_git():
    backup = _load("d1-backup.yml")
    export = next(s for s in _steps(backup, "export")
                  if (s.get("name") or "").startswith("Export the database"))
    run = export["run"]
    for table in ("lessons", "lesson_source", "lesson_revisions",
                  "lesson_revision_decisions", "lesson_audit_log"):
        assert table in run, f"daily backup must export {table}"
    manifest = next(s for s in _steps(backup, "export")
                    if (s.get("name") or "").startswith("Build the manifest"))
    manifest_run = manifest["run"]
    assert "d1_backup_manifest.py build" in manifest_run
    for needle in ("COUNT(*) AS lessons", "MAX(synced_at)", "lesson_source_rows",
                   "source_sha256 FROM lesson_source"):
        assert needle in manifest_run, f"backup manifest must assert {needle}"
    policy = next(s for s in _steps(backup, "export")
                  if (s.get("name") or "").startswith("Apply the retention policy"))
    assert "scripts/d1_backup_retention.py" in policy["run"]
    assert "d1-backup" in (WORKFLOWS / "d1-backup.yml").read_text(encoding="utf-8")


def test_weekly_restore_drill_assertions_survive_without_a_git_corpus():
    document = _load("d1-restore-drill.yml")
    triggers = document.get("on") or document.get(True)
    assert "schedule" in triggers and "workflow_dispatch" in triggers
    steps = _steps(document, "drill")
    runs = "\n".join(s.get("run", "") for s in steps)
    restore = next(s for s in steps
                   if (s.get("name") or "").startswith("Restore the corpus into the scratch database"))
    assert "--file=d1/schema.sql" in restore["run"], (
        "the drill must apply the versioned schema before importing the data-only dump")
    assert restore["run"].index("--file=d1/schema.sql") < restore["run"].index(
        "--file=\"/tmp/drill-tables/$t.sql\""), "schema must precede the corpus imports"
    assert "d1_backup_manifest.py compare" in runs
    assert "verify_source_roundtrip.py" in runs
    assert "--selfcontained" in runs, (
        "after Stage 5 deletes Git lessons/, the drill's roundtrip must be self-contained")
    assert "--report" in runs, "verifier report is part of the drill evidence"


def test_remaining_d1_publication_paths_do_not_depend_on_sync_d1_workflow_runs():
    for name in ("publish-dist.yml", "publish-snapshots.yml", "d1-backup.yml",
                 "d1-restore-drill.yml", "lesson-review.yml"):
        document = _load(name)
        triggers = document.get("on") or document.get(True)
        workflows = []
        if isinstance(triggers, dict):
            wr = triggers.get("workflow_run") or {}
            if isinstance(wr, dict):
                workflows = wr.get("workflows") or []
            elif isinstance(wr, list):
                workflows = [item.get("workflows") for item in wr if isinstance(item, dict)]
        flat = " ".join(str(w) for w in workflows)
        assert "Sync Lessons to D1" not in flat, (
            f"{name}: must not wake on sync-d1's completion; sync-d1 is retired in Stage 5")
