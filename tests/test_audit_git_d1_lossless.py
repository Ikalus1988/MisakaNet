#!/usr/bin/env python3
"""Tests for scripts/audit_git_d1_lossless.py (Stage 1 B1: Git -> D1 lossless audit)."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

import scripts.audit_git_d1_lossless as audit
import scripts.sync_lessons_to_d1 as sync

# A raw frontmatter block that is byte-identical to what sync.parse_lesson normalises it to.
CLEAN_FM = '{"domain": "testing", "title": "Clean lesson", "evidence_level": "E0"}'
CLEAN_TEXT = (
    "---\n"
    f"{CLEAN_FM}\n"
    "---\n"
    "# Clean lesson\n\n"
    "## Problem\nsmall\n\n## Root Cause\ncause\n\n## Solution\nfix\n\n## Verification\nrun\n"
)
YAML_TEXT = (
    "---\n"
    'domain: "testing"\n'
    'title: "YAML lesson"\n'
    "---\n"
    "# YAML\n\n## Problem\nsmall\n"
)


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _row(path: Path) -> dict:
    lesson = sync.parse_lesson(path)
    assert lesson is not None
    return dict(lesson)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _source_rows(repo_root: Path, paths: list[Path]) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for path in paths:
        rel = path.relative_to(repo_root).as_posix()
        text = path.read_text(encoding="utf-8")
        out[rel] = {"path": rel, "source_sha256": _sha(text)}
    return out


def test_clean_lesson_is_byte_lossless_against_its_d1_row(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    path = _write(root, "core/clean.md", CLEAN_TEXT)
    row = _row(path)
    assert row["frontmatter"] == CLEAN_FM, "fixture must match the normalised frontmatter byte-for-byte"
    sources = _source_rows(tmp_path, [path])

    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    report = audit.audit(root, {"clean": row}, sources)
    assert report["summary"]["blocking"] == 0
    assert report["blocking_ids"] == []
    for name in (*audit.BLOCKING_CATEGORIES, *audit.LEGACY_CATEGORIES):
        assert report["categories"][name] == []
    assert report["categories"]["d1_only"] == []


def test_reports_each_loss_category(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    clean = _write(root, "core/clean.md", CLEAN_TEXT)
    missing = _write(root, "core/missing.md", CLEAN_TEXT.replace("Clean lesson", "Missing"))
    yaml_lesson = _write(root, "core/yaml-lesson.md", YAML_TEXT)
    long_lesson = _write(
        root, "core/long-lesson.md",
        CLEAN_TEXT.replace("## Problem\nsmall", "## Problem\n" + "x" * 30050),
    )
    long_section = _write(
        root, "core/long-section.md",
        CLEAN_TEXT.replace("## Problem\nsmall", "## Problem\n" + "y" * 2100),
    )
    drift = _write(root, "core/drift.md", CLEAN_TEXT.replace("Clean lesson", "Drift lesson"))
    # Duplicate stem under a mirror dir: canonical keeps core/clean.md, en/clean.md is excluded.
    mirror = _write(root, "en/clean.md", CLEAN_TEXT)

    rows = {
        "clean": _row(clean),
        "yaml-lesson": _row(yaml_lesson),
        "long-lesson": _row(long_lesson),
        "long-section": _row(long_section),
        "drift": _row(drift),
        "ghost": {"id": "ghost", "content_md": "", "frontmatter": ""},
    }
    rows["drift"]["content_md"] = "edited directly in D1"
    rows["drift"]["frontmatter"] = "{}"
    sources = _source_rows(tmp_path, [
        clean, missing, yaml_lesson, long_lesson, long_section, drift, mirror,
    ])

    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    report = audit.audit(root, rows, sources)
    cats = report["categories"]
    assert cats["missing_in_d1"] == ["missing"]
    assert "long-lesson" in cats["content_truncated"]
    assert "long-section" in cats["section_truncated"]
    assert "long-lesson" in cats["section_truncated"]
    assert "yaml-lesson" in cats["frontmatter_reserialized"]
    assert cats["content_mismatch"] == ["drift"]
    assert cats["frontmatter_mismatch"] == ["drift"]
    assert cats["not_in_canonical"] == ["en/clean.md"]
    assert cats["d1_only"] == ["ghost"]
    assert cats["missing_in_lesson_source"] == []
    assert cats["source_sha256_mismatch"] == []

    # Lesson-source coverage is complete, so all the legacy projection losses are informational.
    expected_blocking = sorted({i for name in audit.BLOCKING_CATEGORIES for i in cats[name]})
    assert expected_blocking == []
    assert report["blocking_ids"] == []
    assert report["summary"]["blocking"] == 0
    assert report["summary"]["blocking_counts"] == {
        "missing_in_lesson_source": 0,
        "source_sha256_mismatch": 0,
    }
    # clean and ghost are not blocking; "ghost" is only a warning (d1_only).
    assert "clean" not in report["blocking_ids"]
    assert "ghost" not in report["blocking_ids"]
    # Legacy counts remain visible in the report.
    assert report["summary"]["category_counts"]["frontmatter_reserialized"] >= 1
    assert report["summary"]["category_counts"]["not_in_canonical"] == 1

    # Deterministic serialisation: running the audit again yields identical bytes.
    payload1 = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    payload2 = json.dumps(audit.audit(root, rows, sources), ensure_ascii=False, indent=2, sort_keys=True)
    assert payload1 == payload2


def test_lesson_source_archive_makes_projection_losses_informational(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    yaml_lesson = _write(root, "core/yaml-lesson.md", YAML_TEXT)
    mirror = _write(root, "en/yaml-lesson.md", YAML_TEXT)
    rows = {"yaml-lesson": _row(yaml_lesson)}
    sources = _source_rows(tmp_path, [yaml_lesson, mirror])

    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    report = audit.audit(root, rows, sources)
    cats = report["categories"]
    assert cats["frontmatter_reserialized"] == ["yaml-lesson"]
    assert cats["not_in_canonical"] == ["en/yaml-lesson.md"]
    assert cats["missing_in_lesson_source"] == []
    assert cats["source_sha256_mismatch"] == []
    assert report["blocking_ids"] == []
    assert report["summary"]["blocking"] == 0


def test_cli_writes_deterministic_report_and_exit_codes(monkeypatch, tmp_path, capsys):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    clean = _write(root, "core/clean.md", CLEAN_TEXT)
    row = _row(clean)
    sources = _source_rows(tmp_path, [clean])
    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: {"clean": row, "ghost": {"id": "ghost"}})
    monkeypatch.setattr(audit, "fetch_d1_sources", lambda db: sources)

    report_path = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py", "--report", str(report_path)])
    assert audit.main() == 0
    first = report_path.read_bytes()
    assert json.loads(first)["summary"]["blocking"] == 0
    assert audit.main() == 0
    assert report_path.read_bytes() == first, "two runs with identical inputs must be byte-identical"

    # A blocking lesson_source gap flips the exit code to 1.
    monkeypatch.setattr(audit, "fetch_d1_sources", lambda db: {})
    assert audit.main() == 1
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["summary"]["blocking"] == 1
    assert report["blocking_ids"] == ["lessons/core/clean.md"]
    assert report["categories"]["missing_in_lesson_source"] == ["lessons/core/clean.md"]


def test_missing_lesson_source_row_is_blocking_and_exits_1(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    clean = _write(root, "core/clean.md", CLEAN_TEXT)
    row = _row(clean)
    monkeypatch.setattr(audit, "LESSONS_DIR", root)

    report = audit.audit(root, {"clean": row}, {})
    assert report["categories"]["missing_in_lesson_source"] == ["lessons/core/clean.md"]
    assert report["blocking_ids"] == ["lessons/core/clean.md"]
    assert report["summary"]["blocking"] == 1
    assert report["summary"]["blocking_counts"]["missing_in_lesson_source"] == 1

    report_path = tmp_path / "report.json"
    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: {"clean": row})
    monkeypatch.setattr(audit, "fetch_d1_sources", lambda db: {})
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py", "--report", str(report_path)])
    assert audit.main() == 1
    assert json.loads(report_path.read_text(encoding="utf-8"))["blocking_ids"] == ["lessons/core/clean.md"]


def test_source_sha256_mismatch_is_blocking_and_exits_1(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    clean = _write(root, "core/clean.md", CLEAN_TEXT)
    row = _row(clean)
    bad_sources = {
        "lessons/core/clean.md": {"path": "lessons/core/clean.md", "source_sha256": "0" * 64},
    }
    monkeypatch.setattr(audit, "LESSONS_DIR", root)

    report = audit.audit(root, {"clean": row}, bad_sources)
    assert report["categories"]["missing_in_lesson_source"] == []
    assert report["categories"]["source_sha256_mismatch"] == ["lessons/core/clean.md"]
    assert report["blocking_ids"] == ["lessons/core/clean.md"]
    assert report["summary"]["blocking"] == 1
    assert report["summary"]["blocking_counts"]["source_sha256_mismatch"] == 1

    report_path = tmp_path / "report.json"
    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: {"clean": row})
    monkeypatch.setattr(audit, "fetch_d1_sources", lambda db: bad_sources)
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py", "--report", str(report_path)])
    assert audit.main() == 1
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["categories"]["source_sha256_mismatch"] == ["lessons/core/clean.md"]


def test_mirror_in_lesson_source_is_not_blocking_but_missing_mirror_is(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    clean = _write(root, "core/clean.md", CLEAN_TEXT)
    mirror = _write(root, "en/clean.md", CLEAN_TEXT)
    rows = {"clean": _row(clean)}
    monkeypatch.setattr(audit, "LESSONS_DIR", root)

    complete = _source_rows(tmp_path, [clean, mirror])
    ok_report = audit.audit(root, rows, complete)
    assert ok_report["categories"]["not_in_canonical"] == ["en/clean.md"]
    assert ok_report["categories"]["missing_in_lesson_source"] == []
    assert ok_report["summary"]["blocking"] == 0

    canonical_only = _source_rows(tmp_path, [clean])
    bad_report = audit.audit(root, rows, canonical_only)
    assert bad_report["categories"]["missing_in_lesson_source"] == ["lessons/en/clean.md"]
    assert bad_report["categories"]["not_in_canonical"] == ["en/clean.md"]
    assert bad_report["blocking_ids"] == ["lessons/en/clean.md"]
    assert bad_report["summary"]["blocking"] == 1


def test_cli_returns_2_when_d1_or_corpus_is_unreadable(monkeypatch, tmp_path, capsys):
    root = tmp_path / "lessons"
    _write(root, "core/clean.md", CLEAN_TEXT)
    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    monkeypatch.setattr(audit, "fetch_d1_sources", lambda db: {})
    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: None)
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py"])
    assert audit.main() == 2
    assert "could not read D1 lessons" in capsys.readouterr().err

    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: {})
    monkeypatch.setattr(audit, "fetch_d1_sources", lambda db: None)
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py"])
    assert audit.main() == 2
    assert "could not read D1 lesson_source" in capsys.readouterr().err

    monkeypatch.setattr(audit, "LESSONS_DIR", tmp_path / "missing")
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py"])
    assert audit.main() == 2
    assert "lessons directory is missing" in capsys.readouterr().err


def test_cli_exits_2_when_d1_query_fails_reading_lesson_source(monkeypatch, tmp_path, capsys):
    root = tmp_path / "lessons"
    _write(root, "core/clean.md", CLEAN_TEXT)
    monkeypatch.setattr(audit, "LESSONS_DIR", root)

    def fake_query(db, sql, **kwargs):
        if "FROM lesson_source" in sql:
            return None
        if sql == "SELECT id FROM lessons":
            return [{"id": "clean"}]
        return [{"id": "clean"}]

    monkeypatch.setattr(audit, "d1_query", fake_query)
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py"])
    assert audit.main() == 2
    assert "could not read D1 lesson_source" in capsys.readouterr().err


def test_fetch_d1_lessons_chunks_and_fails_closed(monkeypatch):
    ids = [f"l{i:03d}" for i in range(101)]
    queries: list[str] = []

    def fake_query(db, sql, **kwargs):
        queries.append(sql)
        if sql == "SELECT id FROM lessons":
            return [{"id": i} for i in ids]
        assert "WHERE id IN (" in sql
        quoted = sql.split("WHERE id IN (", 1)[1].rstrip(")")
        chunk_ids = [p.strip().strip("'") for p in quoted.split(",")]
        return [{"id": i, "content_md": "x"} for i in chunk_ids]

    monkeypatch.setattr(audit, "d1_query", fake_query)
    rows = audit.fetch_d1_lessons("db")
    assert set(rows) == set(ids)
    assert len(queries) == 3, "1 id query + 2 chunks (100 + 1)"
    chunk_sizes = [len(q.split("WHERE id IN (")[1].split(",")) for q in queries[1:]]
    assert chunk_sizes == [100, 1]

    monkeypatch.setattr(audit, "d1_query", lambda db, sql, **kw: None)
    assert audit.fetch_d1_lessons("db") is None

    def fail_chunk(db, sql, **kwargs):
        if sql == "SELECT id FROM lessons":
            return [{"id": "a"}]
        return None

    monkeypatch.setattr(audit, "d1_query", fail_chunk)
    assert audit.fetch_d1_lessons("db") is None


def test_fetch_d1_sources_reads_path_and_sha_and_fails_closed(monkeypatch):
    queries: list[str] = []

    def fake_query(db, sql, **kwargs):
        queries.append(sql)
        assert sql == "SELECT path, source_sha256 FROM lesson_source"
        return [
            {"path": "lessons/core/a.md", "source_sha256": "aaa"},
            {"path": "lessons/en/a.md", "source_sha256": "bbb"},
            {"path": "", "source_sha256": "ignored"},
        ]

    monkeypatch.setattr(audit, "d1_query", fake_query)
    rows = audit.fetch_d1_sources("db")
    assert rows == {
        "lessons/core/a.md": {"path": "lessons/core/a.md", "source_sha256": "aaa"},
        "lessons/en/a.md": {"path": "lessons/en/a.md", "source_sha256": "bbb"},
    }
    assert queries == ["SELECT path, source_sha256 FROM lesson_source"]

    monkeypatch.setattr(audit, "d1_query", lambda db, sql, **kw: None)
    assert audit.fetch_d1_sources("db") is None


def test_legacy_categories_no_longer_drive_blocking(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    yaml_lesson = _write(root, "core/yaml-lesson.md", YAML_TEXT)
    sources = _source_rows(tmp_path, [yaml_lesson])
    monkeypatch.setattr(audit, "LESSONS_DIR", root)

    # Missing from the `lessons` projection entirely, but archived in lesson_source.
    report = audit.audit(root, {}, sources)
    assert report["categories"]["missing_in_d1"] == ["yaml-lesson"]
    assert report["categories"]["frontmatter_reserialized"] == ["yaml-lesson"]
    assert report["categories"]["not_in_canonical"] == []
    assert report["blocking_ids"] == []
    assert report["summary"]["blocking"] == 0
