"""Test-only helper: materialize a D1 snapshot fixture from the checkout corpus.

Two Stage 3 slices need an offline D1-shaped snapshot:

* #7414 derived-index tests import ``repo_snapshot`` / ``write_repo_snapshot`` (built through
  ``sync_lessons_to_d1.collect_archive_sources()`` + ``scripts.d1_lesson_snapshot``);
* #7415 site tests import ``build_test_snapshot`` / ``sources_from_lessons_dir`` (built through
  ``scripts.export_d1_snapshots.write_snapshot_bundle``).

Both writers now emit the same snapshot layout (``lessons/**`` + rich/lite JSON + ``manifest.json``
and ``snapshot-manifest.json``), and the helpers below share one source splitter so the fixture has
one truth. ``build_corpus_snapshot`` is the PyYAML-free corpus-only leaf used by the session
autouse ``tests/conftest.py`` fixture (the field-report workflow installs only pytest).
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from misakanet.lesson_index import all_lesson_files  # noqa: E402
from scripts import d1_lesson_snapshot as d1snap  # noqa: E402
from scripts import export_d1_snapshots as snapshot_export  # noqa: E402
from scripts import sync_lessons_to_d1 as sync  # noqa: E402
from scripts.verify_source_roundtrip import reconstruct  # noqa: E402


def _split_lesson_text(text: str) -> tuple[str | None, str]:
    """Split with the sync module's splitter, keeping only byte-reconstructable shapes."""
    frontmatter, body, has_frontmatter = sync.split_source(text)
    if has_frontmatter and reconstruct({
        "content_full": body,
        "frontmatter_raw": frontmatter,
        "has_frontmatter": 1,
    }) == text:
        return frontmatter, body
    return None, text


def sources_from_lessons_dir(lessons_root: Path, repo_root: Path | None = None) -> dict[str, dict]:
    lessons_root = Path(lessons_root)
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


def _require_non_empty(sources: dict[str, dict], label: str) -> dict[str, dict]:
    """Fail closed: a fixture with zero rows must be red, never a silent pass."""
    assert sources, f"fixture {label} produced zero lesson_source rows — refusing an empty fixture"
    return sources


def build_corpus_snapshot(lessons_root: Path, out_root: Path,
                          repo_root: Path | None = None) -> dict:
    """PyYAML-free corpus-only snapshot (``lessons/**`` + ``snapshot-manifest.json``).

    Used by the session fixture in ``tests/conftest.py`` so a minimal ``pytest``-only job (e.g. the
    field-report workflow) can import the suite without installing PyYAML. The site generators that
    only need lesson bodies/text (OKF, evidence distribution, ranking, page rendering) work against
    this; tests that need the rich/lite projection use ``build_test_snapshot`` in the audit job.
    """
    sources = _require_non_empty(
        sources_from_lessons_dir(lessons_root, repo_root), str(lessons_root))
    return snapshot_export.write_corpus_snapshot(sources, out_root)


def build_test_snapshot(lessons_root: Path, out_root: Path,
                        repo_root: Path | None = None) -> dict:
    """Write a full verified snapshot layout (lessons/, lessons.json, lite, manifests) to ``out_root``."""
    sources = _require_non_empty(
        sources_from_lessons_dir(lessons_root, repo_root), str(lessons_root))
    return snapshot_export.write_snapshot_bundle(sources, out_root)


# ── session synthetic corpus (no dependency on the repository's Git lessons/ tree) ───────────────

def _synthetic_lesson(title: str, domain: str, level: str, status: str,
                       tags: list[str], summary: str, body: str, *,
                       extra: dict | None = None) -> str:
    meta = {
        "title": title,
        "domain": domain,
        "evidence_level": level,
        "status": status,
        "tags": tags,
        "summary": summary,
        "created": "2026-01-01",
        "updated": "2026-01-02",
        "confidence": 0.6,
    }
    if extra:
        meta.update(extra)
    return (
        "---\n"
        + json.dumps(meta, ensure_ascii=False)
        + "\n---\n\n"
        + "## Problem\n\n" + body + "\n\n"
        + "## Root Cause\n\nA synthetic fixture is the only corpus input.\n\n"
        + "## Fix\n\nRead the verified D1 snapshot projection.\n\n"
        + "## Verification\n\nReconcile the synthetic fixture rows and digest.\n"
    )


