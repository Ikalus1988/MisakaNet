#!/usr/bin/env python3
"""SEO metadata invariants for lesson pages, the homepage, and opt-in overrides.

Covers the P0 metadata cleanup:
* imported lessons whose `summary` is only scaffolding (`**Problem**`, a fence, `> Author: ...`)
  must not put that scaffolding into `<meta name="description">` or `og:description`;
* frontmatter `seo_title` / `seo_description` are opt-in overrides carried through the index;
* the homepage head uses the honest "public failure-recovery lessons" wording and the
  AI-coding-agent / failure-memory / MCP positioning;
* the 38-page `docs/lessons/` vs sitemap gap is exactly the non-published set (drafts and
  superseded), not missing pages.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
import sys

sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from scripts import build_lesson_pages as blp  # noqa: E402
from scripts import sync_lesson_count as slc  # noqa: E402
from scripts import update_lessons_json as ulj  # noqa: E402

LESSONS_JSON = REPO / "data" / "lessons.json"
LESSONS_DIR = REPO / "docs" / "lessons"
META = re.compile(r'<meta name="description" content="([^"]*)"')
BAD_START = re.compile(r"^(?:\*\*Problem\*\*|```|> |Suggested lesson title:)")


def test_imported_scaffolding_summary_uses_clean_summary_plain():
    lesson = {
        "title": "A desktop tool's archive import accepted a whole-line backup",
        "domain": "mcp",
        "summary": "**Problem**",
        "summary_plain": (
            "**Problem** A desktop tool's archive import accepted a whole-line backup zip "
            "(\"package of packages\") and unpacked the inner files into the wrong directory."
        ),
    }
    description = blp.seo_description_for(lesson)
    assert description.startswith("A desktop tool's archive import")
    assert "**Problem**" not in description
    assert 110 <= len(description) <= 160, description


def test_attribution_summary_without_plain_falls_back_to_title_domain():
    lesson = {
        "title": "Fault-tolerance for static pages calling external APIs",
        "domain": "frontend",
        "summary": "> English translation / rewrite of lessons/contrib/static-page-github-api-403-rate-limit.md",
    }
    description = blp.seo_description_for(lesson)
    assert description.startswith("Fault-tolerance for static pages calling external APIs")
    assert "English translation" not in description
    assert 110 <= len(description) <= 160, description


def test_non_published_description_keeps_prefix_and_fits_limit():
    lesson = {
        "title": "A draft lesson",
        "domain": "devops",
        "summary": "x" * 200,
        "status": "draft",
    }
    description = blp.seo_description_for(lesson, is_published=False)
    assert description.startswith("Draft (not published): ")
    assert len(description) <= 160, len(description)


def test_opt_in_seo_fields_override_meta_but_not_h1():
    lesson = {
        "title": "Original H1 title",
        "domain": "devops",
        "summary": "A perfectly usable authored summary that would otherwise be the description.",
        "seo_title": "PowerShell UTF-8 Without BOM Parse Error — Fix",
        "seo_description": "PowerShell 5.1 reads UTF-8 without BOM as GBK. Fix: save as UTF-8 with BOM.",
    }
    html = blp.build_lesson_page(lesson)
    assert "<title>PowerShell UTF-8 Without BOM Parse Error — Fix</title>" in html
    assert '<meta property="og:title" content="PowerShell UTF-8 Without BOM Parse Error — Fix">' in html
    assert '<h1>Original H1 title</h1>' in html
    assert (
        '<meta name="description" content="PowerShell 5.1 reads UTF-8 without BOM as GBK. '
        'Fix: save as UTF-8 with BOM.">'
    ) in html


def test_head_attributes_escape_quotes_and_ampersands():
    lesson = {
        "title": 'Quotes "in" title & <tags>',
        "domain": "devops",
        "summary": 'A summary with "quoted" words & <angle> brackets in it.',
    }
    html = blp.build_lesson_page(lesson)
    assert '<meta name="description" content="A summary with &quot;quoted&quot; words &amp; &lt;angle&gt; brackets in it.">' in html
    assert '<meta property="og:description" content="A summary with &quot;quoted&quot; words &amp; &lt;angle&gt; brackets in it.">' in html
    assert '<meta property="og:title" content="Quotes &quot;in&quot; title &amp; &lt;tags&gt;">' in html


def test_seo_fields_are_carried_but_empty_or_non_string_values_emit_nothing():
    assert ulj.seo_fields({"seo_title": " T ", "seo_description": " D "}) == {
        "seo_title": "T",
        "seo_description": "D",
    }
    assert ulj.seo_fields({"seo_title": " ", "seo_description": 123}) == {}
    assert ulj.seo_fields({}) == {}


@pytest.mark.live_corpus
def test_every_lesson_page_has_a_description_and_no_scaffolding():
    missing, bad = [], []
    for page in sorted(LESSONS_DIR.glob("*/index.html")):
        html = page.read_text(encoding="utf-8")
        match = META.search(html)
        if not match or not match.group(1).strip():
            missing.append(page.parent.name)
            continue
        description = match.group(1)
        if BAD_START.match(description) or len(description) < 20:
            bad.append(f"{page.parent.name}: {description[:80]!r}")
    assert not missing, f"{len(missing)} lesson page(s) have no meta description: {missing[:5]}"
    assert not bad, f"{len(bad)} lesson page(s) still carry scaffolding descriptions: {bad[:5]}"


@pytest.mark.live_corpus
def test_non_published_pages_are_exactly_the_sitemap_omissions():
    lessons = json.loads(LESSONS_JSON.read_text(encoding="utf-8"))
    slug_map = blp.load_slug_map(REPO)
    non_published = {
        slug_map[lesson["id"]]
        for lesson in lessons
        if not blp.is_published_status(lesson.get("status"))
        and lesson.get("id") in slug_map
    }
    page_slugs = {p.parent.name for p in LESSONS_DIR.glob("*/index.html")}
    sitemap = (REPO / "docs" / "sitemap.xml").read_text(encoding="utf-8")
    sitemap_slugs = {
        m.group(1)
        for m in re.finditer(r"<loc>https://misakanet\.org/lessons/([^/]+)/</loc>", sitemap)
    }
    assert page_slugs - sitemap_slugs == non_published, (
        "every lesson page outside the sitemap must be a non-published lesson (drafts/superseded), "
        "not a missing entry for a published lesson"
    )
    assert sitemap_slugs <= page_slugs, "sitemap lists a lesson with no generated page"


@pytest.mark.live_corpus
def test_homepage_head_carries_public_wording_and_positioning():
    html = (REPO / "docs" / "index.html").read_text(encoding="utf-8")
    head = html.split("</head>", 1)[0]
    count = len(json.loads(LESSONS_JSON.read_text(encoding="utf-8")))
    assert "MisakaNet — AI Coding Agent Failure Memory & MCP" in head
    assert "public failure-recovery lessons" in head
    assert "indexed failure-recovery lessons" not in head
    assert f"{count} public failure-recovery lessons" in head


def test_sync_lesson_count_accepts_old_wording_and_writes_public_wording():
    row = next(site for site in slc.SITES if site.path == "docs/index.html")
    compiled = row.compiled()
    assert compiled.search("1323 indexed failure-recovery lessons")
    assert compiled.search("1323 public failure-recovery lessons")
    assert row.replace == "{n} public failure-recovery lessons"
