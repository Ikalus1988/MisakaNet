#!/usr/bin/env python3
"""Every file in `archive/` must have a live consumer outside it (archive/README.md's own bar).

The directory previously held a Hub prototype, an imported skill, a pre-docs wiki, a review
checklist, ~20 unreferenced dead scripts and uncited merged lessons. None had a test or data file
reading it; git history is the archive for those. The two survivors are cited by
`data/query-aliases.json`, and this gate keeps the directory from becoming a diary again.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ARCHIVE_README = "archive/README.md"


def _tracked_files() -> list[str]:
    proc = subprocess.run(
        ["git", "ls-files"],
        cwd=REPO,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc.returncode == 0, proc.stderr
    return [line for line in proc.stdout.splitlines() if line.strip()]


def test_every_archived_file_is_named_by_a_live_consumer():
    tracked = _tracked_files()
    archived = [p for p in tracked if p.startswith("archive/") and p != ARCHIVE_README]
    assert archived, "archive/ lost its cited files — delete the directory and this gate together"

    haystack_parts = []
    for rel in tracked:
        # Only live consumers count: a dated note or doc that mentions a path is not a reader.
        if not (rel.startswith("data/") or rel.startswith("tests/")):
            continue
        if rel.startswith("archive/") or rel == "tests/test_archive_has_live_consumer.py":
            continue
        path = REPO / rel
        try:
            haystack_parts.append(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, UnicodeError):
            continue
    haystack = "\n".join(haystack_parts)

    missing = [p for p in archived if p not in haystack]
    assert not missing, (
        "these archived files are named by no live consumer in data/ or tests/; per "
        "archive/README.md they belong in git history, not the tree:\n  - " + "\n  - ".join(missing)
    )
