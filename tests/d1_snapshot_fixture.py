"""Test-only helper: materialize a D1 snapshot fixture from the repository corpus.

Production scripts read D1 ``lesson_source`` (live or a materialized snapshot directory); tests must
not depend on a live D1 credential, so fixtures build the same verified snapshot shape locally from
the checkout via the sync module's source splitter.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import d1_lesson_snapshot as d1snap  # noqa: E402
from scripts import sync_lessons_to_d1 as sync  # noqa: E402


def repo_sources() -> dict[str, dict]:
    return {row["path"]: row for row in sync.collect_archive_sources()}


def repo_snapshot():
    return d1snap.snapshot_from_sources(repo_sources(), origin="test-repo-fixture")


def write_repo_snapshot(out_dir: Path) -> Path:
    snap = repo_snapshot()
    d1snap.write_snapshot(snap, out_dir)
    return Path(out_dir)
