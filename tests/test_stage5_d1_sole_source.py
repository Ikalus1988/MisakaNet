#!/usr/bin/env python3
"""Stage 5 (D1 sole source): the Git corpus and its generated content are gone.

These are shape tests over the final state, not a repeat of the freeze tests: the deleted paths must
stay absent, the persistent metadata that still lives on `main` must be readable, and the two
snapshot-driven publishers must actually be wired to the verified D1 snapshot.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML parses the workflows")

REPO = Path(__file__).resolve().parent.parent
WORKFLOWS = REPO / ".github" / "workflows"

sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "tests"))


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _scripts(document: dict) -> str:
    return "\n".join(
        str(step.get("run") or "")
        for job in document["jobs"].values()
        for step in job.get("steps", [])
    )


DELETED_CONTENT_DERIVED = (
    "lessons",
    "docs/lessons",
    "docs/topics",
    "data/lessons.json",
    "data/okf/lessons.jsonl",
    "docs/llms-full.txt",
    "docs/sitemap.xml",
    "docs/_redirects",
    "docs/.generated-pages.json",
    "docs/data/lessons.json",
    "docs/data/lessons-lite.json",
    "docs/data/feed.json",
    "docs/data/activity.json",
    "docs/data/activity-series.json",
    "tests/fixtures/ranking-snapshot.json",
)


@pytest.mark.parametrize("relative", DELETED_CONTENT_DERIVED)
def test_deleted_git_corpus_and_derived_artifacts_stay_absent(relative: str):
    assert not (REPO / relative).exists(), (
        f"{relative} is generated from the D1 snapshot only; Stage 5 deleted it from main and the "
        "required lesson-gate anti-backflow check rejects restoring it")


def test_dockerfile_copies_only_paths_that_exist():
    """Every COPY source in the Dockerfile must exist in the tree.

    Stage 5 deleted the Git ``lessons/`` corpus; a stale ``COPY lessons/ ./lessons/`` made the
    release container build fail after the merge instead of at PR time.
    """
    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    missing: list[tuple[str, str]] = []
    checked = 0
    for line in dockerfile.splitlines():
        stripped = line.strip()
        if not stripped.upper().startswith("COPY "):
            continue
        args = [tok for tok in stripped.split()[1:] if not tok.startswith("--")]
        assert len(args) >= 2, f"unexpected COPY line: {stripped!r}"
        for src in args[:-1]:
            if any(ch in src for ch in "*?["):
                continue
            checked += 1
            if not (REPO / src.rstrip("/")).exists():
                missing.append((stripped, src))
    assert checked > 0, "no COPY sources were checked"
    assert not missing, f"Dockerfile COPY sources are missing from the tree: {missing}"
    assert "COPY lessons" not in dockerfile


def test_persistent_sticky_slug_manifest_is_readable():
    from build_lesson_pages import STICKY_MANIFEST, load_slug_map, load_title_map

    manifest = json.loads((REPO / STICKY_MANIFEST).read_text(encoding="utf-8"))
    assert manifest["slugs"], "the persistent manifest carries no slugs"
    assert manifest["titles"], "the persistent manifest carries no titles"
    assert load_slug_map(REPO) == manifest["slugs"]
    assert load_title_map(REPO) == manifest["titles"]


def test_update_lesson_pages_manifest_writes_from_a_snapshot_only():
    from scripts.update_lesson_pages_manifest import build_manifest
    from tests.d1_snapshot_fixture import build_session_full_snapshot

    with tempfile.TemporaryDirectory() as tmp:
        snapshot = Path(tmp) / "snapshot"
        build_session_full_snapshot(snapshot)
        manifest = build_manifest(snapshot, root=REPO)
    assert manifest["generator"] == "scripts/build_lesson_pages.py"
    assert manifest["slugs"], "snapshot writer produced no slugs"
    assert set(manifest["slugs"]) == set(manifest["titles"])


def test_publish_dist_regenerates_everything_in_an_ephemeral_build():
    document = _load("publish-dist.yml")
    scripts = _scripts(document)
    triggers = document.get("on") or document.get(True) or {}
    assert "push" in triggers and "schedule" in triggers and "workflow_dispatch" in triggers
    for expected in (
        "scripts/d1_lesson_snapshot.py --out-dir",
        "scripts/update_lessons_json.py --corpus-dir",
        "scripts/build_lesson_pages.py --corpus-dir",
        "scripts/export_okf.py --corpus-dir",
        'scripts/sync_lesson_count.py --corpus-dir "$SNAPSHOT_DIR"',
        "scripts/rebuild_lessons_index.py --snapshot-dir",
        "scripts/gen_ranking_snapshot.py --corpus-dir",
        "scripts/build_llms_full.py",
        "scripts/build_feed.py",
        "scripts/sync_site_activity.py",
        "scripts/sync_activity_series.py",
    ):
        assert expected in scripts, f"publish-dist no longer runs {expected!r}"
    assert "activity.json activity-series.json" in scripts, (
        "the ephemeral publisher must seed fallback activity snapshots from the live site")
    assert "data/lesson-pages-manifest.json" in scripts
    assert "git push" not in scripts


def test_refresh_static_metadata_is_snapshot_driven_and_lands_through_the_lander():
    document = _load("refresh-static-metadata.yml")
    triggers = document.get("on") or document.get(True) or {}
    assert "schedule" in triggers and "workflow_dispatch" in triggers
    job = next(iter(document["jobs"].values()))
    assert job.get("environment") == "automation"
    scripts = _scripts(document)
    assert "scripts/export_d1_snapshots.py --out-dir dist/d1-snapshot --with-corpus" in scripts
    for expected in (
        "scripts/export_public_vocabulary.py --snapshot-dir dist/d1-snapshot",
        "scripts/benchmarks/evidence_distribution.py --corpus-dir dist/d1-snapshot --write docs/trust-semantics.md",
        "scripts/update_lesson_pages_manifest.py --snapshot-dir dist/d1-snapshot",
        "scripts/sync_lesson_count.py --corpus-dir dist/d1-snapshot",
        "scripts/ci/land_change.py",
        "--branch bot/static-metadata",
    ):
        assert expected in scripts, f"refresh-static-metadata no longer runs {expected!r}"
    assert "lessons/" not in scripts and "data/lessons.json" not in scripts, (
        "the metadata refresh must never write course content back to main")
