"""Negative/positive checks for the synthetic D1 snapshot fixture.

The session fixture in ``tests/conftest.py`` must never silently become an empty corpus (then every
offline test would pass vacuously), and it must not read the repository's Git ``lessons/`` tree.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

from d1_snapshot_fixture import (  # noqa: E402
    build_corpus_snapshot,
    build_session_snapshot,
    build_test_snapshot,
    repo_snapshot,
    synthetic_session_sources,
    synthetic_session_texts,
)


def test_synthetic_session_corpus_is_non_empty_and_carries_a_mirror():
    texts = synthetic_session_texts()
    sources = synthetic_session_sources()
    assert len(sources) == len(texts) > 0
    assert "lessons/core/alpha.md" in sources and "lessons/en/alpha.md" in sources
    snap = repo_snapshot()
    assert len(snap.entries) == len(sources) - 1  # the same-stem mirror is deduped
    ids = {entry["id"] for entry in snap.entries}
    assert {"alpha", "beta", "gamma", "delta", "epsilon"} <= ids


def test_empty_lessons_fixture_is_a_loud_failure(tmp_path):
    empty = tmp_path / "empty-lessons"
    empty.mkdir()
    with pytest.raises(AssertionError, match="zero lesson_source rows"):
        build_corpus_snapshot(empty, tmp_path / "snapshot")
    with pytest.raises(AssertionError, match="zero lesson_source rows"):
        build_test_snapshot(empty, tmp_path / "snapshot")

    missing = tmp_path / "does-not-exist"
    with pytest.raises(AssertionError, match="zero lesson_source rows"):
        build_corpus_snapshot(missing, tmp_path / "snapshot")


def test_session_snapshot_verifies_and_is_synthetic(tmp_path):
    out = tmp_path / "session-snapshot"
    manifest = build_session_snapshot(out)
    assert manifest["rows"] == len(synthetic_session_texts()) > 0
    assert (out / "snapshot-manifest.json").is_file()
    for rel in synthetic_session_texts():
        assert (out / rel).is_file(), rel


def test_default_session_snapshot_env_is_the_synthetic_fixture():
    root = Path(os.environ["MISAKANET_D1_CORPUS_DIR"])
    manifest = json.loads((root / "snapshot-manifest.json").read_text(encoding="utf-8"))
    assert manifest["rows"] == len(synthetic_session_texts()) > 0
    assert manifest["source"] == "d1:lesson_source"
    # The session snapshot must not depend on the repository's Git lessons/ tree being present.
    for rel in synthetic_session_texts():
        assert (root / rel).is_file(), rel
