#!/usr/bin/env python3
"""Stage 3 #3: the site/data generators consume the verified D1 snapshot, not Git ``lessons/``."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from d1_snapshot_fixture import build_test_snapshot, sources_from_lessons_dir  # noqa: E402
from scripts import build_lesson_pages as blp  # noqa: E402
from scripts import d1_lesson_snapshot as d1snap  # noqa: E402
from scripts.benchmarks import evidence_distribution as ed  # noqa: E402
from scripts import export_d1_snapshots as es  # noqa: E402
from scripts import export_okf as okf  # noqa: E402
from scripts import gen_ranking_snapshot as grs  # noqa: E402
from scripts import sync_lesson_count as slc  # noqa: E402
from scripts import update_lessons_json as ulj  # noqa: E402


def _lesson(title: str, domain: str, level: str) -> str:
    return (
        "---\n"
        f'title: "{title}"\n'
        f'domain: "{domain}"\n'
        'tags: ["d1", "snapshot"]\n'
        f'evidence_level: "{level}"\n'
        f'summary: "Snapshot-fixture summary for {title}."\n'
        "---\n\n"
        "## Problem\n\nSnapshot body paragraph for the D1 projection test.\n\n"
        "## Root Cause\n\nGit must not be the source here.\n\n"
        "## Fix\n\nRead the verified D1 snapshot tree.\n\n"
        "## Verification\n\nCompare the generated lesson set with the snapshot projection.\n"
    )


def _fixture_snapshot(tmp_path: Path) -> Path:
    lessons_root = tmp_path / "source" / "lessons"
    (lessons_root / "core").mkdir(parents=True)
    (lessons_root / "contrib").mkdir(parents=True)
    (lessons_root / "core" / "alpha.md").write_text(
        _lesson("Alpha D1 lesson", "devops", "E2"), encoding="utf-8")
    (lessons_root / "contrib" / "beta.md").write_text(
        _lesson("Beta D1 lesson", "python", "E0"), encoding="utf-8")
    snapshot = tmp_path / "snapshot"
    build_test_snapshot(lessons_root, snapshot, repo_root=tmp_path / "source")
    return snapshot


def test_update_lessons_json_writes_the_snapshot_projection_byte_for_byte(tmp_path, monkeypatch):
    snapshot = _fixture_snapshot(tmp_path)
    out_root = tmp_path / "out"
    canonical = out_root / "data" / "lessons.json"
    docs_copy = out_root / "docs" / "data" / "lessons.json"
    monkeypatch.setattr(ulj, "OUTPUT", canonical)
    monkeypatch.setattr(ulj, "PUBLISHED_INDEX", canonical)
    monkeypatch.setattr(ulj, "DOCS_INDEX", docs_copy)
    monkeypatch.setattr(ulj, "refresh_lesson_count_markers", lambda count: None)
    monkeypatch.setattr(ulj, "refresh_llms_full", lambda: False)
    monkeypatch.setenv("MISAKANET_LESSONS_INDEX", str(canonical))
    monkeypatch.delenv(es.CORPUS_DIR_ENV, raising=False)

    assert ulj.main(["--corpus-dir", str(snapshot)]) == 0
    assert canonical.read_bytes() == (snapshot / "lessons.json").read_bytes()
    assert docs_copy.read_bytes() == (snapshot / "lessons.json").read_bytes()
    generated = json.loads(canonical.read_text(encoding="utf-8"))
    projected = json.loads((snapshot / "lessons.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in generated] == [row["id"] for row in projected]
    assert generated == projected
    lite = json.loads(docs_copy.with_name("lessons-lite.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in lite] == [row["id"] for row in projected]


def test_site_generators_use_only_the_snapshot_corpus(tmp_path):
    snapshot = _fixture_snapshot(tmp_path)
    projected = json.loads((snapshot / "lessons.json").read_text(encoding="utf-8"))
    ids = [row["id"] for row in projected]

    # pages: one page per projected lesson, and the body comes from the snapshot text
    files, slugs = blp.plan_with_slugs(
        json.loads(json.dumps(projected)), known_slugs={}, root=tmp_path / "out",
        corpus_root=snapshot)
    page_slugs = {p.split("/")[2] for p in files if p.startswith("docs/lessons/")}
    assert {slugs[i] for i in ids} == page_slugs
    assert "Snapshot body paragraph for the D1 projection test." in files[
        f"docs/lessons/{slugs['alpha']}/index.html"]

    # evidence distribution + OKF export agree with the snapshot projection count
    counts = ed.collect(corpus_root=snapshot)
    assert sum(counts.values()) == len(projected)
    assert counts["E2"] == 1 and counts["E0"] == 1
    records = okf.build_records(corpus_root=snapshot)
    assert len(records) == len(projected)
    assert {r["path"] for r in records} == {f"lessons/{r['url'][len('lessons/'):]}"
                                           for r in projected}

    # ranking loads the same snapshot tree (no engine global REPO corpus / cache read)
    docs = grs._load_pinned_docs(snapshot)
    assert len(docs) == len(projected)
    assert grs.corpus_fingerprint(docs, snapshot).startswith("sha256:")

    # sync_lesson_count can read the snapshot's rich projection explicitly
    assert slc.canonical_count(REPO, index_path=snapshot / "lessons.json") == len(projected)


def test_generators_fail_closed_on_an_unmarked_git_tree(tmp_path, monkeypatch):
    fake_git_root = tmp_path / "repo"
    (fake_git_root / "lessons" / "core").mkdir(parents=True)
    (fake_git_root / "lessons" / "core" / "ghost.md").write_text(
        _lesson("Ghost Git-only lesson", "ops", "E1"), encoding="utf-8")
    monkeypatch.delenv(es.CORPUS_DIR_ENV, raising=False)
    out = tmp_path / "lessons.json"
    monkeypatch.setattr(ulj, "OUTPUT", out)
    assert ulj.main(["--corpus-dir", str(fake_git_root)]) == 2
    assert not out.exists(), "a Git-shaped tree without a snapshot manifest must not be read"

    # Even with a failing D1 read and the Git tree present, there is no implicit fallback.
    monkeypatch.setattr(es, "fetch_source_rows", lambda *a, **k: (_ for _ in ()).throw(
        es.SnapshotExportError("D1 unavailable")))
    assert ulj.main([]) == 2
    assert not out.exists()
    assert not (fake_git_root / "data" / "lessons.json").exists()


def test_the_two_snapshot_manifests_are_interchangeable(tmp_path):
    """#7414 (d1_lesson_snapshot) and #7415 (site corpus) read each other's snapshot layout."""
    # #7414 writer -> #7415 reader
    lessons_root = tmp_path / "source" / "lessons"
    (lessons_root / "core").mkdir(parents=True)
    (lessons_root / "core" / "interop.md").write_text(
        _lesson("Interop D1 lesson", "devops", "E1"), encoding="utf-8")
    sources = sources_from_lessons_dir(lessons_root, tmp_path / "source")
    from_7414 = tmp_path / "from-7414"
    snap = d1snap.snapshot_from_sources(sources, origin="test-interop")
    d1snap.write_snapshot(snap, from_7414)
    assert (from_7414 / "manifest.json").is_file()
    assert (from_7414 / "snapshot-manifest.json").is_file()
    assert es.verify_snapshot(from_7414)["rows"] == 1
    with es.open_corpus_snapshot(str(from_7414)) as root:
        assert root == from_7414

    # #7415 writer -> #7414 reader
    from_7415 = tmp_path / "from-7415"
    es.write_snapshot_bundle(sources, from_7415)
    loaded = d1snap.load_snapshot_dir(from_7415)
    assert loaded.files == snap.files
    assert loaded.entries == snap.entries
    assert d1snap.load_snapshot(str(from_7415)).entries == snap.entries


def test_publish_dist_hands_the_d1_snapshot_to_the_site_generators():
    """The merged #7414 publisher must feed #7415's snapshot-requiring site scripts."""
    text = (REPO / ".github" / "workflows" / "publish-dist.yml").read_text(encoding="utf-8")
    assert "MISAKANET_D1_CORPUS_DIR" in text
    for script in ("update_lessons_json.py", "build_lesson_pages.py", "export_okf.py",
                   "gen_ranking_snapshot.py"):
        assert f"python3 scripts/{script} --corpus-dir \"$SNAPSHOT_DIR\"" in text, script
    assert "scripts/d1_lesson_snapshot.py" in text
    assert "scripts/rebuild_lessons_index.py --snapshot-dir" in text
