#!/usr/bin/env python3
"""Tests for scripts/audit_git_d1_lossless.py (Stage 1 B1: Git -> D1 lossless audit)."""
from __future__ import annotations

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


def test_clean_lesson_is_byte_lossless_against_its_d1_row(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    path = _write(root, "core/clean.md", CLEAN_TEXT)
    row = _row(path)
    assert row["frontmatter"] == CLEAN_FM, "fixture must match the normalised frontmatter byte-for-byte"

    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    report = audit.audit(root, {"clean": row})
    assert report["summary"]["blocking"] == 0
    assert report["blocking_ids"] == []
    for name in audit.BLOCKING_CATEGORIES:
        assert report["categories"][name] == []
    assert report["categories"]["d1_only"] == []


def test_reports_each_loss_category(monkeypatch, tmp_path):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    clean = _write(root, "core/clean.md", CLEAN_TEXT)
    _write(root, "core/missing.md", CLEAN_TEXT.replace("Clean lesson", "Missing"))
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
    _write(root, "en/clean.md", CLEAN_TEXT)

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

    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    report = audit.audit(root, rows)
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

    expected_blocking = sorted({i for name in audit.BLOCKING_CATEGORIES for i in cats[name]})
    assert report["blocking_ids"] == expected_blocking
    assert report["summary"]["blocking"] == len(expected_blocking)
    # clean and ghost are not blocking; "ghost" is only a warning (d1_only).
    assert "clean" not in report["blocking_ids"]
    assert "ghost" not in report["blocking_ids"]

    # Deterministic serialisation: running the audit again yields identical bytes.
    payload1 = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True)
    payload2 = json.dumps(audit.audit(root, rows), ensure_ascii=False, indent=2, sort_keys=True)
    assert payload1 == payload2


def test_cli_writes_deterministic_report_and_exit_codes(monkeypatch, tmp_path, capsys):
    root = tmp_path / "lessons"
    monkeypatch.setattr(sync, "REPO", tmp_path)
    clean = _write(root, "core/clean.md", CLEAN_TEXT)
    row = _row(clean)
    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: {"clean": row, "ghost": {"id": "ghost"}})

    report_path = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py", "--report", str(report_path)])
    assert audit.main() == 0
    first = report_path.read_bytes()
    assert json.loads(first)["summary"]["blocking"] == 0
    assert audit.main() == 0
    assert report_path.read_bytes() == first, "two runs with identical inputs must be byte-identical"

    # A blocking finding flips the exit code to 1.
    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: {})
    assert audit.main() == 1
    assert json.loads(report_path.read_text(encoding="utf-8"))["categories"]["missing_in_d1"] == ["clean"]


def test_cli_returns_2_when_d1_or_corpus_is_unreadable(monkeypatch, tmp_path, capsys):
    root = tmp_path / "lessons"
    _write(root, "core/clean.md", CLEAN_TEXT)
    monkeypatch.setattr(audit, "LESSONS_DIR", root)
    monkeypatch.setattr(audit, "fetch_d1_lessons", lambda db: None)
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py"])
    assert audit.main() == 2
    assert "could not read D1 lessons" in capsys.readouterr().err

    monkeypatch.setattr(audit, "LESSONS_DIR", tmp_path / "missing")
    monkeypatch.setattr(sys, "argv", ["audit_git_d1_lossless.py"])
    assert audit.main() == 2
    assert "lessons directory is missing" in capsys.readouterr().err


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
