#!/usr/bin/env python3
"""Sticky lesson URLs survive a **rename**, not only a retitle (2026-11-30).

Background — the gap this closes
--------------------------------
`plan_with_slugs` has always documented its slugs as sticky: "a lesson keeps the URL it already has
and only a new lesson gets one derived from its title". The pin was keyed by lesson `id` — and `id`
**is the file stem** (`update_lessons_json.py` writes `"id": f.stem`). So renaming a lesson file
looked like a brand-new lesson: the pin missed, `unique_slug(title)` ran again, and the page moved.

Measured on the B1 batch — 325 Chinese filenames renamed to ASCII on 2026-11-30 — **36 live URLs
changed and 289 did not**. The 289 were not protected; their pinned slug happened to equal the
title-derived one, which is exactly how this gap stayed invisible: most renames passed silently and
a few moved a URL that Google had. `docs/maintainer/lesson-url-pinning.md` holds the diagnosis.

The manifest now also records the previous run's `id -> title` map, and pass 1 falls back to a
**title** match when the id is unknown. That covers the two cases people actually hit, and this file
drives all of them in both directions — including the case it deliberately does **not** cover
(rename and retitle in one commit), because a pin living outside the lesson file cannot survive both.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import build_lesson_pages as blp  # noqa: E402

LESSONS = [
    {"id": "bravo", "title": "Bravo lesson", "domain": "contrib", "summary": "b",
     "tags": ["x"], "url": "lessons/contrib/b.md"},
    {"id": "alpha", "title": "Alpha lesson", "domain": "contrib", "summary": "a",
     "tags": ["x"], "url": "lessons/contrib/a.md"},
]


def _fresh():
    return json.loads(json.dumps(LESSONS))


#: A URL that was pinned **before** the current title existed. Without something like this the two
#: keys are indistinguishable: a title-derived slug equals the pinned one only by coincidence, and a
#: test built on that coincidence passes even when the new key does nothing (it did, first draft).
PINNED = "bravo-legacy-url"


def _previous(tmp_path: Path, *, record_titles: bool = True):
    """Generate once, and leave the manifest the next run will read."""
    files, slugs = blp.plan_with_slugs(_fresh(), known_slugs={"bravo": PINNED})
    kwargs = {"titles": {l["id"]: l["title"] for l in _fresh()}} if record_titles else {}
    blp.sync(files, root=tmp_path, slugs=slugs, **kwargs)
    return files, slugs


def test_a_rename_keeps_the_url(tmp_path):
    """The defect: the pin used to be keyed only by `id`, and a rename changes the id."""
    _files, slugs = _previous(tmp_path)
    assert slugs["bravo"] == PINNED

    renamed = _fresh()
    renamed[0]["id"] = "bravo-renamed-file"          # `git mv bravo.md bravo-renamed-file.md`
    files2, slugs2 = blp.plan_with_slugs(
        renamed, known_slugs=slugs, known_titles=blp.load_title_map(tmp_path), root=tmp_path)
    blp.sync(files2, root=tmp_path, slugs=slugs2,
             titles={l["id"]: l["title"] for l in renamed})

    assert slugs2["bravo-renamed-file"] == PINNED, "a rename must not move the URL"
    assert (tmp_path / "docs/lessons/bravo-legacy-url/index.html").exists()
    assert not (tmp_path / "docs/lessons/bravo-lesson").exists()


def test_a_retitle_keeps_the_url(tmp_path):
    """The protection that already existed must not be traded away for the new key."""
    _f, slugs = _previous(tmp_path)
    retitled = _fresh()
    retitled[0]["title"] = "Bravo lesson, renamed at last"
    _files2, slugs2 = blp.plan_with_slugs(
        retitled, known_slugs=slugs, known_titles=blp.load_title_map(tmp_path), root=tmp_path)
    assert slugs2["bravo"] == PINNED


def test_a_rename_and_a_retitle_together_is_a_new_page(tmp_path):
    """The honest limit: a pin that lives outside the lesson file cannot match neither key."""
    files, slugs = _previous(tmp_path)
    both = _fresh()
    both[0]["id"] = "bravo-renamed-file"
    both[0]["title"] = "A wholly different title"
    _files2, slugs2 = blp.plan_with_slugs(
        both, known_slugs=slugs, known_titles=blp.load_title_map(tmp_path), root=tmp_path)
    assert slugs2["bravo-renamed-file"] == "a-wholly-different-title"


def test_a_fresh_lesson_still_gets_its_title_slug(tmp_path):
    files, slugs = _previous(tmp_path)
    grown = _fresh() + [{"id": "newcomer", "title": "Brand New Lesson", "domain": "ops",
                         "summary": "n", "tags": [], "url": "lessons/ops/n.md"}]
    _files2, slugs2 = blp.plan_with_slugs(
        grown, known_slugs=slugs, known_titles=blp.load_title_map(tmp_path), root=tmp_path)
    assert slugs2["newcomer"] == "brand-new-lesson"


def test_the_manifest_records_titles_so_the_next_run_can_match_a_rename(tmp_path):
    _previous(tmp_path)
    manifest = json.loads((tmp_path / blp.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["titles"] == {"alpha": "Alpha lesson", "bravo": "Bravo lesson"}
    assert manifest["slugs"]["bravo"] == PINNED


def test_a_manifest_without_titles_behaves_exactly_as_before(tmp_path):
    """Every manifest written before 2026-11-30 has no `titles` key; it must not break the run."""
    _files, slugs = _previous(tmp_path, record_titles=False)
    manifest = json.loads((tmp_path / blp.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["titles"] == {}
    assert blp.load_title_map(tmp_path) == {}

    retitled = _fresh()
    retitled[0]["title"] = "Bravo lesson, renamed at last"
    _f2, slugs2 = blp.plan_with_slugs(
        retitled, known_slugs=slugs, known_titles=blp.load_title_map(tmp_path), root=tmp_path)
    assert slugs2["bravo"] == PINNED                   # id pin still carries a retitle

    # The contrast that proves the new key is what does the work: with no titles map the very same
    # rename moves the URL — the behaviour of every manifest written before 2026-11-30.
    renamed = _fresh()
    renamed[0]["id"] = "bravo-renamed-file"
    _f3, slugs3 = blp.plan_with_slugs(
        renamed, known_slugs=slugs, known_titles=blp.load_title_map(tmp_path), root=tmp_path)
    assert slugs3["bravo-renamed-file"] == "bravo-lesson", (
        "no titles map -> no title key -> the pin misses and the slug is re-derived")