def synthetic_session_texts() -> dict[str, str]:
    """Deterministic corpus used by the default offline test suite."""
    return {
        "lessons/core/alpha.md": _synthetic_lesson(
            "Alpha D1 lesson", "devops", "E2", "published",
            ["d1", "snapshot", "pytest"],
            "Synthetic summary for Alpha alphaword.",
            "A downstream build hit alphaword while running pytest.",
        ),
        "lessons/contrib/beta.md": _synthetic_lesson(
            "Beta D1 lesson", "python", "E1", "published",
            ["d1", "bodyonly"],
            "Synthetic summary for Beta betauniqueword.",
            "Use unzip and betauniqueword to recover the fixture.",
            extra={"summary_plain": "Plain summary beta", "trigger": "beta trigger",
                   "verify": "beta verification", "seo_title": "Beta SEO title",
                   "seo_description": "Beta SEO description"},
        ),
        "lessons/contrib/gamma.md": _synthetic_lesson(
            "Gamma draft lesson", "ops", "E0", "draft",
            ["d1", "draft"],
            "Synthetic summary for Gamma gammauniqueword.",
            "A draft fixture hit gammauniqueword.",
        ),
        "lessons/contrib/delta.md": _synthetic_lesson(
            "Delta superseded lesson", "network", "E3", "superseded",
            ["d1", "superseded"],
            "Synthetic summary for Delta deltauniqueword.",
            "A superseded fixture hit deltauniqueword.",
        ),
        "lessons/core/epsilon.md": _synthetic_lesson(
            "Epsilon verified lesson", "security", "E4", "published",
            ["d1", "verified"],
            "Synthetic summary for Epsilon epsilonuniqueword.",
            "A verified fixture hit epsilonuniqueword during pytest.",
            extra={"contributor": "fixture-contributor"},
        ),
        # A same-stem mirror: all_lesson_files keeps it as a source row, canonical_lessons drops it.
        "lessons/en/alpha.md": _synthetic_lesson(
            "Alpha mirror lesson", "devops", "E2", "published",
            ["d1", "mirror"],
            "Synthetic mirror summary for Alpha mirrorword.",
            "A mirror fixture hit mirrorword.",
        ),
    }


def synthetic_session_sources() -> dict[str, dict]:
    sources: dict[str, dict] = {}
    for rel, text in synthetic_session_texts().items():
        frontmatter, body = _split_lesson_text(text)
        row = {
            "path": rel,
            "content_full": body,
            "frontmatter_raw": frontmatter or "",
            "has_frontmatter": 1 if frontmatter is not None else 0,
            "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
        if reconstruct(row) != text:
            raise AssertionError(f"synthetic fixture cannot reconstruct {rel} byte-exact")
        sources[rel] = row
    return _require_non_empty(sources, "synthetic_session")


def build_session_snapshot(out_root: Path) -> dict:
    """Materialize the session synthetic corpus-only snapshot (PyYAML-free)."""
    return snapshot_export.write_corpus_snapshot(synthetic_session_sources(), out_root)


def build_session_full_snapshot(out_root: Path) -> dict:
    """Materialize the session synthetic corpus with rich/lite projections (audit job)."""
    return snapshot_export.write_snapshot_bundle(synthetic_session_sources(), out_root)


# ── #7414 derived-index fixture interface (synthetic corpus, never repo lessons/) ────────────────

def repo_sources() -> dict[str, dict]:
    return synthetic_session_sources()


def repo_snapshot():
    return d1snap.snapshot_from_sources(repo_sources(), origin="test-synthetic-fixture")


def write_repo_snapshot(out_dir: Path) -> Path:
    snap = repo_snapshot()
    d1snap.write_snapshot(snap, out_dir)
    return Path(out_dir)
