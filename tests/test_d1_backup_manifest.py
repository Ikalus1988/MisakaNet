#!/usr/bin/env python3
"""scripts/d1_backup_manifest.py: one definition of what the R2 backup manifest promises.

The manifest is the contract between the backup workflow (which writes it), the bucket (which
stores it), and the restore drill (which checks a restored corpus against it). These tests pin the
three subcommands and — more importantly — the fail-closed behaviour: a manifest must never be
built from a corpus that looks empty, and a disagreement between manifest and restore must exit 1
while a check that could not run must exit 2. The drill's alert text distinguishes those two, so
the exit codes are part of the contract, not cosmetics.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = [sys.executable, str(Path(__file__).resolve().parent.parent / "scripts" / "d1_backup_manifest.py")]


def run(args, stdin=None):
    return subprocess.run(SCRIPT + args, input=stdin, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def result_set(rows):
    return json.dumps([{"results": rows, "success": True}])


LESSONS_OK = result_set([{"lessons": 10, "max_synced_at": "2026-12-28 04:10:00"}])
COUNT_OK = result_set([{"lesson_source_rows": 12}])
ROWS_OK = result_set([
    {"path": "lessons/core/b.md", "source_sha256": "bb"},
    {"path": "lessons/core/a.md", "source_sha256": "aa"},
])


@pytest.fixture
def ready(tmp_path):
    dump = tmp_path / "db.sql"
    dump.write_text("INSERT INTO lessons VALUES (1);\n" * 100, encoding="utf-8")
    lessons = tmp_path / "lessons.json"; lessons.write_text(LESSONS_OK, encoding="utf-8")
    count = tmp_path / "count.json"; count.write_text(COUNT_OK, encoding="utf-8")
    rows = tmp_path / "rows.json"; rows.write_text(ROWS_OK, encoding="utf-8")
    return dump, lessons, count, rows


def build_args(dump, lessons, count, rows, schema, out=None):
    args = ["build", "--date", "2026-12-28", "--source-commit", "abc123",
            "--created-at", "2026-12-28T04:10:00Z", "--schema", str(schema),
            "--dump", str(dump), "--lessons-json", str(lessons),
            "--source-count-json", str(count), "--source-rows-json", str(rows)]
    if out:
        args += ["--out", str(out)]
    return args


def test_digest_is_order_independent_and_stable():
    rows = [{"path": "b.md", "source_sha256": "2"}, {"path": "a.md", "source_sha256": "1"}]
    a = run(["digest"], json.dumps(rows)).stdout.strip()
    b = run(["digest"], json.dumps(list(reversed(rows)))).stdout.strip()
    c = run(["digest"], json.dumps([{"path": "a.md", "source_sha256": "1"},
                                    {"path": "b.md", "source_sha256": "2"}])).stdout.strip()
    assert a == b == c
    want = hashlib.sha256("a.md\t1\nb.md\t2".encode()).hexdigest()
    assert a == want


def test_digest_of_a_genuinely_empty_archive_is_the_empty_digest():
    # An empty lesson_source table must still produce a *defined* value (the drill compares
    # digests; an exception here would mask "no rows" as "could not run"), and it must differ
    # from any non-empty corpus.
    empty = run(["digest"], "[]").stdout.strip()
    one = run(["digest"], json.dumps([{"path": "x.md", "source_sha256": "1"}])).stdout.strip()
    assert empty == hashlib.sha256(b"").hexdigest() and empty != one


def test_digest_rejects_non_array_input():
    proc = run(["digest"], '{"not": "an array"}')
    assert proc.returncode == 2 and proc.stderr.startswith("2 ")


def test_build_produces_a_complete_manifest(ready, tmp_path):
    dump, lessons, count, rows = ready
    schema = tmp_path / "schema.sql"
    schema.write_text("CREATE TABLE lessons (id text);", encoding="utf-8")
    out = tmp_path / "manifest.json"
    proc = run(build_args(dump, lessons, count, rows, schema, out=out))
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(out.read_text(encoding="utf-8"))
    assert manifest["date"] == "2026-12-28" and manifest["source_commit"] == "abc123"
    assert manifest["schema_sha256"] == hashlib.sha256(schema.read_bytes()).hexdigest()
    assert manifest["files"]["db.sql"]["sha256"] == hashlib.sha256(dump.read_bytes()).hexdigest()
    assert manifest["files"]["db.sql"]["bytes"] == dump.stat().st_size
    assert manifest["corpus"] == {
        "lessons": 10, "max_synced_at": "2026-12-28 04:10:00",
        "lesson_source_rows": 12,
        "source_digest": hashlib.sha256(
            "lessons/core/a.md\taa\nlessons/core/b.md\tbb".encode()).hexdigest(),
    }


def test_build_records_the_ops_dump_when_given(ready, tmp_path):
    dump, lessons, count, rows = ready
    (tmp_path / "schema.sql").write_text("-- schema", encoding="utf-8")
    ops = tmp_path / "ops.sql"
    ops.write_text("INSERT INTO counters VALUES (1);\n", encoding="utf-8")
    args = build_args(dump, lessons, count, rows, tmp_path / "schema.sql")
    args[args.index("--dump") + 1] = str(dump)
    args += ["--ops", str(ops)]
    proc = run(args)
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(proc.stdout)
    assert manifest["files"]["ops.sql"]["bytes"] == ops.stat().st_size


def test_build_refuses_a_corpus_that_looks_empty(ready, tmp_path):
    dump, lessons, count, rows = ready
    empty = tmp_path / "empty.json"
    empty.write_text(result_set([{"lessons": 0, "max_synced_at": ""}]), encoding="utf-8")
    (tmp_path / "schema.sql").write_text("-- schema", encoding="utf-8")
    proc = run(build_args(dump, empty, count, rows, tmp_path / "schema.sql"))
    assert proc.returncode == 2, "an empty corpus would make every downstream check vacuously true"
    assert "corpus looks empty" in proc.stderr


def test_build_refuses_a_missing_or_zero_lesson_source_count(ready, tmp_path):
    dump, lessons, count, rows = ready
    zero = tmp_path / "zero.json"
    zero.write_text(result_set([{"lesson_source_rows": 0}]), encoding="utf-8")
    (tmp_path / "schema.sql").write_text("-- schema", encoding="utf-8")
    proc = run(build_args(dump, lessons, zero, rows, tmp_path / "schema.sql"))
    assert proc.returncode == 2 and "lesson_source count" in proc.stderr


def test_build_refuses_a_missing_or_empty_dump(ready, tmp_path):
    _, lessons, count, rows = ready
    proc = run(build_args(tmp_path / "nope.sql", lessons, count, rows, tmp_path / "schema.sql"))
    assert proc.returncode == 2 and "dump file missing" in proc.stderr
    hollow = tmp_path / "hollow.sql"
    hollow.write_text("", encoding="utf-8")
    proc = run(build_args(hollow, lessons, count, rows, tmp_path / "schema.sql"))
    assert proc.returncode == 2 and "dump file missing" in proc.stderr


def test_build_refuses_an_unparseable_query_output(ready, tmp_path):
    dump, lessons, count, rows = ready
    garbage = tmp_path / "garbage.json"
    garbage.write_text("not json", encoding="utf-8")
    proc = run(build_args(dump, garbage, count, rows, tmp_path / "schema.sql"))
    assert proc.returncode == 2 and "unparseable" in proc.stderr


def test_compare_passes_when_the_restored_corpus_matches(ready, tmp_path):
    dump, lessons, count, rows = ready
    schema = tmp_path / "schema.sql"
    schema.write_text("-- schema", encoding="utf-8")
    out = tmp_path / "manifest.json"
    assert run(build_args(dump, lessons, count, rows, schema, out=out)).returncode == 0
    proc = run(["compare", "--manifest", str(out), "--lessons-json", str(lessons),
                "--source-count-json", str(count), "--source-rows-json", str(rows)])
    assert proc.returncode == 0, proc.stderr


def test_compare_fails_loudly_on_any_difference(ready, tmp_path):
    dump, lessons, count, rows = ready
    schema = tmp_path / "schema.sql"
    schema.write_text("-- schema", encoding="utf-8")
    out = tmp_path / "manifest.json"
    assert run(build_args(dump, lessons, count, rows, schema, out=out)).returncode == 0

    fewer = tmp_path / "fewer.json"
    fewer.write_text(result_set([{"lesson_source_rows": 11}]), encoding="utf-8")
    proc = run(["compare", "--manifest", str(out), "--lessons-json", str(lessons),
                "--source-count-json", str(fewer), "--source-rows-json", str(rows)])
    assert proc.returncode == 1
    assert "::error::restored corpus differs from manifest: lesson_source_rows" in proc.stderr

    # MAX(synced_at) drift (a restored snapshot older than the manifest says) is a difference too.
    newer = tmp_path / "newer.json"
    newer.write_text(result_set([{"lessons": 10, "max_synced_at": "2026-12-29 04:10:00"}]),
                     encoding="utf-8")
    proc = run(["compare", "--manifest", str(out), "--lessons-json", str(newer),
                "--source-count-json", str(count), "--source-rows-json", str(rows)])
    assert proc.returncode == 1 and "max_synced_at" in proc.stderr


def test_compare_refuses_a_manifest_without_the_corpus_block(ready, tmp_path):
    _, lessons, count, rows = ready
    hollow = tmp_path / "manifest.json"
    hollow.write_text(json.dumps({"schema": 1, "date": "2026-12-28"}), encoding="utf-8")
    proc = run(["compare", "--manifest", str(hollow), "--lessons-json", str(lessons),
                "--source-count-json", str(count), "--source-rows-json", str(rows)])
    assert proc.returncode == 2 and "no corpus." in proc.stderr


REVISIONS_OK = result_set([{
    "lesson_revisions": 2, "lesson_revision_decisions": 1, "lesson_audit_log": 5}])


def _build_with_revisions(ready, tmp_path, revisions_payload):
    dump, lessons, count, rows = ready
    schema = tmp_path / "schema.sql"
    schema.write_text("-- schema", encoding="utf-8")
    revisions = tmp_path / "revisions.json"
    revisions.write_text(revisions_payload, encoding="utf-8")
    out = tmp_path / "manifest.json"
    args = build_args(dump, lessons, count, rows, schema, out=out)
    args += ["--revisions-json", str(revisions)]
    proc = run(args)
    return proc, out, revisions


def test_build_schema2_records_revisions_and_omitting_the_flag_records_null(ready, tmp_path):
    dump, lessons, count, rows = ready
    schema = tmp_path / "schema.sql"
    schema.write_text("-- schema", encoding="utf-8")
    proc = run(build_args(dump, lessons, count, rows, schema))
    assert proc.returncode == 0, proc.stderr
    plain = json.loads(proc.stdout)
    assert plain["schema"] == 2 and plain["revisions"] is None

    proc, out, _ = _build_with_revisions(ready, tmp_path, REVISIONS_OK)
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(out.read_text(encoding="utf-8"))
    assert manifest["schema"] == 2
    assert manifest["revisions"] == {
        "lesson_revisions": 2, "lesson_revision_decisions": 1, "lesson_audit_log": 5}


def test_build_records_null_for_a_zero_row_revisions_result_set(ready, tmp_path):
    proc, out, _ = _build_with_revisions(ready, tmp_path, result_set([]))
    assert proc.returncode == 0, proc.stderr
    manifest = json.loads(out.read_text(encoding="utf-8"))
    assert manifest["schema"] == 2 and manifest["revisions"] is None


@pytest.mark.parametrize("payload", [
    result_set([
        {"lesson_revisions": 1, "lesson_revision_decisions": 1, "lesson_audit_log": 1},
        {"lesson_revisions": 1, "lesson_revision_decisions": 1, "lesson_audit_log": 1},
    ]),
    result_set([{"lesson_revisions": 1, "lesson_revision_decisions": 1}]),
    result_set([{"lesson_revisions": "1", "lesson_revision_decisions": 1,
                 "lesson_audit_log": 1}]),
    result_set([{"lesson_revisions": -1, "lesson_revision_decisions": 1,
                 "lesson_audit_log": 1}]),
    "not json",
])
def test_build_refuses_a_malformed_revisions_result_set(ready, tmp_path, payload):
    proc, out, _ = _build_with_revisions(ready, tmp_path, payload)
    assert proc.returncode == 2 and proc.stderr.startswith("2 "), proc.stderr
    assert not out.exists()


def test_compare_checks_revisions_and_skips_null_or_schema1_manifests(ready, tmp_path):
    _, lessons, count, rows = ready
    proc, out, revisions = _build_with_revisions(ready, tmp_path, REVISIONS_OK)
    assert proc.returncode == 0, proc.stderr
    base = ["compare", "--manifest", str(out), "--lessons-json", str(lessons),
            "--source-count-json", str(count), "--source-rows-json", str(rows)]

    assert run(base + ["--revisions-json", str(revisions)]).returncode == 0
    missing = run(base)
    assert missing.returncode == 2 and "--revisions-json is required" in missing.stderr

    changed = tmp_path / "changed.json"
    changed.write_text(result_set([{
        "lesson_revisions": 2, "lesson_revision_decisions": 1, "lesson_audit_log": 4}]),
        encoding="utf-8")
    proc = run(base + ["--revisions-json", str(changed)])
    assert proc.returncode == 1
    assert "::error::restored corpus differs from manifest: revisions.lesson_audit_log" in proc.stderr

    manifest = json.loads(out.read_text(encoding="utf-8"))
    old = dict(manifest, revisions=None)
    old_path = tmp_path / "old.json"
    old_path.write_text(json.dumps(old), encoding="utf-8")
    skipped = run(["compare", "--manifest", str(old_path), "--lessons-json", str(lessons),
                   "--source-count-json", str(count), "--source-rows-json", str(rows),
                   "--revisions-json", str(changed)])
    assert skipped.returncode == 0, skipped.stderr
    assert "revision tables absent in this snapshot — skipped" in skipped.stdout

    schema1 = dict(manifest, schema=1)
    schema1.pop("revisions")
    schema1_path = tmp_path / "schema1.json"
    schema1_path.write_text(json.dumps(schema1), encoding="utf-8")
    skipped = run(["compare", "--manifest", str(schema1_path), "--lessons-json", str(lessons),
                   "--source-count-json", str(count), "--source-rows-json", str(rows)])
    assert skipped.returncode == 0, skipped.stderr
    assert "revision tables absent in this snapshot — skipped" in skipped.stdout
