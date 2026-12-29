#!/usr/bin/env python3
"""The B3 backup workflow: daily, R2-private, manifest-backed, immutable, with a reader for failures.

The R2 snapshot replaced the weekly artifact on 2026-12-28 (decision doc item 2: D1 becomes the sole
corpus source, so the durable copy can no longer be "git lessons/**"). A backup pipeline rots
quietly — a workflow that drifts back to weekly, an upload that stops staging, a retention step that
disappears — so the shape is asserted here rather than remembered. The behaviours pinned:

* **daily**, not weekly: the whole point of B3 is that the durable copy is at most one day behind;
* the export keeps `lesson_source` (else the byte-exact archive B2 added is never backed up);
* a manifest is built from the live database *before* anything is uploaded, and the upload is
  staged-then-promoted with a hash check, so the dated key is never an unverified file;
* snapshots are immutable — a same-day re-run verifies; same-day different bytes promote to a
  versioned directory under the date instead of overwriting or failing the backup;
* the bucket must stay private (r2.dev off, no custom domain) — checked every run;
* retention runs in the workflow (a policy that isn't executed is a comment, not a policy);
* the alert job exists: a red backup must produce an issue a human reads, not a red square.
"""
from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "d1-backup.yml"


def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def job_steps(name: str) -> list[dict]:
    return workflow()["jobs"][name]["steps"]


def step_by_prefix(prefix: str) -> dict:
    for step in job_steps("export"):
        if (step.get("name") or "").startswith(prefix):
            return step
    raise AssertionError(f"no step starting {prefix!r} in d1-backup.yml")


def test_the_backup_is_daily_and_backstopped_by_dispatch():
    data = workflow()
    triggers = data.get("on") or data.get(True)
    crons = [c["cron"] for c in triggers["schedule"]]
    assert "10 4 * * *" in crons, (
        "the durable copy must be at most one day behind — this cron went back to weekly")
    assert "workflow_dispatch" in triggers


def test_the_export_still_covers_lesson_source():
    export = step_by_prefix("Export the database")["run"]
    assert 'TABLES="lessons lesson_source' in export, (
        "lesson_source is the byte-exact archive that makes D1 lossless — losing it from the dump "
        "re-opens the hole B2 (#7148) closed")


def test_the_manifest_is_built_from_the_live_database_before_upload():
    manifest = step_by_prefix("Build the manifest")["run"]
    assert "d1_backup_manifest.py build" in manifest
    for needle in ("COUNT(*) AS lessons", "MAX(synced_at)", "lesson_source_rows",
                   "source_sha256 FROM lesson_source"):
        assert needle in manifest, f"the manifest must pin {needle} — the drill re-asserts it"
    order = WORKFLOW.read_text(encoding="utf-8")
    assert order.index("Build the manifest") < order.index("Upload today's snapshot"), (
        "the manifest must exist before the upload step that promotes it")


def test_the_upload_stages_verifies_then_promotes_into_an_immutable_dated_key():
    upload = step_by_prefix("Upload today's snapshot")["run"]
    assert "tmp/$RUN_ID" in upload, "staging keys must be per-run so parallel runs never collide"
    assert upload.index('STAGE="tmp/$RUN_ID"') < upload.index("staged copy verified") \
        < upload.index('promoted $TARGET/{db.sql,ops.sql,manifest.json}'), (
        "the dated key must only be written after the staged copy verifies")
    assert "sha256sum" in upload and "read back with a different hash" in upload, (
        "the staged copy must be hash-checked before anything immutable is created")
    assert "DIFFERENT bytes" in upload, (
        "a snapshot must never be silently overwritten — a re-run verifies instead")
    assert "manifest.json is missing" in upload, (
        "a promote that died between db.sql and manifest.json must heal the manifest on the next run")


def test_same_day_different_bytes_promote_to_a_versioned_directory_not_an_error():
    upload = step_by_prefix("Upload today's snapshot")["run"]
    assert 'RUN_ID="${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"' in upload
    assert 'TARGET="d1/$STAMP/v$RUN_ID"' in upload, (
        "a same-day re-run whose bytes differ from the first snapshot must land under "
        "d1/<date>/v<run_id>-<attempt>/ so newer data is not lost and the root stays intact")
    # The root snapshot path stays first-class for the first snapshot of a date.
    assert 'TARGET="d1/$STAMP"' in upload
    assert upload.index('TARGET="d1/$STAMP/v$RUN_ID"') \
        < upload.index('wrangler r2 object put "$BUCKET/$TARGET/db.sql"'), (
        "the versioned target must be chosen before anything is promoted")
    assert 'wrangler r2 object put "$BUCKET/d1/$STAMP/db.sql"' not in upload, (
        "promotion must only write via the checked TARGET, never blindly to the dated root")


