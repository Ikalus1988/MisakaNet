"""Test-only synthetic D1 snapshots for Stage 3 #4/#5 publish tests."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from d1_snapshot_fixture import build_test_snapshot  # noqa: E402


def lesson_text(title: str, domain: str, level: str, status: str, *,
                provenance: bool = False, body_word: str = "snapshotbody") -> str:
    prov = ""
    if provenance:
        prov = (
            "source: intake\n"
            "provenance:\n"
            '  issue: "#4242"\n'
            '  source: "intake #4242 fixture provenance"\n'
        )
    return (
        "---\n"
        f'title: "{title}"\n'
        f'domain: "{domain}"\n'
        f'status: "{status}"\n'
        f'evidence_level: "{level}"\n'
        "tags: [\"d1\", \"snapshot\"]\n"
        f'summary: "Synthetic summary for {title}."\n'
        f"{prov}"
        "---\n\n"
        f"## Problem\n\nA downstream publish hit {body_word}.\n\n"
        "## Root Cause\n\nGit lessons/ must not be the authority.\n\n"
        "## Fix\n\nRead the verified D1 snapshot projection.\n\n"
        "## Verification\n\nReconcile counts and digest against the snapshot manifest.\n"
    )


def write_synthetic_snapshot(tmp_path: Path) -> tuple[Path, dict]:
    """Write a full D1-shaped snapshot with 4 source rows -> 3 canonical lessons.

    Includes a mirror (en/alpha.md) that must be excluded from the canonical projection, and
    canonical draft/superseded statuses that must be preserved (not filtered to published).
    """
    source_root = tmp_path / "source"
    lessons_root = source_root / "lessons"
    (lessons_root / "core").mkdir(parents=True)
    (lessons_root / "contrib").mkdir(parents=True)
    (lessons_root / "en").mkdir(parents=True)
    (lessons_root / "core" / "alpha.md").write_text(
        lesson_text("Alpha D1 lesson", "devops", "E2", "published", provenance=True,
                    body_word="alphauniqueword"),
        encoding="utf-8")
    (lessons_root / "contrib" / "beta.md").write_text(
        lesson_text("Beta draft lesson", "python", "E0", "draft", body_word="betauniqueword"),
        encoding="utf-8")
    (lessons_root / "contrib" / "gamma.md").write_text(
        lesson_text("Gamma superseded lesson", "ops", "E1", "superseded",
                    body_word="gammauniqueword"),
        encoding="utf-8")
    (lessons_root / "en" / "alpha.md").write_text(
        lesson_text("Alpha mirror lesson", "devops", "E2", "published",
                    body_word="mirrorword"),
        encoding="utf-8")
    snapshot = tmp_path / "snapshot"
    build_test_snapshot(lessons_root, snapshot, repo_root=source_root)
    import json
    manifest = json.loads((snapshot / "snapshot-manifest.json").read_text(encoding="utf-8"))
    assert manifest["rows"] == 4 and manifest["lessons"] == 3 and manifest["lite"] == 3
    manifest_sha = hashlib.sha256((snapshot / "lessons.json").read_bytes()).hexdigest()
    assert manifest["lessons_sha256"] == manifest_sha
    return snapshot, manifest
