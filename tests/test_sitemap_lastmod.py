#!/usr/bin/env python3
"""The sitemap must say when a page last changed — and only when it knows.

Measured 2026-12-04: `https://misakanet.org/sitemap.xml` advertised 1,258 URLs and carried
**no** `<lastmod>` at all (`grep -c lastmod` → 0). A crawler reading that file cannot tell a
page published that morning from one that has not changed since the site launched, so every
crawl has to re-read the whole corpus. On a site whose product *is* a growing corpus that is
the entire crawl budget spent on pages nobody came for, and the "new lessons arrive every
day" story is invisible to the one reader that decides how often to come back.

The second half of the field is the harder half. `<lastmod>` is a **claim** about the page,
and this repository holds a real date for 1,139 of its 1,198 published lessons — the other 59
carry neither `created` nor `updated`. The tempting fix for those 59 is to fill them with
the generation date, and that is the one thing that makes the field worthless: a `lastmod`
that is always today tells a crawler exactly nothing, and crawlers learn to discount it. So
the rule these tests pin is: **the field is present where a real date exists and absent
where it does not**, and the absence is a deliberate, checked property rather than an
oversight.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.live_corpus
sys.path.insert(0, str(REPO / "scripts"))

from build_lesson_pages import (  # noqa: E402  (after sys.path)
    LESSONS_JSON, SITEMAP, SITE_URL, lesson_lastmod, load_slug_map,
    plan_with_slugs, topic_plan,
)

COMMITTED = REPO / SITEMAP
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _planned() -> tuple[str, dict[str, str], list[dict]]:
    """The generator's own sitemap text, its slug map, and the corpus it planned from."""
    lessons = json.loads((REPO / LESSONS_JSON).read_text(encoding="utf-8"))
    files, slug_map = plan_with_slugs(lessons, load_slug_map(REPO))
    return files[SITEMAP.as_posix()], slug_map, lessons


def _entries(text: str) -> dict[str, str]:
    """URL -> its `<lastmod>` ("" when the entry carries none)."""
    out: dict[str, str] = {}
    for block in re.findall(r"<url>(.*?)</url>", text, re.S):
        loc = re.search(r"<loc>([^<]+)</loc>", block)
        assert loc, f"a <url> entry without a <loc>: {block!r}"
        stamp = re.search(r"<lastmod>([^<]*)</lastmod>", block)
        out[loc.group(1)] = stamp.group(1) if stamp else ""
    return out


def _published(lessons: list[dict]) -> list[dict]:
    return [lesson for lesson in lessons
            if (lesson.get("status") or "published").strip().lower() == "published"]


def test_every_dated_lesson_page_carries_its_own_date():
    """The point of the field: the date on the sitemap entry is the date the corpus records.

    Not "a date" — *its* date. A sitemap filled with one shared timestamp tells a crawler
    that every page changed at the same moment, which is the same as telling it nothing.
    """
    sitemap, slug_map, lessons = _planned()
    entries = _entries(sitemap)
    dated = [lesson for lesson in _published(lessons) if lesson_lastmod(lesson)]
    assert dated, (
        "no published lesson carries a date — the corpus changed shape; re-derive the rule")

    wrong = []
    for lesson in dated:
        slug = slug_map.get(lesson.get("id", ""))
        expected = lesson_lastmod(lesson)
        got = entries.get(f"{SITE_URL}/lessons/{slug}/", "")
        if got != expected:
            wrong.append(f"{slug}: sitemap says {got!r}, corpus says {expected!r}")
    assert not wrong, (
        f"{len(wrong)} lesson page(s) advertise a date the corpus does not record:\n  "
        + "\n  ".join(wrong[:20]))


def test_a_lesson_with_no_date_in_the_corpus_carries_no_lastmod():
    """The counterweight, so the field cannot quietly become "today".

    This is the test that fails if someone fills the 59 date-less lessons with the
    generation date: the entry would carry a `<lastmod>` that no corpus field supports, and
    every entry would look fresh on every run — which is precisely the signal a crawler
    learns to ignore, and the reason the field was worth adding in the first place.
    """
    sitemap, slug_map, lessons = _planned()
    entries = _entries(sitemap)
    undated = [lesson for lesson in _published(lessons) if not lesson_lastmod(lesson)]
    assert undated, (
        "every published lesson now carries a date, so this test can no longer tell 'the field "
        "is absent where the corpus has no date' from 'the field is always filled in'. That "
        "distinction is the whole point of it.")

    offenders = []
    for lesson in undated:
        slug = slug_map.get(lesson.get("id", ""))
        got = entries.get(f"{SITE_URL}/lessons/{slug}/", "")
        if got:
            offenders.append(f"{slug}: <lastmod>{got}</lastmod> with no date in the corpus")
    assert not offenders, (
        f"{len(offenders)} lesson page(s) advertise a date the corpus does not have. A `lastmod` "
        "that is not backed by a real date is a false claim, and a crawler that learns to "
        "distrust it stops using the field at all:\n  " + "\n  ".join(offenders[:20]))