def test_same_day_identical_bytes_remain_idempotent_and_heal_a_missing_manifest():
    upload = step_by_prefix("Upload today's snapshot")["run"]
    assert "a snapshot for $STAMP already exists with identical bytes — nothing to do" in upload
    assert "a snapshot for $STAMP already exists at $TARGET with identical bytes — nothing to do" in upload
    # Both the root and versioned idempotent paths exit 0 and only heal manifest.json when missing.
    assert upload.count("manifest.json is missing") == 2
    assert 'object put "$BUCKET/$TARGET/manifest.json"' in upload
    assert 'object put "$BUCKET/d1/$STAMP/manifest.json"' in upload


def test_dated_snapshots_are_never_overwritten():
    upload = step_by_prefix("Upload today's snapshot")["run"]
    assert "--force" not in upload, "no R2 write may force-overwrite an existing snapshot object"
    # The existence/hash check on the target happens before any promotion write to TARGET.
    check = upload.index('object get "$BUCKET/$TARGET/db.sql" --file /tmp/existing-version.sql')
    promote_db = upload.index('object put "$BUCKET/$TARGET/db.sql" --file "$DUMP"')
    promote_ops = upload.index('object put "$BUCKET/$TARGET/ops.sql" --file "$OPS"')
    promote_manifest = upload.rindex('object put "$BUCKET/$TARGET/manifest.json"')
    assert check < promote_db < promote_ops < promote_manifest, (
        "TARGET is checked before promotion; manifest is promoted last as the completeness marker")
    assert "read back with a different hash" in upload


def test_the_bucket_is_checked_private_on_every_run():
    ensure = step_by_prefix("Ensure the bucket exists")["run"]
    assert '"code":10004' in ensure, "bucket creation must be idempotent"
    assert "domains/managed" in ensure and '"enabled":true' in ensure, (
        "an r2.dev public host on a backup bucket is a leak; the run must refuse to write into it")
    assert "domains/custom" in ensure and '"domain"' in ensure, (
        "a custom domain on a backup bucket is a leak; the run must refuse to write into it")


def test_retention_runs_in_the_workflow_and_is_fail_closed():
    retention = step_by_prefix("Apply the retention policy")["run"]
    assert "scripts/d1_backup_retention.py" in retention
    assert "--keep-days 30" in retention, "the documented policy is 30 daily snapshots"
    assert "--tmp-days" in retention, "staging keys from dead runs must be swept somewhere"


def test_the_old_artifact_upload_is_gone():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "upload-artifact" not in text, (
        "daily 14 MB artifacts x 90-day retention is ~1.3 GB of copies nobody diffs; R2 is the store")


def test_a_red_backup_has_an_issue_reader():
    data = workflow()
    alert = data["jobs"].get("alert")
    assert alert, "a backup that fails must produce an issue a human reads, not a red square"
    assert alert.get("if") == "failure() || cancelled()", (
        "a timeout/cancel is reported as `cancelled`, not `failure` — a backup that did not finish "
        "must still open its issue")
    assert "cancelled()" in alert.get("if")
    assert alert.get("needs") == "export"
    perms = alert.get("permissions") or data.get("permissions") or {}
    assert perms.get("issues") == "write"
    assert "github.token" in yaml.safe_dump(alert), (
        "the PAT has fewer scopes and silently dropped issue writes before (d1-cost, twice)")
    run = next(s for s in alert["steps"] if s.get("name"))["run"]
    assert "[d1-backup]" in run and "gh issue create" in run


def test_the_manifest_covers_the_revision_and_audit_tables():
    manifest = step_by_prefix("Build the manifest")["run"]
    assert "sqlite_master" in manifest, (
        "the backup must probe whether the stage-2 tables exist before querying their counts")
    for table in ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log"):
        assert table in manifest, f"the manifest must record {table}'s count when it exists"
    assert "--revisions-json /tmp/revision-counts.json" in manifest
    assert '[{"success": true, "results": []}]' in manifest, (
        "when the tables do not exist the backup must still write a 0-row result (revisions: null)")
