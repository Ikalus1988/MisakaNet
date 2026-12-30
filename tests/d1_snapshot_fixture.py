"""Test-only helper: materialize a D1-shaped lesson_source snapshot from a fixture corpus.

Production generators refuse any corpus directory that does not carry the exporter's
``snapshot-manifest.json`` (see ``scripts/export_d1_snapshots.py``), so offline tests build a real
verified snapshot fixture instead of handing them the Git ``lessons/`` tree.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from misakanet.lesson_index import all_lesson_files  # noqa: E402
from scripts.export_d1_snapshots import write_snapshot_bundle  # noqa: E402
from scripts.verify_source_roundtrip import reconstruct  # noqa: E402


def _split_lesson_text(text: str) -> tuple[str | None, str]:
    """Split text the same way sync_lessons_to_d1 does, verifying reconstruct() returns it byte-exact."""
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            frontmatter = text[4:end]
            body = text[end + 4:]
            if reconstruct({"content_full": body, "frontmatter_raw": frontmatter,
                            "has_frontmatter": 1}) == text:
                return frontmatter, body
    return None, text


def sources_from_lessons_dir(lessons_root: Path, repo_root: Path) -> dict[str, dict]:
    lessons_root = Path(lessons_root)
    repo_root = Path(repo_root)
    sources: dict[str, dict] = {}
    for path in all_lesson_files(lessons_root):
        rel = "lessons/" + path.relative_to(lessons_root).as_posix()
        text = path.read_text(encoding="utf-8", errors="replace")
        frontmatter, body = _split_lesson_text(text)
        row = {
            "path": rel,
            "content_full": body,
            "frontmatter_raw": frontmatter or "",
            "has_frontmatter": 1 if frontmatter is not None else 0,
            "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
        if reconstruct(row) != text:
            raise AssertionError(f"fixture snapshot cannot reconstruct {rel} byte-exact")
        sources[rel] = row
    return sources


def build_test_snapshot(lessons_root: Path, out_root: Path, repo_root: Path | None = None) -> dict:
    """Write a verified snapshot layout (lessons/, lessons.json, lite, manifest) to ``out_root``."""
    lessons_root = Path(lessons_root)
    out_root = Path(out_root)
    repo_root = Path(repo_root) if repo_root is not None else lessons_root.parent
    return write_snapshot_bundle(sources_from_lessons_dir(lessons_root, repo_root), out_root)
