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
* a manual `snapshot` input is validated before it can become an R2 key or a database name;
* selection includes same-day version directories `d1/<date>/v<run_id>-<attempt>/`, ordered by
  date then (run_id, attempt), with legacy `d1/<date>/` earliest, and emits a slash-free label.
"""
from __future__ import annotations

import contextlib
import io
import re
import sys
import urllib.request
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


def test_the_pick_step_selects_legacy_and_versioned_candidates_and_orders_by_version():
    pick = step_by_prefix("Pick the snapshot")["run"]
    assert r'^d1/(\d{4}-\d{2}-\d{2})/(?:((?:[^/]+)/)?)manifest\.json$' in pick, (
        "candidates must come from manifest.json under the date root AND its version dirs; the old "
        "^d1/<date>/ regex only found dates, not versioned snapshots")
    assert r'^v(\d+)-(\d+)$' in pick, "versioned dirs are v<run_id>-<attempt>"
    assert "rank = (0, 0, 0)" in pick and "rank = (1, int(vm.group(1)), int(vm.group(2)))" in pick, (
        "ordering is by date then version: legacy root earliest, then (run_id, attempt)")
    assert "requested = sys.argv[1]" in pick and "matching = [c for c in candidates if c[0] == requested]" in pick
    assert 'version = version.rstrip("/")' in pick, (
        "the regex group carries the trailing slash — strip it before parsing v<run_id>-<attempt>")
    assert "no snapshot candidates for" in pick, (
        "a requested date with no candidate must fail clearly instead of falling back")


def _pick_python() -> str:
    pick = step_by_prefix("Pick the snapshot")["run"]
    m = re.search(r"<<'PY'\n(.*?)\nPY\n", pick, re.S)
    assert m, "the pick step's bucket-listing Python heredoc is gone"
    return m.group(1)


def _run_pick(monkeypatch, rows: list[dict], requested: str) -> str:
    code = _pick_python()

    class Resp:
        def __init__(self, data):
            self.data = data

        def read(self):
            return __import__("json").dumps({"result": self.data}).encode()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=60: Resp(rows))
    monkeypatch.setenv("ACCOUNT_ID", "acct")
    monkeypatch.setenv("BUCKET", "bucket")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "tok")
    monkeypatch.setattr(sys, "argv", ["-", requested])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(compile(code, "<pick-step>", "exec"), {"__name__": "__main__"})
    return buf.getvalue().strip()


def test_the_pick_python_orders_versions_and_selects_the_newest(monkeypatch):
    rows = [
        {"key": "d1/2026-12-28/db.sql"},
        {"key": "d1/2026-12-28/manifest.json"},
        {"key": "d1/2026-12-28/v100-1/manifest.json"},
        {"key": "d1/2026-12-28/v52223384566-1/manifest.json"},
        {"key": "d1/2026-12-28/v52223384566-2/manifest.json"},
        {"key": "d1/2026-12-27/manifest.json"},
        {"key": "d1/2026-12-27/v999999999-99/manifest.json"},
    ]
    assert _run_pick(monkeypatch, rows, "") == "2026-12-28/v52223384566-2"
    assert _run_pick(monkeypatch, rows, "2026-12-28") == "2026-12-28/v52223384566-2"
    assert _run_pick(monkeypatch, rows, "2026-12-27") == "2026-12-27/v999999999-99"
    # The legacy root is earliest and still selectable on a date that has no versions.
    legacy = [{"key": "d1/2026-12-28/db.sql"}, {"key": "d1/2026-12-28/manifest.json"}]
    assert _run_pick(monkeypatch, legacy, "") == "2026-12-28"
    assert _run_pick(monkeypatch, legacy, "2026-12-28") == "2026-12-28"
    try:
        _run_pick(monkeypatch, legacy, "2026-12-01")
    except SystemExit as exc:
        assert "no snapshot candidates for 2026-12-01" in str(exc)
    else:
        raise AssertionError("a request for a missing date must fail clearly")


def test_the_pick_step_outputs_a_sanitized_label_for_the_artifact_name():
    pick = step_by_prefix("Pick the snapshot")["run"]
    assert r'LABEL="${SNAPSHOT//\//-}"' in pick, "the artifact label replaces / with -"
    assert 'echo "snapshot=$SNAPSHOT" >> "$GITHUB_OUTPUT"' in pick
    assert r'''echo "label=$(printf '%s' "$LABEL" | tr -d '\r\n')" >> "$GITHUB_OUTPUT"''' in pick, (
        "label is collapsed to one line before entering GITHUB_OUTPUT")
    assert "^[0-9]{4}-[0-9]{2}-[0-9]{2}(/v[0-9]+-[0-9]+)?$" in pick
    assert "^[0-9]{4}-[0-9]{2}-[0-9]{2}(-v[0-9]+-[0-9]+)?$" in pick
    keep = next(s for s in steps() if (s.get("name") or "").startswith("Keep the evidence"))
    assert keep["with"]["name"] == (
        "restore-drill-${{ steps.pick.outputs.label }}-${{ github.run_attempt }}"), (
        "artifact names must stay valid for versioned snapshot dirs (no slash)")
    assert "drilling snapshot d1/$SNAPSHOT" in pick


def test_a_failed_drill_has_an_issue_reader():
    alert = workflow()["jobs"].get("alert")
    assert alert and alert.get("if") == "failure() || cancelled()" and alert.get("needs") == "drill"
    run = next(s for s in alert["steps"] if s.get("name"))["run"]
    assert "[d1-restore-drill]" in run and "gh issue create" in run
    assert "not proven" in run, "the alert must say what a failed drill actually means"


def test_the_restore_and_manifest_assertion_cover_revision_and_audit_tables():
    restore = step_by_prefix("Restore the corpus into the scratch database")["run"]
    assert "--optional-tables lesson_revisions,lesson_revision_decisions,lesson_audit_log" in restore
    assert '[ ! -s "/tmp/drill-tables/$t.sql" ]' in restore
    assert "skipping $t" in restore
    assert_step = step_by_prefix("Assert the restored corpus")["run"]
    for table in ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log"):
        assert table in assert_step
    assert "--revisions-json /tmp/revision-counts.json" in assert_step
    verify_step = step_by_prefix("Verify the restored archive row by row")["run"]
    for table in ("lesson_revisions", "lesson_revision_decisions", "lesson_audit_log"):
        assert table in verify_step
