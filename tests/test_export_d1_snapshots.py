#!/usr/bin/env python3
"""Stage 3 G4: D1 lesson_source -> rich/lite fallback snapshots, fail-closed."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import export_d1_snapshots as es  # noqa: E402

BODY = "\n\n## Problem\n\nA downstream build read a stale fallback snapshot.\n\n## Root Cause\n\nThe export was assembled from Git instead of the serving archive.\n\n## Fix\n\nRead D1 lesson_source, verify every source hash, and publish the projected JSON.\n\n## Verification\n\nRun the export against a fixture archive and compare the served bytes.\n"


def _text(title: str = "Fixture snapshot lesson") -> str:
    fm = (
        'title: "' + title + '"\n'
        'domain: "devops"\n'
        'tags:\n  - "snapshot"\n'
        'evidence_level: "E1"\n'
        'summary: "A fixture lesson for the D1 snapshot exporter."\n'
    )
    return "---\n" + fm + "\n---" + BODY


def _row(path: str, title: str = "Fixture snapshot lesson") -> dict:
    # Deliberately match the lesson_source split: body starts after the closing ---.
    text = _text(title)
    fm = text.split("\n---", 1)[0][4:]
    body = text[text.index("\n---") + 4:]
    return {
        "path": path,
        "content_full": body,
        "frontmatter_raw": fm,
        "has_frontmatter": 1,
        "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def test_projects_d1_source_rows_to_rich_and_lite_snapshots(tmp_path):
    sources = {
        "lessons/core/snapshot-fixture.md": _row("lessons/core/snapshot-fixture.md"),
    }
    summary = es.write_snapshots(sources, tmp_path)
    assert summary["source_rows"] == 1 and summary["lessons"] == 1 and summary["lite"] == 1
    rich = json.loads((tmp_path / "lessons.json").read_text(encoding="utf-8"))
    lite = json.loads((tmp_path / "lessons-lite.json").read_text(encoding="utf-8"))
    assert rich[0]["id"] == "snapshot-fixture"
    assert rich[0]["title"] == "Fixture snapshot lesson"
    assert rich[0]["domain"] == "devops"
    assert rich[0]["url"] == "lessons/core/snapshot-fixture.md"
    assert lite == [{
        "id": "snapshot-fixture",
        "title": "Fixture snapshot lesson",
        "summary": "A fixture lesson for the D1 snapshot exporter.",
        "domain": "devops",
        "tags": ["snapshot"],
        "evidence_level": "E1",
        "url": "lessons/core/snapshot-fixture.md",
    }]


def test_a_sha_mismatch_fails_closed_and_writes_nothing(tmp_path):
    sources = {
        "lessons/core/snapshot-fixture.md": {
            **_row("lessons/core/snapshot-fixture.md"),
            "source_sha256": "0" * 64,
        },
    }
    with pytest.raises(es.SnapshotExportError, match="source_sha256 mismatch"):
        es.write_snapshots(sources, tmp_path)
    assert not (tmp_path / "lessons.json").exists()
    assert not (tmp_path / "lessons-lite.json").exists()


def test_fetch_rows_fails_closed_on_empty_or_missing_chunks():
    with pytest.raises(es.SnapshotExportError):
        es.fetch_source_rows("db", query=lambda db, sql: None)
    with pytest.raises(es.SnapshotExportError):
        es.fetch_source_rows("db", query=lambda db, sql: [])
    calls = []

    def missing_chunk(db, sql):
        calls.append(sql)
        if sql.strip() == "SELECT path FROM lesson_source":
            return [{"path": "lessons/core/a.md"}, {"path": "lessons/core/b.md"}]
        return []

    with pytest.raises(es.SnapshotExportError, match="missing"):
        es.fetch_source_rows("db", query=missing_chunk)


def test_a_non_lesson_source_path_is_refused():
    sources = {"docs/CI.md": _row("docs/CI.md")}
    with pytest.raises(es.SnapshotExportError, match="invalid lesson_source path"):
        es.write_snapshots(sources, REPO / "should-never-exist-snapshot-dir")