def test_every_lastmod_is_a_real_calendar_date():
    """W3C datetime — and a calendar date, not a timestamp with a timezone in it."""
    entries = _entries(COMMITTED.read_text(encoding="utf-8"))
    bad = []
    for url, stamp in entries.items():
        if not stamp:
            continue
        if not _DATE.match(stamp):
            bad.append(f"{url}: {stamp!r} is not YYYY-MM-DD")
            continue
        try:
            date(int(stamp[:4]), int(stamp[5:7]), int(stamp[8:10]))
        except ValueError:
            bad.append(f"{url}: {stamp!r} is not a real date")
    assert not bad, "the sitemap carries a malformed <lastmod>:\n  " + "\n  ".join(bad[:20])


def test_no_lastmod_is_in_the_future():
    """A date from the future is not "recent", it is wrong.

    A `lastmod` of tomorrow is what a machine writes when it fills the field with the
    current time and the clock is skewed; it is also what a hand edit produces when
    someone guesses a year. Either way a crawler is being told the page changed after the
    day it is being crawled.
    """
    entries = _entries(COMMITTED.read_text(encoding="utf-8"))
    today = date.today()
    future = [f"{url}: {stamp}" for url, stamp in entries.items()
              if stamp and stamp > today.isoformat()]
    assert not future, (
        "the sitemap advertises pages as changed in the future:\n  " + "\n  ".join(future[:20]))


def test_the_hand_written_static_pages_carry_no_lastmod():
    """`/`, `/search/` and `/dataset/` have no per-page date in this repository.

    They are hand-written pages (the home page carries one generated block), and the
    repository records no date for a hand edit. Dating them from the corpus would claim a
    change the corpus cannot see; dating them from the build would claim a change every
    build. So they carry no `<lastmod>` — and this test keeps that a stated decision
    rather than an accident of whoever last ran the generator.
    """
    entries = _entries(COMMITTED.read_text(encoding="utf-8"))
    static = [url for url in entries
              if "/lessons/" not in url and "/topics/" not in url]
    assert len(static) == 3, f"expected the 3 hardcoded static pages, got {static}"
    dated = [url for url in static if entries[url]]
    assert not dated, (
        f"these hand-written pages advertise a lastmod the repository cannot back: {dated}. "
        "Either give them a real date or leave the field off them.")


def test_a_topic_page_is_dated_by_its_newest_lesson():
    """A topic page has no date of its own — its content is the lessons behind it.

    So the date it can honestly carry is the newest date among those lessons: a date the
    corpus holds, and one that means "this page's content changed no later than this".
    """
    sitemap, _slug_map, lessons = _planned()
    entries = _entries(sitemap)
    # The generator's own grouping — the same list the topic page is rendered from. A topic
    # page is not always one domain (`wsl`, `pip-timeout` and the other intent topics are
    # keyword-matched), so re-deriving the membership here would test this test's guess
    # instead of the page's real content.
    _pages, groups = topic_plan(lessons, root=REPO)

    checked = 0
    wrong = []
    for slug, group in groups.items():
        dates = [value for value in (lesson_lastmod(lesson) for lesson in group) if value]
        if not dates:
            continue
        expected = max(dates)
        got = entries.get(f"{SITE_URL}/topics/{slug}/", "")
        checked += 1
        if got != expected:
            wrong.append(f"topics/{slug}/: sitemap says {got!r}, newest lesson says {expected!r}")
    assert checked, "no topic page could be dated — the corpus changed shape"
    assert not wrong, (
        f"{len(wrong)} topic page(s) are not dated by their newest lesson:\n  "
        + "\n  ".join(wrong[:20]))


def test_the_committed_sitemap_matches_the_generator():
    """`--check` exists to catch drift; this is the offline half of the same guard."""
    planned, _slug_map, _lessons = _planned()
    committed = COMMITTED.read_text(encoding="utf-8")
    assert committed == planned, (
        "docs/sitemap.xml disagrees with what the generator produces. Regenerate it with "
        "`python3 scripts/build_lesson_pages.py` and commit the result.")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"  {name} ... ", end="", flush=True)
            try:
                fn()
                print("PASS")
            except Exception as e:
                print(f"FAIL: {e}")
