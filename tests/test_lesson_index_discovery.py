#!/usr/bin/env python3
"""Audit 2026-09-05 T2.2/T2.5: lesson-directory auto-discovery + dedup.

Maintainer decisions:
- The index is a LIBRARY: every lessons/ subdirectory with real lesson
  content is discoverable (core/contrib + locale dirs like en/ + lifecycle
  dirs); only scaffolding (templates/, _archive/) and per-directory
  index/README files are excluded. Adding a new published directory must
  need no engine code change.
- No duplicate results: mirror/translation copies that share a stem with a
  canonical lesson (e.g. en/ vs contrib/) are dropped from the visible index
  — core/ > contrib/ > other dirs. Files stay in the repo, fetchable by path.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from misakanet.lesson_index import (  # noqa: E402
    EXCLUDED_LESSON_DIRS,
    EXCLUDED_LESSON_FILES,
    canonical_lessons,
    discover_lesson_dirs,
)

REPO = Path(__file__).resolve().parent.parent
LESSONS = REPO / "lessons"


@pytest.mark.live_corpus
def test_discovery_includes_all_content_dirs():
    dirs = {d.name for d in discover_lesson_dirs(LESSONS)}
    # Real content lives in all of these today
    assert {"core", "contrib", "en", "user-rescue"} <= dirs
    # Scaffolding / retired dirs are never discovered
    assert not (dirs & set(EXCLUDED_LESSON_DIRS))
    # Every discovered dir really contains at least one non-index lesson file
    for d in discover_lesson_dirs(LESSONS):
        assert any(
            f.name not in EXCLUDED_LESSON_FILES and f.suffix == ".md"
            for f in d.rglob("*.md")
        ), f"{d} discovered but has no lesson files"


def test_new_published_dir_needs_no_code_change(tmp_path):
    """A brand-new dir (simulating lessons/verified/) is picked up as-is."""
    root = tmp_path / "lessons"
    (root / "core").mkdir(parents=True)
    (root / "core" / "pip-timeout.md").write_text("---\ntitle: pip timeout\n---\nbody\n", encoding="utf-8")
    (root / "templates").mkdir()
    (root / "templates" / "x.md").write_text("placeholder\n", encoding="utf-8")
    (root / "_archive").mkdir()
    (root / "_archive" / "old.md").write_text("old\n", encoding="utf-8")
    (root / "verified").mkdir()
    (root / "verified" / "my-verified-lesson.md").write_text(
        "---\ntitle: verified fix\n---\nbody\n", encoding="utf-8")

    found = {d.name for d in discover_lesson_dirs(root)}
    assert found == {"core", "verified"}


@pytest.mark.live_corpus
def test_engine_loader_uses_discovery(tmp_path):
    """misakanet.search.engine loads docs from discovered dirs (en/ included)
    and never from excluded ones or README/index files."""
    import sys as _sys

    _sys.path.insert(0, str(REPO))
    from misakanet.search.engine import LESSONS, _load_docs_cached  # noqa: E402

    docs = _load_docs_cached(LESSONS, is_lesson=True)
    # .as_posix(): the corpus paths are compared against the repo-relative form the engine
    # publishes in its own search results (engine.py `MisakaNet.search` uses `.as_posix()`),
    # so the test must not stringify a Path into OS-native separators — on Windows that
    # yields `lessons\en\...` and every prefix check below silently misses.
    paths = [d.filepath.relative_to(REPO).as_posix() for d in docs]

    assert any(p.startswith("lessons/en/") for p in paths), "en lessons missing"
    assert any(p.startswith("lessons/user-rescue/") for p in paths), "user-rescue missing"
    assert not any(p.startswith("lessons/templates/") for p in paths), "templates leaked"
    assert not any(p.startswith("lessons/_archive/") for p in paths), "_archive leaked"
    assert not any(p.endswith("/README.md") for p in paths), "README.md leaked"
    # No duplicate stems in the loaded corpus
    stems = [Path(p).stem for p in paths]
    assert len(stems) == len(set(stems)), "duplicate stems loaded"
    # Known mirror pair: only the contrib original is loaded, not the en copy
    mirror_contrib = [p for p in paths if p == "lessons/contrib/agent-manual-update-timeout.md"]
    mirror_en = [p for p in paths if p == "lessons/en/agent-manual-update-timeout.md"]
    assert mirror_contrib and not mirror_en, (mirror_contrib, mirror_en)


def test_canonical_dedupes_mirror_copies(tmp_path):
    """Same stem in core/contrib beats a mirror dir; unique files stay."""
    root = tmp_path / "lessons"
    (root / "core").mkdir(parents=True)
    (root / "contrib").mkdir()
    (root / "en").mkdir()
    for d, stem in (("contrib", "topic-a"), ("en", "topic-a"),
                    ("core", "topic-b"), ("en", "topic-b"), ("en", "unique-c")):
        (root / d / f"{stem}.md").write_text("---\ntitle: x\n---\nbody\n", encoding="utf-8")

    canon = {f.parent.name + "/" + f.name for f in canonical_lessons(root)}
    assert canon == {"contrib/topic-a.md", "core/topic-b.md", "en/unique-c.md"}
    # order: core first, then contrib, then other dirs alphabetically.
    # .as_posix(): canonical_lessons returns Path objects, whose `str()` is
    # separator-native (`core\topic-b.md` on Windows); the expected values below are
    # repo-relative POSIX paths, so normalise at this boundary, not in the code.
    order = [f.relative_to(root).as_posix() for f in canonical_lessons(root)]
    assert order == ["core/topic-b.md", "contrib/topic-a.md", "en/unique-c.md"]


@pytest.mark.live_corpus
def test_the_git_call_pins_utf8_instead_of_the_locale_codec():
    """`text=True` without `encoding=` decodes git's UTF-8 paths with the *locale* codec.

    On a cp936 (Chinese Windows) checkout that does not fail — it maps the bytes to different
    characters, `surrogateescape` never fires, and every non-ASCII path then fails the `is_file()`
    filter. Measured 2026-11-16 on this repository: **844** tracked lesson files instead of 1055, an
    index of **801** instead of 1012. `PYTHONUTF8=1` hid it, which is why CI and the hosted worker
    (UTF-8 locales) never saw it — only a local Windows user did, with a silently smaller corpus.
    """
    import misakanet.lesson_index as lesson_index

    captured = {}

    class _Proc:
        returncode = 0
        stdout = "contrib/one.md\n"

    def _fake_run(argv, **kwargs):
        captured["argv"] = argv
        captured.update(kwargs)
        return _Proc()

    real_run = lesson_index.subprocess.run
    lesson_index.subprocess.run = _fake_run
    try:
        lesson_index.tracked_lesson_files(Path(__file__).resolve().parents[1] / "lessons")
    finally:
        lesson_index.subprocess.run = real_run

    assert captured.get("encoding") == "utf-8", (
        "the git call is back to the locale codec; a Chinese-locale Windows checkout will silently "
        "index ~20% fewer lessons")
    assert "core.quotepath=false" in captured["argv"], (
        "without it git octal-escapes non-ASCII paths, which is the same silent loss by a different "
        "mechanism")
