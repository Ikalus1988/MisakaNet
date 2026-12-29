#!/usr/bin/env python3
"""scripts/d1_dump_split.py: split a wrangler d1 dump into per-table files, quote-aware.

The restore drill restores `lessons` + `lesson_source` as two small imports because importing the
whole 69 MB dump stalled (2026-12-28, see the script's docstring). This file pins the splitter that
made that possible — and the parsing property it rests on: `wrangler d1 export` writes string values
verbatim, so a lesson body's newlines and a `);` at the end of a line are inside the statement, not
ends of it. A line-based splitter would cut statements in half and the damage would only show up as
a count mismatch later.
"""
from __future__ import annotations

import hashlib
import pathlib
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = [sys.executable, str(REPO / "scripts" / "d1_dump_split.py")]


def run(args):
    return subprocess.run(SCRIPT + args, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def test_split_statements_respects_string_state_and_comments():
    from scripts.d1_dump_split import split_statements
    text = (
        "INSERT INTO \"lessons\" VALUES ('l1', 'line one\n); not the end\nline three');\n"
        "INSERT INTO \"lessons\" VALUES ('l2', 'it''s a quote; not the end');\n"
        "-- a comment; with a semicolon\n"
        "INSERT INTO \"kv_store\" VALUES ('k', 'v');\n"
    )
    stmts = split_statements(text)
    assert len(stmts) == 3, stmts
    assert "line three" in stmts[0] and stmts[0].endswith("line three')"), stmts[0]
    assert "it''s a quote" in stmts[1] and "not the end" in stmts[1], stmts[1]
    assert stmts[2].startswith('INSERT INTO "kv_store"')


def test_split_groups_by_table_and_only_the_requested_ones():
    from scripts.d1_dump_split import split
    text = ('INSERT INTO "lessons" VALUES (1);\n'
            'INSERT INTO "kv_store" VALUES (2);\n'
            'INSERT INTO lessons VALUES (3);\n')
    parts = split(text, ["lessons"])
    sql, count = parts["lessons"]
    assert count == 2 and "kv_store" not in sql
    assert sql.count("INSERT") == 2


def test_cli_writes_one_file_per_table_with_a_summary(tmp_path):
    dump = tmp_path / "db.sql"
    dump.write_text(
        'INSERT INTO "lessons" VALUES (\'a\');\n'
        'INSERT INTO "lessons" VALUES (\'b\');\n'
        'INSERT INTO "lesson_source" VALUES (\'s\');\n'
        'INSERT INTO "kv_store" VALUES (\'k\');\n', encoding="utf-8")
    ev = tmp_path / "evidence.txt"
    proc = run(["--dump", str(dump), "--tables", "lessons,lesson_source",
                "--out", str(tmp_path / "tables"), "--evidence", str(ev)])
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "tables" / "lessons.sql").read_text(encoding="utf-8").count("INSERT") == 2
    assert (tmp_path / "tables" / "lesson_source.sql").read_text(encoding="utf-8").count("INSERT") == 1
    assert not (tmp_path / "tables" / "kv_store.sql").exists()
    assert "lessons: 2 statements" in ev.read_text(encoding="utf-8")


def test_a_requested_table_with_no_statements_is_refused(tmp_path):
    dump = tmp_path / "db.sql"
    dump.write_text('INSERT INTO "lessons" VALUES (\'a\');\n', encoding="utf-8")
    proc = run(["--dump", str(dump), "--tables", "lessons,lesson_source",
                "--out", str(tmp_path / "tables")])
    assert proc.returncode == 2
    assert "produced no statements" in proc.stderr, (
        "an empty import restores nothing and still succeeds — the splitter must refuse it")


def test_a_truncated_dump_is_refused(tmp_path):
    dump = tmp_path / "db.sql"
    dump.write_text('INSERT INTO "lessons" VALUES (\'a\'\n', encoding="utf-8")
    proc = run(["--dump", str(dump), "--tables", "lessons", "--out", str(tmp_path / "tables")])
    assert proc.returncode == 2 and "truncated" in proc.stderr


def test_missing_or_empty_dump_is_refused(tmp_path):
    proc = run(["--dump", str(tmp_path / "nope.sql"), "--tables", "lessons",
                "--out", str(tmp_path / "t")])
    assert proc.returncode == 2
    empty = tmp_path / "empty.sql"
    empty.write_text("", encoding="utf-8")
    proc = run(["--dump", str(empty), "--tables", "lessons", "--out", str(tmp_path / "t")])
    assert proc.returncode == 2


def test_the_split_preserves_the_bytes_of_every_statement():
    # The split files together must carry every requested INSERT unchanged — a splitter that
    # "normalises" anything would silently alter a lesson body before it is restored.
    from scripts.d1_dump_split import split
    rows = ["'line one\n); trap\nline three'", "'it''s'", "'plain'"]
    text = "".join(f'INSERT INTO "lessons" VALUES (\'l{i}\', {v});\n' for i, v in enumerate(rows))
    sql, count = split(text, ["lessons"])["lessons"]
    assert count == 3
    for v in rows:
        assert v in sql
    # split again: the split output must split identically (idempotent statement boundaries)
    again, count2 = split(sql, ["lessons"])["lessons"]
    assert count2 == 3 and hashlib.sha256(again.encode()).hexdigest() == hashlib.sha256(sql.encode()).hexdigest()

def test_optional_tables_absent_are_written_empty_without_failing(tmp_path):
    dump = tmp_path / "db.sql"
    dump.write_text('INSERT INTO "lessons" VALUES (\'a\');\n', encoding="utf-8")
    proc = run(["--dump", str(dump), "--tables", "lessons",
                "--optional-tables", "lesson_revisions,lesson_audit_log",
                "--out", str(tmp_path / "tables")])
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "tables" / "lessons.sql").read_text(
        encoding="utf-8").count("INSERT") == 1
    for table in ("lesson_revisions", "lesson_audit_log"):
        assert (tmp_path / "tables" / f"{table}.sql").read_bytes() == b""
    assert "lesson_revisions: 0 statements" in proc.stdout


def test_optional_tables_present_are_split_and_required_ones_still_fail(tmp_path):
    dump = tmp_path / "db.sql"
    dump.write_text(
        'INSERT INTO "lessons" VALUES (\'a\');\n'
        'INSERT INTO "lesson_revisions" VALUES (\'r\');\n', encoding="utf-8")
    proc = run(["--dump", str(dump), "--tables", "lessons,lesson_source",
                "--optional-tables", "lesson_revisions",
                "--out", str(tmp_path / "tables")])
    assert proc.returncode == 2 and "lesson_source" in proc.stderr
    proc = run(["--dump", str(dump), "--tables", "lessons",
                "--optional-tables", "lesson_revisions",
                "--out", str(tmp_path / "tables")])
    assert proc.returncode == 0, proc.stderr
    assert (tmp_path / "tables" / "lesson_revisions.sql").read_text(
        encoding="utf-8").count("INSERT") == 1
