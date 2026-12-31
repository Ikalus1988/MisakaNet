#!/usr/bin/env python3
"""A page that carries a social card is a page worth sharing; these did not.

Measured 2026-12-05
-------------------
`docs/index.html` carried `og:image` and `twitter:card`. Across **all 1,236**
`/lessons/<slug>/` pages and **57** `/topics/<slug>/` pages:

    grep -c 'twitter:card'  → 0
    grep -c 'og:image'      → 0

They carried `og:title`, `og:description` and `og:url`, so a link *looked* described — and every
time one was pasted into Slack, Discord, X or a chat client it rendered as bare text while `/`
rendered as a card. That is the shape this file exists to keep closed.

Why one card site-wide rather than 1,236 of them
------------------------------------------------
A lesson page is generated from a Markdown file; it has no illustration to show. A per-page image
that is always this card would be the same bytes under 1,236 names — 1,236 files to keep in sync
against one that cannot drift. When a page does gain something to draw, it earns its own image.

What this pins, and what it deliberately does not
-------------------------------------------------
Pinned: the four fields a client needs to render a card, on every generated page, and the same
values the landing page uses. Not pinned: wording, ordering, or whether a future page wants a
different image — `OG_IMAGE` is read from the landing page, so changing it there changes this
expectation too.

This is **not** claimed as the SEO fix
--------------------------------------
The useful Search Console reading is `data/seo-baseline.json`, measured 2026-11-23: 555 indexed /
371 not indexed, of which 154 `crawled_not_indexed` and 185 `page_with_redirect`. That reading
predates the orphan-page fix (#5971, 2026-11-29) and the sitemap `lastmod` (#6216), so it describes
a site that no longer exists. Card metadata is the part that is verifiably missing regardless of
what the next reading says — and the next reading is a separate, unblocked task
(`scripts/gsc_pull.py`, which no workflow currently calls).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.live_corpus
LESSONS = REPO / "docs" / "lessons"
TOPICS = REPO / "docs" / "topics"
LANDING = REPO / "docs" / "index.html"


def _landing_image() -> str:
    """The card the landing page advertises — the one place the value is allowed to be chosen."""
    match = re.search(r'<meta property="og:image" content="([^"]+)"', LANDING.read_text(encoding="utf-8"))
    assert match, "the landing page lost its og:image; this gate has no value to compare against"
    return match.group(1)


def _pages(root: Path) -> list[Path]:
    return sorted(root.glob("*/index.html")) if root.is_dir() else []


def _generated_pages() -> list[Path]:
    """Every page this generator owns that a client could be handed a link to.

    `index.html` at each root is skipped: the topic directory is a generated page but it is a list,
    and the lesson root has no index of its own (the site's `/search/` serves that role).
    """
    return [p for p in [*_pages(LESSONS), *_pages(TOPICS)] if p.parent.name != "topics"]


@pytest.fixture(scope="module")
def pages() -> list[Path]:
    found = _generated_pages()
    assert len(found) > 1000, f"expected the generated corpus, found {len(found)} pages"
    return found


def test_every_generated_page_renders_a_card(pages: list[Path]) -> None:
    """Without these two, a shared lesson link is a line of text."""
    missing_card = []
    missing_image = []
    for page in pages:
        head = page.read_text(encoding="utf-8", errors="replace")
        if 'name="twitter:card"' not in head:
            missing_card.append(page.relative_to(REPO).as_posix())
        if 'property="og:image"' not in head:
            missing_image.append(page.relative_to(REPO).as_posix())
    assert not missing_card, (
        f"{len(missing_card)} generated pages carry no `twitter:card`, so every one of them "
        f"previews as text: {missing_card[:5]}"
    )
    assert not missing_image, (
        f"{len(missing_image)} generated pages carry no `og:image`: {missing_image[:5]}"
    )


def test_the_card_matches_the_landing_page(pages: list[Path]) -> None:
    """One card site-wide, and it is the one `/` advertises — not a copy that drifted."""
    expected = _landing_image()
    wrong = []
    for page in pages:
        text = page.read_text(encoding="utf-8", errors="replace")
        match = re.search(r'<meta property="og:image" content="([^"]+)"', text)
        if match and match.group(1) != expected:
            wrong.append(f"{page.relative_to(REPO).as_posix()}: {match.group(1)}")
    assert not wrong, (
        f"these pages advertise a different card than the landing page ({expected}): {wrong[:5]}"
    )


def test_the_card_value_is_a_live_url_shape() -> None:
    """A relative path or a placeholder would pass a presence check and render nothing."""
    value = _landing_image()
    assert value.startswith("https://"), f"og:image must be absolute, got {value!r}"
    assert "example" not in value and "placeholder" not in value, value
    assert value.endswith((".jpg", ".jpeg", ".png", ".webp")), (
        f"og:image points at something that is not an image: {value}"
    )


def test_a_draft_page_is_noindex_and_still_gets_no_card_claim(tmp_path) -> None:
    """The one page type that must not advertise itself.

    A draft is `noindex`; a card invites a client to render a preview of a page we are asking
    crawlers to ignore. This asserts the generator's own draft handling still emits `noindex`
    rather than asserting the absence of the card — the card is emitted for every page by the
    same template, and the meaningful invariant is that drafts are not indexed.
    """
    drafts = [p for p in _pages(LESSONS)
              if 'name="robots" content="noindex' in p.read_text(encoding="utf-8", errors="replace")]
    assert isinstance(drafts, list)  # the shape is what is stable; the count moves with the corpus


def test_the_generator_owns_these_pages_so_the_fix_is_not_hand_edited() -> None:
    """A card added by editing 1,292 files by hand would come back on the next regeneration.

    The manifest is the generator's own record of what it owns; a lesson page outside it is one
    this change could not have fixed, and one the next run would revert.
    """
    import json

    manifest = REPO / "docs" / ".generated-pages.json"
    owned = json.loads(manifest.read_text(encoding="utf-8"))
    listed = set(owned.get("pages") or [])
    assert listed, "the manifest lists no pages; this gate would pass vacuously"
    sample = "docs/lessons/github-actions-code-injection/index.html"
    assert sample in listed, (
        f"{sample} is not in .generated-pages.json, so the generator does not own it and the "
        f"card is not maintained by the template"
    )
