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


def _bundle_sources() -> dict:
    return {
        "lessons/core/alpha.md": _row("lessons/core/alpha.md", "Alpha snapshot lesson"),
        "lessons/contrib/beta.md": _row("lessons/contrib/beta.md", "Beta snapshot lesson"),
        "lessons/en/alpha.md": _row("lessons/en/alpha.md", "Alpha mirror lesson"),
    }


def test_snapshot_bundle_materializes_corpus_and_matches_projection_bytes(tmp_path):
    """The site/data snapshot carries the verified lessons/ tree plus the same rich/lite bytes."""
    sources = _bundle_sources()
    bundle = tmp_path / "bundle"
    summary = es.write_snapshot_bundle(sources, bundle)
    assert summary["source_rows"] == 3 and summary["corpus_files"] == 3
    assert summary["lessons"] == 2 and summary["lite"] == 2
    for raw in sources:
        assert (bundle / raw).is_file(), raw
    manifest = es.verify_snapshot(bundle)
    assert manifest["source"] == "d1:lesson_source" and manifest["rows"] == 3
    assert manifest["lessons"] == 2 and manifest["lite"] == 2

    snapshots = tmp_path / "snapshots"
    es.write_snapshots(sources, snapshots)
    assert (bundle / "lessons.json").read_bytes() == (snapshots / "lessons.json").read_bytes()
    assert (bundle / "lessons-lite.json").read_bytes() == (snapshots / "lessons-lite.json").read_bytes()


def test_verify_snapshot_refuses_a_tampered_or_unmarked_tree(tmp_path):
    sources = _bundle_sources()
    bundle = tmp_path / "bundle"
    es.write_snapshot_bundle(sources, bundle)
    assert es.verify_snapshot(bundle)["rows"] == 3

    target = bundle / "lessons/core/alpha.md"
    target.write_text(target.read_text(encoding="utf-8") + "tampered\n", encoding="utf-8")
    with pytest.raises(es.SnapshotExportError, match="corpus_sha256 mismatch"):
        es.verify_snapshot(bundle)

    # A plain Git-shaped lessons/ directory carries no manifest and must be refused, never read.
    git_like = tmp_path / "git-like"
    (git_like / "lessons/core").mkdir(parents=True)
    (git_like / "lessons/core/present.md").write_text("---\ntitle: x\n---\nbody\n", encoding="utf-8")
    with pytest.raises(es.SnapshotExportError, match="not a D1 corpus snapshot"):
        es.verify_snapshot(git_like)


def test_open_snapshot_fails_closed_instead_of_falling_back_to_git(tmp_path, monkeypatch):
    git_like = tmp_path / "git-like"
    (git_like / "lessons/core").mkdir(parents=True)
    (git_like / "lessons/core/present.md").write_text("---\ntitle: x\n---\nbody\n", encoding="utf-8")
    monkeypatch.setenv(es.CORPUS_DIR_ENV, str(git_like))
    with pytest.raises(es.SnapshotExportError, match="not a D1 corpus snapshot"):
        with es.open_corpus_snapshot():
            pass

    monkeypatch.delenv(es.CORPUS_DIR_ENV)
    with pytest.raises(es.SnapshotExportError, match="could not read D1 lesson_source"):
        with es.open_corpus_snapshot(query=lambda db, sql: None):
            pass


def test_cli_with_corpus_writes_the_bundle(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(es, "fetch_source_rows", lambda db_name: _bundle_sources())
    out = tmp_path / "out"
    assert es.main(["--out-dir", str(out), "--with-corpus"]) == 0
    assert (out / "lessons/core/alpha.md").is_file()
    assert (out / es.SNAPSHOT_MANIFEST_NAME).is_file()
    assert es.verify_snapshot(out)["rows"] == 3
    assert "corpus_files" in capsys.readouterr().out
