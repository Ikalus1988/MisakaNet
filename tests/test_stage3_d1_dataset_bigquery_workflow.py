#!/usr/bin/env python3
"""Stage 3 #4: the dataset publisher builds from D1, deploys locked Wrangler, verifies before latest."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml", reason="PyYAML reads the workflow's steps")

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "publish-dataset.yml"


def _doc():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _job():
    return _doc()["jobs"]["publish"]


def _steps():
    return _job()["steps"]


def _runs():
    return [str(step.get("run") or "") for step in _steps()]


def test_it_stays_scheduled_manual_and_unattended():
    doc = _doc()
    triggers = doc.get("on") or doc.get(True) or {}
    assert "schedule" in triggers and "workflow_dispatch" in triggers
    job = _job()
    assert job.get("environment") == "automation"
    assert job.get("timeout-minutes")
    assert doc.get("permissions", {}).get("contents") == "read"
    assert doc.get("concurrency", {}).get("group")


def test_it_installs_its_toolchain_and_locked_wrangler():
    text = WORKFLOW.read_text(encoding="utf-8")
    scripts = "\n".join(_runs())
    assert "setup-python" in text and "setup-node" in text
    assert "pyyaml" in text, "PyYAML is required for OKF frontmatter serialisation"
    assert "npm ci" in scripts, "the Wrangler version must come from package-lock.json"
    wrangler_lines = [line for line in scripts.splitlines()
                      if "wrangler" in line and "npx" in line and not line.lstrip().startswith("#")]
    assert wrangler_lines, "the publish step must use Wrangler"
    for line in wrangler_lines:
        assert "npx --no-install wrangler" in line, (
            f"`{line.strip()}` can resolve an unlisted Wrangler from the registry")


def test_it_exports_the_d1_snapshot_and_builds_the_bundle_from_it():
    scripts = "\n".join(_runs())
    assert "scripts/export_d1_snapshots.py" in scripts
    assert "--with-corpus" in scripts
    assert "dist/d1-snapshot" in scripts
    assert "scripts/build_dataset_bundle.py" in scripts
    assert "--corpus-dir dist/d1-snapshot" in scripts
    assert "data/okf/lessons.jsonl" not in scripts, (
        "the bundle must not be copied from tracked Git corpus artifacts")


def test_the_version_carries_the_d1_digest_so_same_sha_same_day_cannot_overwrite():
    scripts = "\n".join(_runs())
    version_lines = [line for line in scripts.splitlines()
                     if "VERSION=" in line and "GITHUB_SHA" in line]
    assert version_lines, "the version label line is missing"
    assert any(re.search(r"CORPUS_SHA|corpus_sha256|D1_SHA", line) for line in version_lines), (
        "a same-day rerun of the same commit against different D1 rows would overwrite the immutable "
        "v<date>-<sha>/ objects; the version must carry the D1 corpus digest")
    assert "corpus_sha256" in scripts


def test_it_verifies_the_remote_manifest_against_d1_before_switching_latest():
    steps = _steps()
    names = [str(step.get("name") or "") for step in steps]
    verify_idx = next((i for i, name in enumerate(names)
                       if "Verify" in name and "latest" not in name.lower()
                       and "manifest" in name.lower()), None)
    latest_idx = next((i for i, name in enumerate(names)
                       if "Point" in name and "latest" in name), None)
    assert verify_idx is not None and latest_idx is not None
    assert verify_idx < latest_idx, (
        "the remote manifest must be compared with the local/D1 manifest before `latest` moves")
    verify_run = str(steps[verify_idx].get("run") or "")
    for needle in ("snapshot-manifest.json", "manifest.json", "corpus_sha256", "counts", '"files"'):
        assert needle in verify_run, needle
    assert "remote" in verify_run.lower()


def test_it_keeps_immutable_version_objects_and_a_short_lived_latest_pointer():
    scripts = "\n".join(_runs())
    assert "max-age=31536000, immutable" in scripts
    assert "latest.json" in scripts
    assert "manifest.json" in scripts
