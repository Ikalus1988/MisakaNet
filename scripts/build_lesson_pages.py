#!/usr/bin/env python3
"""Generate static lesson and topic pages from lessons.json for SEO.

Usage:
    python3 scripts/build_lesson_pages.py            # write/refresh every page
    python3 scripts/build_lesson_pages.py --check    # report drift, write nothing (exit 1 if stale)

Two gates the plan cannot see (2026-09-30)
------------------------------------------
`check()` compares this generator's plan against the pages this generator wrote, and both
sides are derived from `data/lessons.json` — so it can only ever report drift *inside* the
plan. Two defects lived in that blind spot and are now separate, named failures:

* **An unpageable lesson.** Both slug passes used to `continue` when a lesson had no
  `title`, and the page loop skipped it a third time, so the lesson got no page and nothing
  said so. `unpageable_lessons()` names every lesson that can never get a page (no title, a
  non-string title, or a title that slugifies to nothing) and `main()` refuses to run.
* **A corpus lesson with no page.** `corpus_page_problems()` walks the corpus itself and
  resolves each lesson against the slug map recorded by the previous run in
  `docs/.generated-pages.json` (or the `/lessons/<id>/` alias page), which is what makes it
  able to notice a lesson that was never planned at all.

Output:
    docs/lessons/<slug>/index.html   — one page per lesson
    docs/topics/<slug>/index.html    — one page per topic (see TOPIC policy below)
    docs/topics/index.html           — the topic directory (the search page links to /topics/)
    docs/sitemap.xml                 — every generated URL + the static pages
    docs/.generated-pages.json       — manifest of what this generator owns

Social cards on every generated page (2026-12-05)
------------------------------------------------
`/` carried `og:image` and `twitter:card`; all 1236 lesson pages and 57 topic pages carried
`og:title` / `og:description` / `og:url` but neither, so every shared lesson link previewed as
bare text. Measured that day on a generated page: `twitter:card`=0, `og:image`=0.

One card site-wide rather than 1236 of them: a page generated from a Markdown file has no
illustration, and a per-page image that is always this card would be the same bytes under 1236
names. `summary_large_image` is what makes clients render it instead of a thumbnail.

This is **not** the whole SEO gap — the Search Console reading of 2026-11-23 (555 indexed /
371 not indexed, of which 154 `crawled_not_indexed`) predates the orphan-page fix of #5971
(2026-11-29) and the sitemap `lastmod` of #6216, so that number describes a site that no longer
exists. Card metadata is the part that is verifiably missing today regardless of what the next
reading says.

Design tokens and the footer shell (2026-10-21)
-----------------------------------------------
The 571 generated pages used to be **outside** the design-convergence gate: the gate read the
14 hand-written pages, and the generated ones carried their own hardcoded palette
(`background: #070b15; color: #e2e8f0;`, accent `#00e5ff`, a literal font stack) with no token
block and no footer. Handoff §122.6 item 2 records the hole: "生成的 571 个课程页**不在门禁范围内**
（判据 1 / 11 只查 14 个手写页面）".

So the pages this generator writes are now part of the site's one design system:

* they carry the shared **token block**, copied from `docs/_partials/design-tokens.html` between the
  `<!-- design-tokens:start -->` / `<!-- design-tokens:end -->` markers — the same convention the
  hand-written pages use, so `scripts/sync_design_tokens.py --check` can watch them too;
* their CSS names the tokens (`var(--bg-0)`, `var(--fg-1)`, `var(--accent)`, `var(--font-ui)`,
  `var(--fs-*)`, `var(--r-sm)`) instead of the literals the vocabulary already owns — the token
  values are the same hexes, so the rendering does not move;
* they carry the shared **footer shell**, with the `site-links` row copied from
  `docs/_partials/site-links.html`, so a reader can leave a lesson page the same way they leave
  the homepage.

Both blocks are *read* from their source here rather than written out in this file: a second copy
of the markup is a second thing to keep in sync (the bug class handoff §122.3 names — "两个作者
各写一份"), and this generator is the only writer of the pages that carry them.

Two colours stay literal on purpose: `#8b949e` and `#c9d1d9` are GitHub greys the vocabulary
does **not** own (no token carries them), and the fourteen hand-written pages still carry the same
two literals. Mapping them to `--fg-2` / `--fg-1` would be a new design decision and a visible
recolour, not a convergence.

Why this file changed (2026-09-12, handoff-2026-09-12 §5.3)
----------------------------------------------------------
The generator existed but **nothing ran it**: it had been executed once by hand,
so the site had 205 lesson pages for 378 lessons, 88 pages for titles that no
longer exist, and topic pages advertising counts frozen at generation time
(`docs/topics/contrib/` said "176 verified failure lessons" while the index held
330). Three defects made running it in a loop unsafe:

1. it never removed what it stopped generating (stale pages would accumulate
   forever), so it could not own its output;
2. it wrote ``N verified failure lessons`` into every ``<meta description>``,
   which docs/trust-semantics.md explicitly forbids ("indexed" is the word for
   scale claims; "verified" is reserved for fact-checked lessons);
3. the ``domain`` field falls back to the directory name, so translation dirs
   leak in as "domains" (``es``, ``pt-br``) and would each get a topic page.

It is now wired into the daily ``update-lessons.yml`` (after
``update_lessons_json.py``, which it reads) and owns exactly what its manifest
lists: generated pages are pruned when they stop being generated, and pruning
only touches directories that carry this generator's marker.

TOPIC policy
------------
A topic page is generated for:

* every non-locale ``domain`` value in the index (the raw domain is
  directory-based today, so ``contrib``/``core``/``ops`` are topics too), plus
* every entry of ``INTENT_TOPICS`` (curated keyword topics), plus
* ``LEGACY_TOPICS``: slugs that are live URLs today because an older version of
  this script generated them, kept alive and refreshed instead of being deleted
  behind the user's back. Each one is matched by its slug tokens, the same
  generic rule the generator would use for a domain page.

``TOP_DOMAINS`` is gone: it was config that ``main()`` never read.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.parse
from datetime import date
from pathlib import Path
from typing import Callable

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from misakanet.evidence import describe  # noqa: E402
# The shared markup, read from its source rather than copied here. `token_block()` and
# `site_block()` are the same extractors `scripts/sync_design_tokens.py` and
# `scripts/sync_site_partials.py` use, so the marker convention has one spelling in the repo
# instead of three.
from sync_design_tokens import token_block  # noqa: E402
from sync_site_partials import site_block  # noqa: E402
# The lesson's own text, rendered by a stdlib-only renderer in this directory (`lesson_markdown.py`
# says why it is not the `markdown` package: six workflows run this generator and each installs its
# own package list).
import lesson_markdown  # noqa: E402

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

LESSONS_JSON = Path("data") / "lessons.json"
LESSONS_DIR = Path("docs") / "lessons"
TOPICS_DIR = Path("docs") / "topics"
TOPICS_INDEX = TOPICS_DIR / "index.html"
SITEMAP = Path("docs") / "sitemap.xml"
#: Hand-written page the generator injects a marked block into (see
#: `inject_search_browse_topics`). Not a generated page: everything outside the markers is the
#: author's.
SEARCH_PAGE = Path("docs") / "search" / "index.html"
#: Same marker mechanism on the home page, placed after the footer so the first screen stays an
#: install path. Two hops: `/` -> `/topics/<domain>/` -> any of the 1,199 lessons.
HOME_PAGE = Path("docs") / "index.html"
MANIFEST = Path("docs") / ".generated-pages.json"
#: Persistent home for sticky URL state after Stage 5 removes generated pages from Git. The
#: ephemeral build still writes `MANIFEST` in its workspace for verification/pruning; the tracked
#: `STICKY_MANIFEST` carries only the id -> slug/title maps so a title change cannot re-derive URLs.
STICKY_MANIFEST = Path("data") / "lesson-pages-manifest.json"
REDIRECTS = Path("docs") / "_redirects"
#: Main-tracked source data for historical old paths that no longer have a rule in the current
#: corpus. Values are current lesson ids; ``build_redirects_file`` resolves each to today's slug, so
#: a later retitle/rename still redirects to the current page. Kept small (245 rows, ~37 KiB) and
#: read by the generator/publisher instead of living only inside the generated manifest.
HISTORICAL_REDIRECTS = Path("data") / "lesson_redirects.json"
SITE_URL = "https://misakanet.org"

#: Lessons that once had a page and no longer have a row in the corpus, so nothing in `data/` can
#: produce their rule any more. Every other dead URL is covered automatically: an `id -> slug` rule is
#: emitted whenever a live lesson's id differs from its slug, which after a rename is exactly the old
#: URL. These are the leftovers — measured 2026-11-16 by walking the deleted page directories in git
#: history (`git log --diff-filter=D --name-only -- docs/lessons/`): 113 lesson slugs have ceased to
#: exist, 111 are covered that way, and these are the ones that are not.
#:
#: `/lessons/readme/` is deliberately **not** here. That lesson was titled "README"; the corpus now has
#: three unrelated README lessons, and a 301 to a plausible-but-wrong one is worse than an honest 404 —
#: the reader would land on a page about something else and trust it. It stays a 404 until someone can
#: say where it went.
LEGACY_LESSON_ALIASES: tuple[tuple[str, str], ...] = (
    ("hermes-state-database-lock-issues-cleanup-protocol-72b152",
     "hermes-state-database-lock-issues-cleanup-protocol"),
)

# Prune guard: a directory is only deleted if its page carries this marker, so a
# hand-written page that happens to live under the generated tree is never lost.
GENERATOR_MARK = "Back to MisakaNet"

# Translation directories show up as `domain` values (the field falls back to the
# directory name) — they are not topics.
LOCALE_DIRS = frozenset({"en", "es", "hi", "id", "pt-br", "ru", "tr", "vi"})

# User-intent topic pages: map topic slug to matching keywords
INTENT_TOPICS = {
    "dco": {"title": "DCO Sign-off Failures", "keywords": ["dco", "signoff", "signed-off-by"], "description": "Fix Developer Certificate of Origin failures in CI and local commits."},
    "github-token": {"title": "GitHub Token & Authentication", "keywords": ["github token", "credential", "pat", "authentication", "401", "403"], "description": "Fix GitHub token, PAT, credential helper, and authentication issues."},
    "pip-timeout": {"title": "pip Install Failures", "keywords": ["pip", "timeout", "ssl", "install"], "description": "Fix Python pip install timeout, SSL, and dependency issues."},
    "feishu": {"title": "Feishu / Lark API Issues", "keywords": ["feishu", "lark"], "description": "Fix Feishu/Lark API integration, webhook, and bot issues."},
    "fanuc": {"title": "FANUC Industrial Robot", "keywords": ["fanuc", "karel", "profinet"], "description": "Fix FANUC robot programming, Karel, and PROFINET communication issues."},
    "wsl": {"title": "WSL & Windows Issues", "keywords": ["wsl", "windows", "ntfs", "gbk", "unicode", "encoding"], "description": "Fix WSL, Windows terminal, encoding, and permission issues."},
    "feishu-mcp": {"title": "Feishu MCP Integration", "keywords": ["feishu mcp", "feishu-mcp"], "description": "Fix Feishu MCP server setup and configuration."},
}

#: How a topic is *written*, when `slug.title()` is wrong. This is not cosmetic: `Api`, `Mcp`,
#: `Ci`, `Llm`, `Rag`, `Ux` were rendered by title-casing the slug, so the one place a visitor sees
#: the corpus's structure mixed `FANUC Industrial Robot` (curated) with `Mcp` (slug-cased) in the
#: same list — the design review of 2026-12-09 called it "细节失控". Acronyms get their own case;
#: compound names get their real spelling.
TOPIC_DISPLAY = {
    "agent": "Agent",
    "agent-network": "Agent Network",
    "android": "Android",
    "api": "API",
    "audio": "Audio",
    "automation": "Automation",
    "backend": "Backend",
    "ci": "CI",
    "claude": "Claude",
    "cloudflare-worker": "Cloudflare Workers",
    "crypto-ops": "Crypto Ops",
    "data": "Data",
    "database": "Database",
    "development": "Development",
    "devops": "DevOps",
    "docker": "Docker",
    "dsh": "DSH",
    "fanuc": "FANUC",
    "feishu": "Feishu",
    "frontend": "Frontend",
    "git": "Git",
    "github": "GitHub",
    "go": "Go",
    "growth": "Growth",
    "integrations": "Integrations",
    "java": "Java",
    "kubernetes": "Kubernetes",
    "llm": "LLM",
    "mcp": "MCP",
    "mcp-setup": "MCP Setup",
    "windows-encoding": "Windows Encoding",
    "memory": "Memory",
    "meta": "Meta",
    "mobile": "Mobile",
    "network": "Network",
    "nodejs": "Node.js",
    "openclaw": "OpenClaw",
    "python": "Python",
    "rag": "RAG",
    "roleplay-engine": "Roleplay Engine",
    "ruby": "Ruby",
    "scraping": "Scraping",
    "search": "Search",
    "security": "Security",
    "testing": "Testing",
    "typescript": "TypeScript",
    "ux": "UX",
    "video": "Video",
    "web3": "Web3",
    "wechat": "WeChat",
    "windows": "Windows",
    "wsl": "WSL",
}


def topic_display_title(slug: str) -> str:
    """The written name for a topic slug: curated intent title, else the acronym map, else title-case."""
    if slug in INTENT_TOPICS:
        return INTENT_TOPICS[slug]["title"]
    return TOPIC_DISPLAY.get(slug) or slug.title()


# Live slugs from the previous generation that no current domain/intent entry
# covers. Matched by their slug tokens; a slug matching nothing is simply not
# regenerated (and its stale page is pruned).
LEGACY_TOPICS = {
    "agent-network": "Lessons about agents, nodes and the network",
    "database": "Lessons about databases and locked/unavailable data stores",
    "mcp-setup": "Lessons about setting up MCP servers",
    "scraping": "Lessons about scraping and crawlers",
    "windows-encoding": "Lessons about Windows, encodings and terminal output",
}

HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{page_title}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{canonical}">
{robots}<meta property="og:title" content="{title_attr}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="MisakaNet">
<meta property="og:image" content="https://misakanet.org/assets/og-card.jpg">
<meta name="twitter:card" content="summary_large_image">
{tokens}
<style>
  body {{ font-family: var(--font-ui); background: var(--bg-0); color: var(--fg-1); max-width: 720px; margin: 0 auto; padding: 40px 20px; line-height: 1.6; }}
  a {{ color: var(--accent); }}
  h1 {{ font-size: var(--fs-2xl); margin-bottom: 8px; }}
  .meta {{ color: #8b949e; font-size: var(--fs-xs); margin-bottom: 24px; }}
  .lesson-body {{ margin-top: 32px; padding-top: 8px; border-top: 1px solid rgba(0,229,255,0.1); }}
  .lesson-body h2 {{ font-size: var(--fs-md); color: var(--accent); margin: 24px 0 8px; }}
  .lesson-body h3 {{ font-size: var(--fs-sm); color: var(--fg-1); margin: 20px 0 6px; }}
  .lesson-body p, .lesson-body li {{ color: #c9d1d9; font-size: var(--fs-sm); }}
  .lesson-body ul, .lesson-body ol {{ padding-left: 22px; }}
  .lesson-body pre {{ background: rgba(0,229,255,0.06); border: 1px solid rgba(0,229,255,0.12); border-radius: var(--r-sm); padding: 12px 14px; overflow-x: auto; }}
  .lesson-body code {{ font-family: var(--font-mono); font-size: var(--fs-2xs); color: #c9d1d9; }}
  .lesson-body blockquote {{ margin: 12px 0; padding: 10px 14px; background: rgba(0,229,255,0.06); border-radius: var(--r-sm); color: #8b949e; }}
  .lesson-body table {{ border-collapse: collapse; width: 100%; margin: 12px 0; font-size: var(--fs-xs); }}
  .lesson-body th, .lesson-body td {{ border: 1px solid rgba(0,229,255,0.12); padding: 6px 8px; text-align: left; color: #c9d1d9; }}
  .lesson-body hr {{ border: 0; border-top: 1px solid rgba(0,229,255,0.12); margin: 20px 0; }}
  .evidence {{ background: rgba(0,229,255,0.14); color: var(--accent); border-radius: var(--r-sm); padding: 2px 6px; font-size: var(--fs-2xs); cursor: help; }}
  .section {{ margin-bottom: 24px; }}
  .section h2 {{ font-size: var(--fs-md); color: var(--accent); margin-bottom: 8px; }}
  .section p {{ color: #c9d1d9; font-size: var(--fs-sm); }}
  .tags {{ display: flex; gap: 8px; flex-wrap: wrap; margin: 16px 0; }}
  .tag {{ background: rgba(0,229,255,0.1); color: var(--accent); padding: 2px 8px; border-radius: var(--r-sm); font-size: var(--fs-2xs); }}
  .related {{ margin-top: 32px; }}
  .related-list {{ list-style: none; padding: 0; margin: 8px 0 0; }}
  .related-list li {{ padding: 6px 0; border-bottom: 1px solid rgba(127,127,127,.18); }}
  .related-list li:last-child {{ border-bottom: 0; }}
  .related-list .n {{ color: var(--fg-3); font-size: var(--fs-2xs); margin-left: 8px; }}
  .related a {{ display: block; padding: 8px 0; border-bottom: 1px solid rgba(0,229,255,0.1); }}
  .back {{ margin-top: 32px; font-size: var(--fs-xs); }}
</style>
{json_ld}</head>
<body>
{body}
<div class="back"><a href="/">← Back to MisakaNet</a> · <a href="/search/">Search lessons</a></div>
<footer class="footer">
{site_links}</footer>
</body>
</html>"""

TOPIC_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — MisakaNet</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{title_attr}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{canonical}">
<meta property="og:type" content="website">
<meta property="og:site_name" content="MisakaNet">
<meta property="og:image" content="https://misakanet.org/assets/og-card.jpg">
<meta name="twitter:card" content="summary_large_image">
{tokens}
<style>
  body {{ font-family: var(--font-ui); background: var(--bg-0); color: var(--fg-1); max-width: 720px; margin: 0 auto; padding: 40px 20px; line-height: 1.6; }}
  a {{ color: var(--accent); }}
  h1 {{ font-size: var(--fs-2xl); margin-bottom: 8px; }}
  .count {{ color: #8b949e; font-size: var(--fs-sm); margin-bottom: 24px; }}
  .lesson {{ padding: 12px 0; border-bottom: 1px solid rgba(0,229,255,0.1); }}
  .lesson a {{ font-weight: 600; }}
  .lesson .summary {{ color: #8b949e; font-size: var(--fs-xs); margin-top: 4px; }}
  .back {{ margin-top: 32px; font-size: var(--fs-xs); }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="count">{count} lessons in this domain</div>
{lessons}
<div class="back"><a href="/">← Back to MisakaNet</a> · <a href="/search/">Search lessons</a></div>
<footer class="footer">
{site_links}</footer>
</body>
</html>"""

TOPICS_INDEX_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Browse failure lessons by topic — MisakaNet</title>
<meta name="description" content="Browse {total} indexed failure-recovery lessons by topic: {topics}.">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="Browse failure lessons by topic — MisakaNet">
<meta property="og:description" content="Browse {total} indexed failure-recovery lessons by topic.">
<meta property="og:url" content="{canonical}">
{tokens}
<style>
  body {{ font-family: var(--font-ui); background: var(--bg-0); color: var(--fg-1); max-width: 720px; margin: 0 auto; padding: 40px 20px; line-height: 1.6; }}
  a {{ color: var(--accent); }}
  h1 {{ font-size: var(--fs-2xl); margin-bottom: 8px; }}
  .count {{ color: #8b949e; font-size: var(--fs-sm); margin-bottom: 24px; }}
  ul {{ list-style: none; padding: 0; }}
  li {{ padding: 8px 0; border-bottom: 1px solid rgba(0,229,255,0.1); display: flex; justify-content: space-between; gap: 12px; }}
  li .n {{ color: #8b949e; font-size: var(--fs-xs); white-space: nowrap; }}
  .back {{ margin-top: 32px; font-size: var(--fs-xs); }}
</style>
</head>
<body>
<h1>Browse by topic</h1>
<div class="count">{total} indexed failure-recovery lessons across {topic_count} topics</div>
<ul>
{items}
</ul>
<div class="back"><a href="/">← Back to MisakaNet</a> · <a href="/search/">Search lessons</a></div>
<footer class="footer">
{site_links}</footer>
</body>
</html>"""


def _partials_root(root: Path) -> Path:
    """Where the shared markup is read from.

    The scratch roots the generator's own tests use (`--root <tmp>`) carry no `docs/_partials/`,
    so the repository that holds this script is the fallback. A root that *does* carry the
    partials is read from itself — that is the site the pages are being written for.
    """
    if (root / "docs" / "_partials" / "design-tokens.html").is_file():
        return root
    return REPO


def shared_markup(root: Path = REPO) -> dict[str, str]:
    """The shared blocks every generated page carries, read from their source.

    * `tokens` — the marked token block from `docs/_partials/design-tokens.html`, stripped, so it
      is byte-identical to what `scripts/sync_design_tokens.py` writes into a hand-written page;
    * `site_links` — the marked link row from `docs/_partials/site-links.html`, verbatim, so
      `scripts/sync_site_partials.py --check` sees the same copy the hand-written pages carry.

    Read once per run: 571 pages × two file reads would be 1,142 reads of the same two files.
    """
    source = _partials_root(root)
    return {"tokens": token_block(source).strip(), "site_links": site_block(source)}


def slugify(text: str) -> str:
    """Convert text to URL-friendly slug."""
    import re
    text = text.lower().strip()
    text = re.sub(r'[^\w\s-]', '', text)
    text = re.sub(r'[\s_]+', '-', text)
    text = re.sub(r'-+', '-', text)
    return text[:80].strip('-')


def unique_slug(title: str, seen_slugs: dict) -> str:
    """Generate unique slug, adding short hash on collision."""
    import hashlib
    base = slugify(title)
    if base not in seen_slugs:
        seen_slugs[base] = title
        return base
    # Collision: add short hash
    short_hash = hashlib.md5(title.encode()).hexdigest()[:6]
    return f"{base}-{short_hash}"


#: The one status that means "published". Everything else is non-published, **including values
#: that look like synonyms** — `scripts/normalize_metadata.py` maps `active → published`
#: (`STATUS_MAP = {"active": "published"}  # deprecated → canonical`) and `lessons/TEMPLATE.md`
#: still offers `active` as a choice, so treating it as published looks defensible. It is not.
#:
#: `tests/test_draft_lesson_pages_marked.py` puts `active` in a list with `review` and `deprecated`
#: and asserts they all render the notice, under the comment "an unknown non-published status must
#: still be labelled, not silently treated as published". That is a deliberate fail-safe: an
#: unrecognised status gets the notice rather than being passed off as reviewed. Two lessons in
#: `data/lessons.json` still carry `active` and are labelled on that basis.
#:
#: So this is one predicate, not two, on purpose: the banner and the sitemap ask the same question
#: and must not be able to disagree.
PUBLISHED_STATUS = "published"


def is_published_status(status: str | None) -> bool:
    """Whether a lesson's `status` means published.

    An absent status means published: most of the corpus predates the field, and defaulting the
    other way would label every legacy lesson a draft (pinned in
    `test_an_absent_status_defaults_to_published_rather_than_draft`).
    """
    return (status or PUBLISHED_STATUS).strip().lower() == PUBLISHED_STATUS


def _comparable(title: str) -> str:
    """A title reduced to the part translation does not touch: letters and digits, no case."""
    return "".join(ch for ch in title.casefold() if ch.isalnum())


def lesson_body_html(lesson: dict, root: Path = REPO,
                     resolve: "Callable[[str], str | None] | None" = None) -> str:
    """The lesson's own text, rendered for the page.

    Why the page carries the body at all (2026-11-16)
    -----------------------------------------------
    It did not. Every lesson page rendered the title, the evidence level, the tags and **one
    paragraph of `summary`** — measured on the generated tree: 909 published pages at ~50 words each,
    so the corpus that makes this site worth visiting was the one part of it Google could not see.
    Search Console said so before anyone measured anything: soft 404 and "duplicate, Google chose a
    different canonical" arrived together, which is the signature of 909 near-identical shells.

    The body is the lesson's markdown minus frontmatter. A leading `# <title>` is dropped when it
    repeats the page's own `<h1>` (336 of 988 files open that way); anywhere else a level-1 heading is
    demoted to `<h2>` by the renderer, because a second `<h1>` is a structure a crawler has to guess
    at rather than read.

    A missing or unreadable file yields no body rather than a broken page. That is not a guess about
    the corpus: `tests/test_lesson_page_generator.py` builds pages into a `tmp_path` that holds
    `data/lessons.json` and no `lessons/**`, and a lesson's `url` can name a file that was removed
    while the row stayed. A page without its body is also exactly the shape that shipped for months,
    so the fallback is a known state rather than a new one.
    """
    reference = (lesson.get("url") or "").strip()
    if not reference:
        return ""
    path = root / reference
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return ""

    body = lesson_markdown.FRONTMATTER.sub("", text)
    lines = body.split("\n")
    # 48 files carry a stray `---` right after the frontmatter (a horizontal rule left over from the
    # template they were converted from). At the top of a rendered body it draws a line under the
    # summary for no reason, so it is dropped — the rule is about placement, not about the character.
    head = 0
    while head < len(lines) and not lines[head].strip():
        head += 1
    if head < len(lines) and lines[head].strip() == "---":
        lines = lines[head + 1:]
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        heading = line.lstrip()
        if heading.startswith("# ") and _comparable(heading[2:]) == _comparable(lesson.get("title", "")):
            lines = lines[:index] + lines[index + 1:]
        break
    return lesson_markdown.render("\n".join(lines), resolve=resolve)


def lesson_link_resolver(assigned: dict[str, str], lessons: list) -> "Callable[[str], str | None]":
    """Map a lesson's cross-lesson links onto the URL the target is actually served at.

    The corpus links lessons to each other by **file**: `./opire-bounty-hunting.md`,
    `../../lessons/en/github-401-credential-lookup.md`, … — 78 such links. On the site those paths are
    404s: a lesson's page lives at `/lessons/<slug>/`, and the markdown file is not served at all
    (only `troubleshooting.md` and `skill.md` are). Rendering them unchanged put dead links on ten
    pages, and `tests/test_site_pages_are_reachable.py` named every one of them.

    Anything the resolver cannot place becomes plain text instead of a link: a click that 404s is
    worse than no click, and the reachability gate is right to say so.

    `http(s)`/`mailto`/`#` pass through, and so do site paths the worker answers (`/api/...`) — those
    are the site's own routes. This function's job is the corpus's relative-file links.
    """

    by_stem: dict[str, str] = {}
    for lesson in lessons:
        slug = assigned.get(str(lesson.get("id") or ""))
        if not slug:
            continue
        if lesson.get("id"):
            by_stem.setdefault(str(lesson["id"]), slug)
        reference = str(lesson.get("url") or "")
        if reference:
            by_stem.setdefault(Path(reference).stem, slug)
        by_stem.setdefault(slug, slug)

    def resolve(target: str) -> str | None:
        if target.startswith(("http://", "https://", "mailto:", "#")):
            return target
        if not target.endswith(".md"):
            return target if target.startswith("/") else None
        stem = Path(target).name[: -len(".md")]
        slug = by_stem.get(stem)
        return f"/lessons/{slug}/" if slug else None

    return resolve


# ── structured data (2026-11-26) ────────────────────────────────────────────────
# Every lesson page carried a title, a canonical URL, a date and a paragraph of description
# that crawlers already read as plain text — and **none** of the 1,164 carried JSON-LD
# (measured 2026-11-26: `application/ld+json` appeared 0 times on `/lessons/<slug>/`, while
# the home page had one). The pages that are the product were the ones with no machine
# description at all.
#
# Scope, and what is deliberately absent:
# * `TechArticle` + `BreadcrumbList` in one `@graph`. The breadcrumb earns a visible SERP
#   change on its own (a path instead of a raw URL); the article type is what lets a crawler
#   tell a failure lesson from a blog post.
# * No `author`, no `image`, no `publisher.logo`. The corpus has no per-lesson authorship a
#   page can prove — `contributor` is a sweep over merged PRs, and the worker's
#   `lesson_authors` table is not in the published bundle — and the only site image is a
#   1200x630 card, not a logo. A placeholder there would be a structured claim with nothing
#   behind it, which is the one thing the evidence ladder exists to prevent.
# * A draft emits nothing: it is `noindex`, and structured data on a page we ask crawlers not
#   to index is decoration.
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

#: The same calendar date at the head of a longer value: `2026-05-13 01:01:46 UTC`,
#: `2026-05-13T01:01:46Z`, `2026-05-13`.
_DATE_HEAD = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")


def _iso_date(value: object) -> str:
    """A `YYYY-MM-DD` string, or "" — `created`/`updated` are optional in the frontmatter."""
    text = str(value or "").strip()
    return text if _DATE_ONLY.match(text) else ""


def _w3c_date(value: object) -> str:
    """A real calendar date as `YYYY-MM-DD`, or "" — what `<lastmod>` may claim.

    The corpus stores three shapes for the same field: `2026-09-25` (most lessons),
    `2026-05-13 01:01:46 UTC` (a write timestamp) and `2026-05-13T01:01:46Z`. Only the
    calendar date is kept: `<lastmod>` accepts a full W3C datetime, but a lesson's
    time-of-day is when the file was written, not when the page changed, and re-expressing
    it in another timezone could move the day — which would be a different claim than the
    one the corpus makes. The date is the part that is true.

    A value that is not a real calendar date (`2026-13-45`, `unknown`, empty) returns "":
    a date that cannot be parsed is not a date, and this function's job is to keep an
    unreadable value out of the sitemap rather than to guess at it.
    """
    text = str(value or "").strip()
    match = _DATE_HEAD.match(text)
    if not match:
        return ""
    year, month, day = (int(part) for part in match.groups())
    try:
        date(year, month, day)          # rejects 2026-02-31 and friends
    except ValueError:
        return ""
    return f"{year:04d}-{month:02d}-{day:02d}"


def lesson_lastmod(lesson: dict) -> str:
    """The newest date this lesson actually records, or "" — the only date a sitemap may claim.

    `updated` is when the lesson was edited and `created` when it first appeared; the
    newer of the two is the last moment the page's content could have changed. A lesson
    with neither gets **no** `<lastmod>` at all.

    That absence is deliberate. `<lastmod>` is a claim about the page, and this
    repository holds a date for 1,139 of its 1,198 published lessons. Filling the
    remaining 59 with "today" would make every entry look fresh on every run, which is
    the one thing a crawler learns to discount — a sitemap whose `lastmod` is always
    today carries no more information than a sitemap with no `lastmod` at all, and it
    costs the site the crawler's trust in the field. A missing field is an absence a
    reader can see; a false one is not.
    """
    dates = [value for value in (_w3c_date(lesson.get("updated")),
                                  _w3c_date(lesson.get("created"))) if value]
    return max(dates) if dates else ""


def lesson_json_ld(*, title: str, description: str, canonical: str, domain: str,
                   tags: list, created: object = "", updated: object = "",
                   is_published: bool = True) -> str:
    if not is_published:
        return ""
    topic_slug = str(domain or "general").lower().replace(" ", "-").replace("/", "-")
    article = {
        "@type": "TechArticle",
        "headline": title,
        "description": description,
        "url": canonical,
        "mainEntityOfPage": {"@type": "WebPage", "@id": canonical},
        "isPartOf": {"@type": "WebSite", "name": "MisakaNet", "url": f"{SITE_URL}/"},
        "publisher": {"@type": "Organization", "name": "MisakaNet", "url": f"{SITE_URL}/"},
        "about": {"@type": "Thing", "name": domain},
    }
    published, modified = _iso_date(created), _iso_date(updated)
    if published:
        article["datePublished"] = published
    if modified:
        article["dateModified"] = modified
    if tags:
        article["keywords"] = ", ".join(str(tag) for tag in tags[:8])
    trail = {
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "MisakaNet", "item": f"{SITE_URL}/"},
            {"@type": "ListItem", "position": 2, "name": domain,
             "item": f"{SITE_URL}/topics/{topic_slug}/"},
            {"@type": "ListItem", "position": 3, "name": title, "item": canonical},
        ],
    }
    payload = json.dumps({"@context": "https://schema.org", "@graph": [article, trail]},
                         ensure_ascii=False, separators=(",", ":"))
    # A `</script>` inside a lesson title would end the data block early. `\/` is legal JSON
    # and still parses as `/`, so the escape costs nothing but the backslash.
    return ('<script type="application/ld+json">'
            + payload.replace("</", "<\\/") + "</script>\n")


#: How many related links a lesson page carries.
RELATED_COUNT = 5


def related_lessons(lesson: dict, lessons: list, limit: int = RELATED_COUNT) -> list[dict]:
    """Other lessons to link from this one, best-first.

    **Why this exists (2026-11-29).** Measured over the generated site before this change: every
    lesson page linked to `0` other lesson pages, the home page linked to `0` lessons, and only 626
    of 1,199 pages were reachable from any `/topics/<domain>/` listing — **~573 pages had no in-site
    inbound link at all**. A crawler discovers pages through links, so a page reachable only from
    `sitemap.xml` is the textbook shape of "Discovered — currently not indexed". The corpus was
    1,199 islands.

    Ranking, in order, because each tier is a different kind of evidence that two failures belong
    together:

    1. **shared tags** — the same failure surface (`adb`, `sqlite`, `cloudflare-worker` …). The
       strongest signal available without a similarity model, and `tags` is already authored as part
       of every lesson.
    2. **same domain** — same tool or platform.
    3. **recency** — a tie-break, so a page's related set does not freeze around whatever happened
       to be published first.

    Deliberately **not** ranking on body text: a BM25-style pass over 1,199 documents at build time
    would be a second retrieval implementation that disagrees with `scripts/mcp_server.py` and the
    worker, and the disagreement would be invisible. Tags are the same contract
    `data/public-vocabulary.json` is built from.
    """
    me_tags = {str(t).lower() for t in (lesson.get("tags") or [])}
    my_domain = lesson.get("domain") or ""
    my_id = lesson.get("id") or ""

    scored = []
    for other in lessons:
        if other.get("id") == my_id or not other.get("_slug"):
            continue
        # A draft carries `noindex`; recommending one spends a crawl on a page we are asking the
        # crawler not to keep.
        if not is_published_status(other.get("status")):
            continue
        tags = {str(t).lower() for t in (other.get("tags") or [])}
        shared = len(me_tags & tags)
        same_domain = 1 if other.get("domain") == my_domain else 0
        if not shared and not same_domain:
            continue
        scored.append((shared, same_domain, str(other.get("updated") or ""), other))

    scored.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
    return [row[3] for row in scored[:limit]]


def _html_text(value) -> str:
    """Escape authored plain text for an HTML text position (`<title>`, `<h1>`, link text).

    Lesson titles are frontmatter text, not HTML: a lesson about `<PATH>` or `python -m pip
    install <pkg>` must still produce valid HTML. Raw `<` inside `<title>`/`<h1>` broke the
    `seo_probe.py` title check on 20 generated lesson pages on 2026-12-15.
    """
    return html.escape(str(value), quote=False)


def _html_attr(value) -> str:
    """Escape plain text for a double-quoted HTML attribute (the quote delimiter included)."""
    return _html_text(value).replace('"', "&quot;")


_BAD_SUMMARY_START = re.compile(
    r"^(?:\*\*Problem\*\*\s*|```|>\s*(?:\*\*)?(?:Author|Domain|Tags|Cross-project SOP|"
    r"Correction notice|keep-draft|Superseded)\b|Suggested lesson title:)",
    re.IGNORECASE,
)


def _clean_meta_text(value: object) -> str:
    """Usable one-line prose from a summary-like field, or '' when it is only scaffolding."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text:
        return ""
    text = re.sub(r"^(?:\*\*Problem\*\*|Problem)\s*[:：-]?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"^\s*>\s*", "", text)
    text = re.sub(r"^Suggested lesson title:\s*", "", text, flags=re.IGNORECASE)
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {'"', "'"}:
        text = text[1:-1].strip()
    if re.match(
        r"^(?:\*\*)?(?:Author|Domain|Tags|Cross-project SOP|Correction notice|keep-draft|Superseded)\b",
        text,
        re.IGNORECASE,
    ):
        return ""
    text = re.sub(r"^```[\w-]*\s*", "", text)
    text = text.replace("```", " ")
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.DOTALL)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) < 20 or not re.search(r"[A-Za-z\u4e00-\u9fff]", text):
        return ""
    return text


def _clip_meta(text: str, limit: int = 160) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _fallback_meta_description(lesson: dict) -> str:
    title = re.sub(r"\s+", " ", str(lesson.get("title") or "Untitled")).strip()
    title = re.sub(r"^Suggested lesson title:\s*", "", title, flags=re.IGNORECASE)
    if len(title) >= 2 and title[0] == title[-1] and title[0] in {'"', "'"}:
        title = title[1:-1].strip()
    domain = str(lesson.get("domain") or "general").strip() or "general"
    if len(title) > 72:
        title = title[:71].rstrip() + "…"
    text = (
        f"{title} — {domain} failure-recovery lesson on MisakaNet. "
        "Symptom, root cause, fix and verification from a real debugging session."
    )
    if len(text) < 110:
        text += " Evidence-rated troubleshooting notes for AI coding agents."
    return _clip_meta(text, 160)


def seo_description_for(lesson: dict, *, is_published: bool = True) -> str:
    """Meta description for a lesson page.

    An explicit frontmatter `seo_description` wins. Otherwise keep an authored prose `summary`;
    imported lessons whose summary is only `**Problem**`, a code fence or an attribution line fall
    back to cleaned `summary_plain`, then to a title/domain description. Non-published pages keep
    the "Draft (not published):" prefix that the meta tag and page both disclose.
    """
    override = _clean_meta_text(lesson.get("seo_description"))
    if override:
        description = _clip_meta(override, 160)
    else:
        raw_summary = lesson.get("summary")
        description = ""
        if isinstance(raw_summary, str):
            text = raw_summary.strip()
            if (text and len(text) >= 20 and not text.startswith(">")
                    and not _BAD_SUMMARY_START.match(text)):
                # Preserve existing good prose and its historical 150-char truncation.
                description = f"{text[:150]}..." if len(text) > 150 else text
        if not description:
            cleaned = _clean_meta_text(lesson.get("summary_plain"))
            if cleaned:
                if len(cleaned) < 110:
                    domain = str(lesson.get("domain") or "general").strip() or "general"
                    cleaned = _clip_meta(
                        cleaned + f" — {domain} failure-recovery lesson on MisakaNet: "
                        "symptom, root cause, fix and verification.",
                        160,
                    )
                description = _clip_meta(cleaned, 160)
        if not description:
            description = _fallback_meta_description(lesson)
    if not is_published:
        prefix = "Draft (not published): "
        description = prefix + _clip_meta(description, 160 - len(prefix))
    return description


def seo_title_for(lesson: dict, title: str) -> str:
    """Optional frontmatter `seo_title` (the full <title>) normalised to one line, else default."""
    override = lesson.get("seo_title")
    if isinstance(override, str) and override.strip():
        return re.sub(r"\s+", " ", override).strip()
    return f"{title} — MisakaNet"


def build_lesson_page(lesson: dict, root: Path = REPO,
                      markup: dict[str, str] | None = None,
                      resolve: "Callable[[str], str | None] | None" = None,
                      lessons: list | None = None,
                      corpus_root: Path | None = None) -> str:
    """Generate HTML for a single lesson.

    `markup` is the shared token block and link row (see `shared_markup`). It is passed in so a
    571-page run reads the two sources once instead of once per page; a caller that does not have
    it reads them here. `corpus_root` is where `lesson["url"]` (the full lesson text) is read from;
    production callers pass the verified D1 snapshot root, while a direct caller/test that passes
    only `root` keeps the historical fixture behaviour.
    """
    blocks = markup if markup is not None else shared_markup(root)
    title = lesson.get("title", "Untitled")
    title_html = _html_text(title)
    title_attr = _html_attr(title)
    domain = lesson.get("domain", "general")
    summary = lesson.get("summary", "")
    tags = lesson.get("tags", [])
    url = lesson.get("url", "")
    source_url = f"https://github.com/Ikalus1988/MisakaNet/blob/main/{url}" if url else ""
    slug = lesson.get("_slug", slugify(title))
    canonical = f"{SITE_URL}/lessons/{slug}/"

    # Non-published lessons are served and indexed (the MCP side already decided that in #2423,
    # which makes `status` visible on every hit so a caller can filter). The page template was the
    # half that never got the same treatment: a draft lesson renders with an identical <title> and
    # <h1> to a published one, so a reader — or a crawler building a snippet — cannot tell it is
    # unfinished. Measured 2026-10-04 against production: `/lessons/fanuc-alarm-code-reference/`
    # (a draft) contained zero occurrences of "draft" or "unpublished", while the MCP response for
    # the same lesson carried `status: "draft"`.
    #
    # This does not change whether drafts are published or indexed — that is a product decision and
    # out of scope here. It makes the state visible to whoever lands on the page, which is the same
    # rule the API already follows.
    status = (lesson.get("status") or "published").strip().lower()
    is_published = is_published_status(status)

    description = seo_description_for(lesson, is_published=is_published)
    seo_title_override = lesson.get("seo_title")
    if isinstance(seo_title_override, str) and seo_title_override.strip():
        seo_title_override = re.sub(r"\s+", " ", seo_title_override).strip()
        page_title_html = _html_text(seo_title_override)
        og_title_attr = _html_attr(seo_title_override)
    else:
        page_title_html = _html_text(f"{title} — MisakaNet")
        og_title_attr = title_attr

    tags_html = "".join(f'<span class="tag">{_html_text(t)}</span>' for t in tags[:6])

    banner_html = "" if is_published else (
        # Styled inline rather than via the shared <style> block on purpose. A rule in the template
        # would regenerate all 464 lesson pages for a change that only concerns 30 of them, and a
        # 464-file diff makes a one-line feature unreviewable. Inline keeps the diff to exactly the
        # pages that changed meaning.
        #
        # The sizes are tokens, not literals: the convergence gate reads inline styles as well as
        # stylesheets (a halo in a `style="…"` attribute is a violation with nowhere to hide), so a
        # literal `border-radius` here would be a violation on all 40 draft pages.
        '<div class="draft-banner" role="note" style="border:1px solid rgba(210,153,34,0.5);'
        "background:rgba(210,153,34,0.12);color:#e3b341;border-radius:var(--r-sm);padding:10px 14px;"
        'margin-bottom:20px;font-size:var(--fs-xs);line-height:1.5;">'
        f"<strong>Draft — not published.</strong> "
        f"This lesson is <code style=\"background:rgba(210,153,34,0.15);padding:1px 5px;"
        f'border-radius:var(--r-sm);">{_html_text(status)}</code> and may be incomplete or wrong. '
        f'The MCP API returns it with <code>status: "{_html_text(status)}"</code> so callers can filter it.</div>'
    )

    # Evidence level (#786) — how well this lesson is backed, not how well written.
    evidence = describe(lesson.get("evidence_level"))
    evidence_html = (
        f'<span class="evidence" title="{evidence["how_to_achieve"]}">'
        f'Evidence {evidence["evidence_level"]} — {evidence["label"]}</span>'
    )

    body = f"""<h1>{title_html}</h1>
<div class="meta">Domain: <a href="/topics/{_html_attr(domain)}/">{_html_text(domain)}</a> · {evidence_html}</div>
<div class="tags">{tags_html}</div>
<div class="section">
  <h2>Summary</h2>
  <p>{_html_text(summary) if summary else 'See source for full details.'}</p>
</div>"""

    if banner_html:
        # Prepended rather than interpolated into the f-string below: an empty `{banner_html}` still
        # emits its newline, which put a blank line after <body> on all 434 published pages.
        body = banner_html + "\n" + body

    lesson_html = lesson_body_html(lesson, root=corpus_root if corpus_root is not None else root,
                                   resolve=resolve)
    if lesson_html:
        body += f'\n<div class="lesson-body">\n{lesson_html}\n</div>'
    if source_url:
        body += f'\n<div class="section"><h2>Source</h2><p><a href="{_html_attr(source_url)}">View on GitHub →</a></p></div>'

    related = related_lessons(lesson, lessons) if lessons else []
    if related:
        # Static, crawlable links — not `/search/?q=` (client-side JSON, an empty page to a crawler).
        # This block is the fix for the ~573 pages that had no in-site inbound link at all; see
        # `related_lessons` for the measurement and the ranking.
        items = "".join(
            f'\n  <li><a href="/lessons/{other["_slug"]}/">{_html_text(other.get("title", "Untitled"))}</a>'
            f'<span class="n">{_html_text(other.get("domain", ""))}</span></li>'
            for other in related)
        body += (f'\n<div class="section related"><h2>Related lessons</h2>'
                 f'<ul class="related-list">{items}</ul></div>')

    body += f'\n<div class="section"><h2>Search</h2><p><a href="/search/?q={_html_attr(title)}">Find related lessons →</a></p></div>'

    # A draft is not a search result. The sitemap has never listed one (2026-10-04), but sitemap
    # omission is a request, not a control: Google reached
    # `/lessons/benchmark-honesty-simulated-vs-real/` through `/topics/agent/` and reported it
    # "Submitted and indexed" (URL Inspection, 2026-11-16). That is what `noindex` is for. `follow`
    # stays on: the page's links are still worth crawling, and a draft that gets finished later is
    # reachable through them.
    robots = "" if is_published else '<meta name="robots" content="noindex, follow">\n'
    return HTML_TEMPLATE.format(page_title=page_title_html, title_attr=og_title_attr,
                                 description=_html_attr(description), canonical=canonical,
                                 robots=robots, body=body,
                                 json_ld=lesson_json_ld(
                                     title=title, description=description, canonical=canonical,
                                     domain=domain, tags=tags, created=lesson.get("created"),
                                     updated=lesson.get("updated"), is_published=is_published),
                                 **blocks)


def build_topic_page(domain: str, lessons: list, description: str = "", root: Path = REPO,
                     markup: dict[str, str] | None = None) -> str:
    """Generate HTML for a topic/domain page."""
    blocks = markup if markup is not None else shared_markup(root)
    # `domain` is either a slug (`mcp`) or a curated title (`Feishu / Lark API Issues`). The slug case
    # must go through the same display map the browse list uses, or the directory says `MCP` and the
    # page it links to says `Mcp Lessons` — the "half a fix" the 2026-12-09 review would have caught
    # on the very next page.
    named = domain if " " in domain else topic_display_title(domain)
    title = domain if " " in domain else f"{named} Lessons"
    title_html = _html_text(title)
    title_attr = _html_attr(title)
    if not description:
        # "indexed" (see build_lesson_page) — a scale claim, not a trust claim.
        description = f"{len(lessons)} indexed failure lessons about {named}. From MisakaNet — Git-backed failure lesson network."
    slug = domain.lower().replace(" ", "-").replace("/", "-")
    canonical = f"{SITE_URL}/topics/{slug}/"

    lessons_html = ""
    for l in lessons:
        lesson_slug = l.get("_slug", slugify(l.get("title", "")))
        lesson_title = _html_text(l.get("title", "Untitled"))
        summary = l.get("summary", "")[:120]
        lessons_html += f"""
<div class="lesson">
  <a href="/lessons/{lesson_slug}/">{lesson_title}</a>
  <div class="summary">{_html_text(summary)}</div>
</div>"""

    return TOPIC_TEMPLATE.format(
        title=title_html,
        title_attr=title_attr,
        description=_html_attr(description),
        canonical=canonical,
        count=len(lessons),
        lessons=lessons_html,
        **blocks,
    )


def build_topics_index(entries: list[tuple[str, str, int]], total: int, root: Path = REPO,
                       markup: dict[str, str] | None = None) -> str:
    """The topic directory the search page's "browse by topic" link points at.

    ``entries`` is a list of (slug, title, lesson_count). Before this existed
    /topics/ was a 404 that the search page linked to on every empty result set.
    """
    blocks = markup if markup is not None else shared_markup(root)
    items = "\n".join(
        f'  <li><a href="/topics/{_html_attr(slug)}/">{_html_text(title)}</a><span class="n">{count} lessons</span></li>'
        for slug, title, count in sorted(entries, key=lambda e: (-e[2], e[0]))
    )
    topics = _html_attr(", ".join(title for _, title, _ in entries[:6]))
    return TOPICS_INDEX_TEMPLATE.format(
        total=total,
        topic_count=len(entries),
        items=items,
        topics=topics,
        canonical=f"{SITE_URL}/topics/",
        **blocks,
    )


SEARCH_BROWSE_START = "<!-- browse-by-topic:start -->"
SEARCH_BROWSE_END = "<!-- browse-by-topic:end -->"


def inject_search_browse_topics(html: str, entries: list[tuple[str, str, int]],
                               top_lessons: list[tuple[str, str]], limit_domains: int = 12,
                               limit_lessons: int = 12, collapsible: bool = False) -> str:
    """Put a crawlable "browse by topic" block into the hand-written search page.

    **Why (2026-11-29).** `/search/` is the site's second-most-linked page and it rendered **zero**
    lesson links in its HTML: results come from client-side JS over `lessons-lite.json`, so to a
    crawler the page is a search box and ~2,100 words of chrome. A dead end for discovery, and the
    reason the home page's "search" path led nowhere for a crawler.

    The block is **regenerated in place** between two markers, so the hand-written page keeps being
    hand-written: only the marked region belongs to the generator. Running it twice is idempotent,
    and deleting the markers removes the block.

    Links, not keywords: a keyword is a thing the crawler already knows. These are the same two tiers
    the rest of the site uses — the topics, then a handful of lessons that carry real evidence.
    """
    if SEARCH_BROWSE_START not in html or SEARCH_BROWSE_END not in html:
        return html

    def row(slug: str, title: str, count: int) -> str:
        # The count is a muted badge *inside* the pill: "Security17 entries" was the first review's
        # example of type that lost its spacing, and the second found the opposite failure — with the
        # span as a sibling it floated in the 8px gap between two pills, so "212" read as belonging
        # to either neighbour (proximity). One pill = one visual unit = one link.
        return (f'\n    <li translate="no"><a href="/topics/{slug}/">{_html_text(title)}'
                f'<span class="n">{count}</span></a></li>')

    # Busiest first: the twelve a reader is most likely to want, with the rest behind one
    # disclosure. The home page carried 57 pills and a dozen lesson links below a 30-second install
    # path — "代码块轰炸" in the design review — and length is what buried the two actions that
    # matter (search, connect).
    ranked = sorted(entries, key=lambda e: (-e[2], e[0]))
    shown = ranked if not collapsible else ranked[:limit_domains]
    topics = "".join(row(slug, title, count) for slug, title, count in shown)
    # Long Chinese titles in flex-wrap pills produced "sometimes two per row, sometimes one", with a
    # ragged right edge on every line (design review, 2026-12-10: 砖墙没砌齐). A two-column grid with
    # a leading arrow gives every row the same rhythm; the icon is decorative, the title is the link.
    lessons = "".join(
        f'\n    <li translate="no"><a href="/lessons/{slug}/">'
        f'<span class="arrow" aria-hidden="true">→</span>'
        f'<span class="t">{_html_text(title)}</span></a></li>'
        for slug, title in top_lessons[:limit_lessons])

    rest = "" if not collapsible else "".join(
        row(slug, title, count) for slug, title, count in ranked[limit_domains:])
    more = (f'\n    <details class="browse-more">\n'
            f'      <summary>展开全部 {len(ranked)} 个主题</summary>\n'
            f'      <ul class="browse-topics">{rest}\n      </ul>\n'
            f'    </details>' if rest else "")

    block = (f'{SEARCH_BROWSE_START}\n'
             f'  <section class="section" aria-labelledby="browse-heading">\n'
             f'    <h2 id="browse-heading" data-i18n="browseByTopic">按主题浏览</h2>\n'
             f'    <ul class="browse-topics">{topics}\n    </ul>{more}\n'
             f'    <h2 class="browse-start" data-i18n="browseStartWith">从这里开始</h2>\n'
             f'    <ul class="browse-lessons">{lessons}\n    </ul>\n'
             f'  </section>\n'
             f'{SEARCH_BROWSE_END}')
    head, rest = html.split(SEARCH_BROWSE_START, 1)
    _old, tail = rest.split(SEARCH_BROWSE_END, 1)
    return head + block + tail

def generate_sitemap(lesson_slugs: list, domains: list,
                     lastmod: dict[str, str] | None = None,
                     topic_lastmod: dict[str, str] | None = None) -> str:
    """Generate sitemap.xml with all pages.

    `lastmod` maps a lesson slug to the date its page last changed and `topic_lastmod`
    does the same for a topic slug; both are optional, and a URL with no date behind it
    is listed **without** a `<lastmod>`.

    Why the field exists at all (2026-12-04). The sitemap advertised 1,258 URLs and not
    one `<lastmod>`: a crawler could not tell a page published this morning from one that
    has not changed since the site launched, so every crawl had to re-read the whole
    corpus. On a site whose product *is* a growing corpus that is the whole crawl budget
    spent on pages nobody came to look for, and the growth story — "new lessons arrive
    every day" — is invisible to the one reader that decides how often to come back.

    Why a missing `<lastmod>` is the right answer for 59 lessons. The dates come from the
    corpus (`updated`, then `created`; see `lesson_lastmod`), and 59 published lessons
    carry neither. Filling those with the generation date would make every entry look
    fresh on every run — a `lastmod` that is always today is worth exactly as much as no
    `lastmod` at all, and crawlers learn to discount it. So the field is present where the
    repository knows a date and absent where it does not.
    """
    lesson_dates = lastmod or {}
    topic_dates = topic_lastmod or {}
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']

    def entry(loc: str, freq: str, prio: str, when: str = "") -> str:
        """One `<url>` — `<lastmod>` only when a real date backs it."""
        stamp = f"<lastmod>{when}</lastmod>" if when else ""
        return (f"  <url><loc>{loc}</loc>{stamp}"
                f"<changefreq>{freq}</changefreq><priority>{prio}</priority></url>")

    # Static **pages**. Two constraints pull against each other and the second won (2026-11-16).
    #
    # The path shape has to match how each one is served: `/search/` is a directory
    # (`docs/search/index.html`), while `docs/troubleshooting.md` is a markdown file served verbatim at
    # `/troubleshooting.md` — different routes, and advertising the directory form of a `.md` page gave a
    # 404 that no check caught (measured 2026-10-04: `/troubleshooting/` → 404, `/troubleshooting.md` → 200).
    #
    # The second constraint is what the format is *for*: a sitemap is a list of pages a crawler can index.
    # `troubleshooting.md` (`text/markdown`), `llms.txt` (`text/plain`), `skill.md` and
    # `.well-known/mcp.json` are entry points for agents, not pages — they were added on 2026-10-29 so
    # that "an entry point nobody can discover is not an entry point", and they are still discoverable
    # where it matters: `llms.txt` names them, and `docs/_headers` sends `Link: rel="alternate"` and
    # `rel="describedby"` for the two that have a header form. In a sitemap they are not an invitation,
    # they are four URLs Google will refuse to index and report back as noise — the same bucket that put
    # "soft 404" in front of a maintainer who then had to read 973 URLs to find out why.
    static = [
        ("https://misakanet.org/", "weekly", "1.0"),
        ("https://misakanet.org/search/", "weekly", "0.9"),
        # The dataset has been published since 2026-10-26 and had no entry point on the site: the files
        # were reachable if you already knew the hostname, and `DATASET.md` was the only map, which is a
        # repository document rather than a web page. A published artefact nobody can find is not
        # published.
        ("https://misakanet.org/dataset/", "weekly", "0.7"),
    ]
    for url, freq, prio in static:
        # No `<lastmod>`: these three pages are hand-written (the home page carries a generated
        # block, the other two are static), and the repository records no date for a hand edit.
        lines.append(entry(url, freq, prio))

    # Topic pages (including the /topics/ index itself). A topic page's content is the lessons
    # behind it, so its date is the newest date among them — a real date from the corpus, not a
    # guess about when the page was last rendered.
    topic_dates_all = sorted(topic_dates.values())
    index_date = topic_dates_all[-1] if topic_dates_all else ""
    lines.append(entry(f"{SITE_URL}/topics/", "weekly", "0.8", index_date))
    for domain in domains:
        lines.append(entry(f"{SITE_URL}/topics/{domain}/", "weekly", "0.8", topic_dates.get(domain, "")))

    # Lesson pages
    for slug in lesson_slugs:
        lines.append(entry(f"{SITE_URL}/lessons/{slug}/", "monthly", "0.6", lesson_dates.get(slug, "")))

    lines.append('</urlset>')
    return '\n'.join(lines) + '\n'


def _haystack(lesson: dict) -> str:
    return (lesson.get("title", "") + " " + lesson.get("summary", "") + " "
            + " ".join(lesson.get("tags", []))).lower()


def topic_plan(lessons: list, root: Path = REPO,
               markup: dict[str, str] | None = None
               ) -> tuple[dict[str, tuple[str, int]], dict[str, list[dict]]]:
    """Map topic slug -> (generated HTML, lesson count) for every topic page.

    The second return value is the lessons behind each topic page. A topic page has no
    date of its own in the corpus — it is generated from the lessons it lists — so the
    sitemap dates it by the newest date among those lessons. Returning the groups here
    is what lets that be a fact instead of a guess: the same list the page is rendered
    from, not a second, independently-derived grouping that could drift from it.
    """
    blocks = markup if markup is not None else shared_markup(root)
    pages: dict[str, tuple[str, int]] = {}
    groups: dict[str, list[dict]] = {}

    by_domain: dict[str, list] = {}
    for lesson in lessons:
        domain = lesson.get("domain", "general")
        if domain in LOCALE_DIRS:
            continue  # translation dir leaked in as a domain
        by_domain.setdefault(domain, []).append(lesson)
    for domain, group in by_domain.items():
        slug = domain.lower().replace(" ", "-").replace("/", "-")
        pages[slug] = (build_topic_page(domain, group, root=root, markup=blocks), len(group))
        groups[slug] = group

    for topic_slug, config in INTENT_TOPICS.items():
        matched = [l for l in lessons if any(kw in _haystack(l) for kw in config["keywords"])]
        if matched:
            pages[topic_slug] = (
                build_topic_page(config["title"], matched, description=config["description"],
                                 root=root, markup=blocks),
                len(matched))
            groups[topic_slug] = matched

    for topic_slug, blurb in LEGACY_TOPICS.items():
        if topic_slug in pages:
            continue
        tokens = [w for w in topic_slug.split("-") if len(w) >= 4]
        matched = [l for l in lessons if any(w in _haystack(l) for w in tokens)]
        if matched:
            pages[topic_slug] = (
                build_topic_page(topic_slug.title(), matched, description=blurb, root=root,
                                 markup=blocks),
                len(matched))
            groups[topic_slug] = matched

    return pages, groups




def build_redirects_file(rules: list[tuple[str, str]]) -> str:
    """`docs/_redirects` — the id -> slug table as a platform redirect table instead of 111 stub pages.

    Platform support (2026-10-04, verified before the stub pages were retired): the site is a Cloudflare
    **Workers Static Assets** Worker, not Pages — `wrangler.jsonc` (`misakanet-web`) names `docs/` as
    `assets.directory` and no `main`, so no Worker code runs on these paths. That matters because the
    documented rule is that `_redirects` is *not* applied to requests served by Worker code; with no
    script there is nothing to be skipped. Confirmed from the inside rather than assumed: `docs/_headers`
    sits in the same directory through the same parser, and all five of its rules are present verbatim in
    the live response for `/` and `/lessons/<slug>/` (measured 2026-10-04). The documented limits are 2,000
    static redirects and a 1,000-character line; 111 rules is 5% of the first and the longest line here is
    far under the second.

    **301, not the 302 default.** A slug is sticky — `plan_with_slugs` keeps a lesson on the URL it already
    has — so `/lessons/<id>/` is a permanent address and 301 is the truthful status. It is also the one the
    old stub could not express: a `<meta http-equiv="refresh">` is invisible to every client that is not a
    browser. `curl`, an MCP agent resolving a `misakanet_search` hit, a feed reader and a link checker all
    saw a 200 with a small HTML body, which is why the GitHub Pages side of this repository could read the
    alias as "a real page exists here" and why the secret-scanner alerts (recorded above) kept firing on the
    slug text inside those bodies.

    The source keeps its trailing slash because that is the URL the stub served: static assets default to
    `html_handling: auto-trailing-slash`, and `/lessons/<id>` (no slash) is a different request from
    `/lessons/<id>/`. Rules are sorted so the file is byte-stable across runs — an unsorted table would make
    every corpus reshuffle a spurious diff.

    **Sources are percent-encoded UTF-8; targets stay literal UTF-8.** Measured on the live site
    2026-12-30: 4/5 sampled ASCII-source rules answered 301, while **2/2 non-ASCII-source rules
    answered 404** even though the exact rules were present in the deployed `docs/_redirects` (148
    rules had a non-ASCII source). Browsers/Cloudflare normalize a request pathname to percent-
    encoded UTF-8 (`/lessons/%E5%8F%B0.../`), and Cloudflare's static-assets redirect matcher
    compares that encoded pathname against the rule source, so a raw UTF-8 source never matches.
    ``encode_redirect_path`` encodes only non-ASCII code points (ASCII rules stay byte-identical) to
    the canonical uppercase `%XX` form; targets keep emoji/CJK literal because the live Chinese
    targets already percent-encode correctly in `Location`, and pre-encoding a target is the one
    way the file comment warns could double-encode. Both directions are pinned by tests.

    **Historical aliases** come from ``data/lesson_redirects.json`` (old path -> current lesson id),
    resolved to the current slug at build time; ``LEGACY_LESSON_ALIASES`` remains the hard-coded
    fallback for the one alias that is not in the corpus map.
    """
    lines = [
        "# Generated by scripts/build_lesson_pages.py — do not edit by hand.",
        "# `/lessons/<id>/` -> `/lessons/<slug>/` for every lesson whose id is not its page slug.",
        f"# {len(rules)} rules. Cloudflare Workers Static Assets `_redirects`; see build_redirects_file().",
    ]
    lines += [
        f"{encode_redirect_path(f'/lessons/{lesson_id}/')} /lessons/{slug}/ 301"
        for lesson_id, slug in sorted(rules)
    ]
    return "\n".join(lines) + "\n"


def encode_redirect_path(path: str) -> str:
    """Percent-encode only non-ASCII code points as uppercase UTF-8 ``%XX`` (ASCII unchanged)."""
    out: list[str] = []
    for ch in path:
        if ord(ch) < 128:
            out.append(ch)
        else:
            out.extend(f"%{byte:02X}" for byte in ch.encode("utf-8"))
    return "".join(out)


def decode_redirect_path(path: str) -> str:
    return urllib.parse.unquote(path)


def load_historical_redirects(root: Path = REPO) -> dict[str, str]:
    """Load the persisted ``old /lessons/<path>/ -> current lesson_id`` map (tolerant when absent).

    A present-but-malformed file is an error: silently dropping aliases turns old live URLs into
    404s without anything going red. An absent file (e.g. a temp fixture root) is empty.
    """
    path = root / HISTORICAL_REDIRECTS
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    try:
        payload = json.loads(text)
    except ValueError as exc:
        raise ValueError(f"{HISTORICAL_REDIRECTS.as_posix()} is not valid JSON: {exc}") from exc
    if not isinstance(payload, dict) or payload.get("schema") != 1:
        raise ValueError(f"{HISTORICAL_REDIRECTS.as_posix()} must be an object with schema=1")
    aliases = payload.get("aliases")
    if not isinstance(aliases, dict):
        raise ValueError(f"{HISTORICAL_REDIRECTS.as_posix()}: aliases must be an object")
    out: dict[str, str] = {}
    for old_path, lesson_id in aliases.items():
        if not isinstance(old_path, str) or not isinstance(lesson_id, str):
            raise ValueError(f"{HISTORICAL_REDIRECTS.as_posix()}: alias keys/values must be strings")
        if not (old_path.startswith("/lessons/") and old_path.endswith("/")):
            raise ValueError(f"{HISTORICAL_REDIRECTS.as_posix()}: bad old path {old_path!r}")
        seg = old_path[len("/lessons/"):-1]
        if not seg or "/" in seg:
            raise ValueError(f"{HISTORICAL_REDIRECTS.as_posix()}: bad old path {old_path!r}")
        out[old_path] = lesson_id
    return out


def read_redirect_sources(root: Path = REPO) -> dict[str, str]:
    """`{source path: target path}` from the committed `docs/_redirects`, comments and blanks dropped.

    Tolerant by design: an unreadable or absent file is an empty table, not an exception, because every
    caller treats "no rule" as "not resolved" and reports it against the lesson it belongs to. A crash
    here would instead abort a `--check` run with a traceback and say nothing about which lesson is
    unreachable, which is the outcome this function exists to prevent.

    Deliberately unanchored on the right of the target and untyped on the code: this is a reader, not a
    validator. `tests/test_lesson_id_redirects.py` is where the table's shape is pinned, and duplicating
    those rules here would be a second place for them to be wrong.
    """
    try:
        text = (root / REDIRECTS).read_text(encoding="utf-8")
    except OSError:
        return {}
    table: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split()
        if len(parts) >= 2:
            # Return logical paths: the committed table percent-encodes non-ASCII sources for
            # Cloudflare matching, while callers compare against corpus ids/slugs.
            table[decode_redirect_path(parts[0])] = parts[1]
    return table


def assign_slugs(lessons: list, known_slugs: dict[str, str] | None = None,
                 known_titles: dict[str, str] | None = None) -> dict[str, str]:
    """The lesson-id -> page-slug map, without rendering a single page.

    Extracted from :func:`plan_with_slugs` so every consumer of the public URLs —
    the page generator and ``scripts/build_llms_full.py`` — resolves slugs with the same
    sticky-URL rule (id pin first, then title pin, then a fresh title-derived slug). A second
    implementation of this assignment would be a second answer to "which URL does this lesson
    have", and the drift would only show up as dead links in a generated index.
    """
    known = dict(known_slugs or {})
    previous_titles = dict(known_titles or {})
    by_title: dict[str, str] = {}
    for previous_id, previous_slug in known.items():
        previous_title = previous_titles.get(previous_id)
        if previous_title and previous_title not in by_title:
            by_title[previous_title] = previous_slug

    seen_slugs: dict[str, str] = {}
    assigned: dict[str, str] = {}
    for lesson in lessons:                      # pass 1: keep the existing URL
        lesson_id = lesson.get("id", "")
        title = lesson.get("title", "")
        if not title:
            continue
        keep = known.get(lesson_id) or by_title.get(title)
        if keep and keep not in seen_slugs:
            seen_slugs[keep] = title
            assigned[lesson_id] = keep
    for lesson in lessons:                      # pass 2: fresh lessons
        lesson_id = lesson.get("id", "")
        title = lesson.get("title", "")
        if not title or lesson_id in assigned:
            continue
        assigned[lesson_id] = unique_slug(title, seen_slugs)
    return assigned


def plan_with_slugs(lessons: list, known_slugs: dict[str, str] | None = None,
                    root: Path = REPO, known_titles: dict[str, str] | None = None,
                    corpus_root: Path | None = None
                    ) -> tuple[dict[str, dict], dict[str, str]]:
    """Plan every page, and return the lesson-id -> slug map that produced it.

    Slugs are **sticky**: a lesson keeps the URL it already has and only a new
    lesson gets one derived from its title. Deriving the slug from the title on
    every run meant that editing a title silently orphaned a live URL (the first
    wired run pruned 88 pages for exactly that reason) and left Google pointing at
    a 404. Sticky slugs are what a CMS does; the page content follows the title.

    Sticky is looked up **two** ways, and the second one is the fix for a gap measured on
    2026-11-30: the pin used to be keyed only by `id`, which is the file stem, so renaming a
    lesson file dropped the pin and the next run re-derived its URL from the title — 36 of 325
    renames changed a live URL, while 289 only *looked* safe because their pinned slug happened
    to equal the title-derived one (`docs/maintainer/lesson-url-pinning.md`). Pass 1 therefore
    also matches on the **title**, from the `titles` map the manifest carries.

    What each key covers, so nobody assumes more than it gives: a rename keeps its URL (title
    match), a title edit keeps its URL (id match), a lesson that is renamed *and* has its title
    edited in the same commit is a new page (neither key matches) — and that is the honest
    limit of a pin that lives outside the lesson file.
    """
    assigned = assign_slugs(lessons, known_slugs, known_titles)
    blocks = shared_markup(root)

    lesson_pages: dict[str, str] = {}
    lesson_slugs: list[str] = []
    #: slug -> the date the corpus records for that lesson, for the sitemap's `<lastmod>`.
    #: A lesson with no date in the corpus is simply absent from this map, and the sitemap
    #: then lists it without a `<lastmod>` rather than with a made-up one.
    lesson_dates: dict[str, str] = {}
    resolve_link = lesson_link_resolver(assigned, lessons)

    # Assign every `_slug` **before** rendering any page. `related_lessons` looks up *other*
    # lessons by `_slug`, so a single pass would leave each page unable to see anything published
    # after it — measured on the first attempt: 17 of 1,199 pages got an empty related list, and the
    # ones that lost it looked random because they were simply the alphabetically last.
    for lesson in lessons:
        slug = assigned.get(lesson.get("id", ""))
        if slug:
            lesson["_slug"] = slug

    for lesson in lessons:
        lesson_id = lesson.get("id", "")
        slug = assigned.get(lesson_id)
        if not slug or not lesson.get("title"):
            continue
        # The sitemap lists published lessons only. A draft still gets a page and still gets its
        # visible "Draft (not published)" notice (see `build_lesson_page`), but a sitemap entry is
        # a machine-readable claim: it says to a crawler "this is a page of this site", and it
        # carries no field in which "not published" could be written. Measured 2026-10-04: all 30
        # non-published lessons were listed with priority 0.6 and changefreq monthly — identical in
        # shape to a published lesson, so the one surface that cannot carry the notice was also the
        # one surface that could not be told apart. That was the last gap in a graded treatment the
        # repository already applies everywhere else:
        #   * the API filters drafts out — `misakanet/graphql/schema.py`, "Filter out drafts"
        #   * search ranks them lower rather than dropping them (docs/blog, 2026-06-30)
        #   * the site page labels them (#2794, "a non-published lesson page must say so,
        #     like the API already does")
        # `lessons/contrib/lesson-quality-requirements.md` states the rule outright: "Draft
        # lessons (score < 0.5) are not indexed." Maintainer decision, 2026-10-04.
        if is_published_status(lesson.get("status")):
            lesson_slugs.append(slug)
            when = lesson_lastmod(lesson)
            if when:
                lesson_dates[slug] = when
        lesson_pages[slug] = build_lesson_page(
            lesson, root=root, markup=blocks, resolve=resolve_link, lessons=lessons,
            corpus_root=corpus_root)

    topics, topic_groups = topic_plan(lessons, root=root, markup=blocks)
    # A topic page is generated from the lessons it lists, so its date is the newest date
    # among them — a date the corpus holds, not the moment the page happened to be rendered.
    topic_dates: dict[str, str] = {}
    for topic_slug, group in topic_groups.items():
        dates = [value for value in (lesson_lastmod(lesson) for lesson in group) if value]
        if dates:
            topic_dates[topic_slug] = max(dates)
    index_entries = []
    for slug, (_html, count) in topics.items():
        title = topic_display_title(slug)
        index_entries.append((slug, title, count))

    files: dict[str, str] = {}
    for slug, html in lesson_pages.items():
        files[f"docs/lessons/{slug}/index.html"] = html
    # Every id resolves too, so `/lessons/<id>/` (what a search hit hands a consumer) is not a 404 for the
    # 73 lessons whose slug is title-derived. A real page always wins: if an id happens to equal another
    # lesson's slug, the alias is dropped rather than overwriting it.
    #
    # 2026-10-04: this used to also write a stub HTML page per alias, and shipped alongside the
    # `_redirects` table for one release while the 301s were being observed. The table is now the only
    # publisher, so the stubs are pruned. Verified live before retiring them (misakanet.org, 2026-10-04):
    # `/lessons/<id>/` answers `301` with a `Location` to the slug page, and the three rules with a
    # Chinese target percent-encode correctly rather than double-encoding.
    aliases = 0
    alias_rules: list[tuple[str, str]] = []
    for lesson in lessons:
        lesson_id = str(lesson.get("id") or "")
        slug = assigned.get(lesson_id)
        if not lesson_id or not slug or lesson_id == slug:
            continue
        if f"docs/lessons/{lesson_id}/index.html" in files:
            continue
        alias_rules.append((lesson_id, slug))
        aliases += 1
    seen_redirect_sources = {f"/lessons/{lesson_id}/" for lesson_id, _slug in alias_rules}

    def add_alias(lesson_id: str, slug: str) -> None:
        nonlocal aliases
        source = f"/lessons/{lesson_id}/"
        if source in seen_redirect_sources:
            return
        # Only when the target is still generating a page: a legacy rule whose lesson was itself
        # retired would be a 301 to a 404, which ships as a working-looking redirect because nothing
        # renders a `Location` header. A real page always wins over a redirect source.
        if f"docs/lessons/{slug}/index.html" not in files:
            return
        if f"docs/lessons/{lesson_id}/index.html" in files:
            return
        seen_redirect_sources.add(source)
        alias_rules.append((lesson_id, slug))
        aliases += 1

    for lesson_id, slug in LEGACY_LESSON_ALIASES:
        add_alias(lesson_id, slug)
    # Historical old paths persisted on main: the file stores the current lesson id, and we resolve
    # it through `assigned` so the 301 follows a later retitle/rename instead of freezing an old slug.
    for old_path, lesson_id in sorted(load_historical_redirects(root).items()):
        old_segment = old_path[len("/lessons/"):-1]
        slug = assigned.get(lesson_id)
        if slug:
            add_alias(old_segment, slug)
    # Unconditional on purpose. The prune guard only deletes a file that carries GENERATOR_MARK, and a
    # `_redirects` table has no reason to carry it, so a table that stopped being emitted would sit on
    # disk forever, stale and still live, rather than being cleaned up with the rest of the output.
    # Always emitting it keeps the path in `files` (and so in the manifest) on every run. A comments-only
    # table is valid — Cloudflare ignores `#` lines — so the zero-alias case costs nothing but a header.
    files[REDIRECTS.as_posix()] = build_redirects_file(alias_rules)
    for slug, (html, _count) in topics.items():
        files[f"docs/topics/{slug}/index.html"] = html
    files["docs/topics/index.html"] = build_topics_index(index_entries, len(lessons), root=root,
                                                          markup=blocks)
    # .as_posix(), never `str(SITEMAP)`: every key of `files` is a repo-relative POSIX path
    # (that is the form `docs/.generated-pages.json` is committed in and the form
    # discover_generated() reports), and `str(Path)` on Windows would make this one key
    # `docs\sitemap.xml` — which the committed manifest then reads back as a page this run
    # no longer generates, so `check()` demands a prune of the live sitemap.
    files[SITEMAP.as_posix()] = generate_sitemap(lesson_slugs, list(topics),
                                                 lastmod=lesson_dates,
                                                 topic_lastmod=topic_dates)

    # `/search/` is hand-written, so this is an **in-place** injection between two markers rather
    # than a generated page: the generator owns only the marked region and leaves the rest alone.
    # Without it the page's HTML contains no lesson link at all (results are client-side JS), which
    # made the second-most-linked page on the site a discovery dead end.
    # Evidence first, then recency: "representative" means backed by a verification someone can
    # check, not "popular". There is no popularity signal and inventing one from request counts would
    # rank whatever a crawler hammered last week.
    evidence_ranked = sorted(
        (l for l in lessons
         if l.get("_slug") and is_published_status(l.get("status"))),
        key=lambda l: (str(l.get("evidence_level") or "E0"), str(l.get("updated") or "")),
        reverse=True,
    )
    top = [(l["_slug"], l.get("title", "Untitled")) for l in evidence_ranked]

    # `/search/` and `/` are hand-written pages; the generator owns only the region between the
    # markers. Without the search one the page's HTML has no lesson link at all (results render
    # client-side), and without the home one a crawler had no path from `/` to any lesson.
    for page, limits in ((SEARCH_PAGE, (12, 12)), (HOME_PAGE, (12, 12))):
        target = root / page
        if not target.exists():
            continue
        files[page.as_posix()] = inject_search_browse_topics(
            target.read_text(encoding="utf-8"), index_entries, top,
            limit_domains=limits[0], limit_lessons=limits[1],
            collapsible=(page == HOME_PAGE))

    return files, assigned


def plan(lessons: list, known_slugs: dict[str, str] | None = None,
         root: Path = REPO, known_titles: dict[str, str] | None = None,
         corpus_root: Path | None = None) -> dict[str, dict]:
    """Everything this generator would write, as {relative path: text}."""
    return plan_with_slugs(lessons, known_slugs, root=root, known_titles=known_titles,
                           corpus_root=corpus_root)[0]


def load_slug_map(root: Path = REPO) -> dict[str, str]:
    """The lesson-id -> slug map recorded by the previous run (may be empty)."""
    return _load_manifest_map(root, "slugs")


def load_title_map(root: Path = REPO) -> dict[str, str]:
    """The lesson-id -> title map recorded by the previous run (may be empty).

    Added 2026-11-30 because the slug pin only knew ids, and ids are file stems: renaming a file
    looked like a new lesson. A manifest written before this date has no `titles` key, so the map
    is empty and behaviour is exactly what it was — the second lookup simply never matches.
    """
    return _load_manifest_map(root, "titles")


def _load_manifest_map(root: Path, key: str) -> dict[str, str]:
    for candidate in (root / STICKY_MANIFEST, root / MANIFEST):
        try:
            manifest = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        value = manifest.get(key)
        return dict(value) if isinstance(value, dict) else {}
    return {}


def discover_generated(root: Path) -> set[str]:
    """Paths this generator owns today: manifest ∪ marker-bearing pages on disk."""
    owned: set[str] = set()
    manifest = root / MANIFEST
    try:
        owned |= set(json.loads(manifest.read_text(encoding="utf-8")).get("pages", []))
    except (OSError, ValueError):
        pass
    for base in (LESSONS_DIR, TOPICS_DIR):
        for page in sorted((root / base).glob("*/index.html")):
            try:
                if GENERATOR_MARK in page.read_text(encoding="utf-8"):
                    owned.add(str(page.relative_to(root).as_posix()))
            except OSError:
                continue
    return owned


def sync(files: dict[str, str], *, root: Path = REPO,
         slugs: dict[str, str] | None = None,
         titles: dict[str, str] | None = None) -> dict[str, list[str]]:
    """Write planned pages, prune pages this generator no longer produces."""
    result = {"written": [], "pruned": [], "kept": []}
    for rel, text in files.items():
        path = root / rel
        try:
            current = path.read_text(encoding="utf-8")
        except OSError:
            current = None
        if current != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            # `newline="\n"` is load-bearing on Windows: without it `write_text` translates every
            # "\n" into "\r\n", so a Windows run rewrites all 1,258 sitemap lines (and the whole
            # manifest) as a diff that looks like a content change and is not one. The repository
            # stores LF, and the bytes a Linux CI run produces must be the bytes a Windows run
            # produces — otherwise the committed artifact is whatever the last contributor's
            # platform happened to write.
            path.write_text(text, encoding="utf-8", newline="\n")
            result["written"].append(rel)

    for rel in sorted(discover_generated(root) - set(files)):
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if GENERATOR_MARK not in text:
            result["kept"].append(rel)   # not ours — never delete
            continue
        path.unlink()
        result["pruned"].append(rel)
        try:
            path.parent.rmdir()          # only succeeds when empty
        except OSError:
            pass

    # The lesson-id -> slug map is what makes URLs sticky across title edits; keep
    # the previous map when the caller does not supply one. `titles` is the second key the pin
    # reads after a **rename** moved a lesson to a new id (2026-11-30, `load_title_map`).
    slug_map = slugs if slugs is not None else load_slug_map(root)
    title_map = titles if titles is not None else load_title_map(root)
    # Written only when the text differs, for the same reason `sync()` does it: an unconditional
    # write bumps the file's mtime, and on a checkout where `core.autocrlf` translates line endings
    # an unconditional `newline="\n"` write makes `git status` report this manifest as modified
    # while its bytes are identical. Measured 2026-12-04: that turned
    # `test_the_generators_are_a_no_op_on_an_unchanged_corpus` red on all three Windows CI legs
    # while passing on Linux and passing on `main` — because `main` had no `newline=` here, so its
    # Windows write happened to match what autocrlf had checked out.
    manifest_text = json.dumps({"generator": "scripts/build_lesson_pages.py",
                                "pages": sorted(files),
                                "slugs": dict(sorted(slug_map.items())),
                                "titles": dict(sorted(title_map.items()))},
                               indent=2, ensure_ascii=False) + "\n"
    manifest_path = root / MANIFEST
    try:
        unchanged = manifest_path.read_text(encoding="utf-8") == manifest_text
    except OSError:
        unchanged = False
    if not unchanged:
        manifest_path.write_text(manifest_text, encoding="utf-8", newline="\n")
    return result


def check(files: dict[str, str], *, root: Path = REPO) -> list[str]:
    """Report drift between disk and what this generator would write."""
    problems = []
    for rel, text in files.items():
        path = root / rel
        try:
            current = path.read_text(encoding="utf-8")
        except OSError:
            problems.append(f"{rel}: missing (would be created)")
            continue
        if current != text:
            problems.append(f"{rel}: out of date")
    for rel in sorted(discover_generated(root) - set(files)):
        problems.append(f"{rel}: no longer generated (would be pruned)")
    return problems


def unpageable_lessons(lessons: list) -> list[str]:
    """Lessons that can never get a page, each named by id with the reason why.

    Why this exists (2026-09-30): both passes of `plan_with_slugs` had `if not title: continue`
    and the page loop skipped a lesson with no title a third time, so an untitled lesson got no
    page and **no gate fired**. `--check` cannot see it either — it compares this generator's
    plan against the pages this generator wrote, and both come from the same index, so a lesson
    that was never planned cannot show up as drift. `scripts/lesson_gate.py` requires a title on
    the PR path, but nothing checked the *index*: a `title:` key with an empty value, or a title
    that `slugify()` empties out (e.g. one made only of emoji), reached the generator unopposed.
    """
    problems: list[str] = []
    seen: set[str] = set()
    for index, lesson in enumerate(lessons):
        lesson_id = lesson.get("id") or f"<entry #{index} with no id>"
        if lesson_id in seen:
            continue
        seen.add(lesson_id)
        title = lesson.get("title")
        if not isinstance(title, str) or not title.strip():
            problems.append(
                f"{lesson_id}: no usable `title` (got {title!r}) — no slug can be derived, so no "
                f"page is generated and nothing the lesson owns is reachable")
        elif not slugify(title):
            problems.append(
                f"{lesson_id}: title {title!r} slugifies to an empty string — no page URL can be "
                f"derived from it")
    return problems


def corpus_page_problems(lessons: list, *, root: Path = REPO) -> list[str]:
    """Every lesson in the corpus must have a page on disk — derived WITHOUT the plan.

    The page URL is not re-derived from the title while a slug is on record: the slug map the
    previous run wrote to `docs/.generated-pages.json` is the authority, because slugs are sticky
    and re-deriving on every run is what orphaned 88 live URLs once. `docs/lessons/<id>/index.html`
    is accepted as well, since the generator also writes an id alias page for a lesson whose id
    differs from its slug (2026-09-29). Accepting the alias cannot hide a missing live page: the
    alias is a redirect *to* `/lessons/<slug>/`, and the plan-versus-disk comparison in the same
    `--check` run still carries the slug page, so the missing URL is reported on its own (pinned in
    tests/test_lesson_page_generator.py). Only a lesson **absent from the slug map** is probed at its
    title-derived URL, and that is reported as its own defect rather than counted as healthy: the
    recorded slug is what keeps a live URL sticky.

    This reads the corpus and the manifest, never `plan_with_slugs()`, so it can notice a lesson the
    plan left out — the class `check()` is structurally blind to.
    """
    if not lessons:
        return []
    slugs = load_slug_map(root)
    if not slugs:
        # One named problem, not one per lesson: with no slug map every URL is unknown, and
        # "no page on disk" would be said about the 70+ lessons whose slug differs from their id.
        return [f"{MANIFEST.as_posix()} carries no lesson-id -> slug map, so no lesson's page URL "
                f"is knowable — run `python3 scripts/build_lesson_pages.py` to record it"]

    # Which id the table redirects, read from the committed `docs/_redirects` rather than recomputed.
    # Recomputing it here would be a second implementation of the alias rule, and the two drifting is
    # how a lesson ends up "resolved" by this check and 404ing in production.
    redirect_sources = read_redirect_sources(root)

    problems: list[str] = []
    for lesson in lessons:
        lesson_id = lesson.get("id") or ""
        if not lesson_id:
            problems.append("a corpus entry has no `id` — nothing can map it to a page")
            continue
        # `or None` is load-bearing: `plan_with_slugs` writes `""` into the slug map for a title that
        # slugifies to nothing, and `""` would otherwise index `docs/lessons/index.html` — the lessons
        # *directory* index — as if it were this lesson's page. Found 2026-09-30 by removing the
        # unpageable gate and watching this check accept the directory index as a page.
        slug = slugs.get(lesson_id) or None
        alias_page = LESSONS_DIR / lesson_id / "index.html"
        if slug is not None:
            candidates = [LESSONS_DIR / slug / "index.html"]
            if lesson_id != slug:
                candidates.append(alias_page)
            # Deliberately NOT the title-derived URL: when a slug is on record, a page at another
            # URL does not make the live one reachable.
            if any((root / candidate).is_file() for candidate in candidates):
                continue
            # 2026-10-04: the alias page is retired, so `/lessons/<id>/` resolves through the
            # `_redirects` table instead. Accepted only when the table actually carries this id *and*
            # points it at the recorded slug — a rule pointing somewhere else does not resolve this
            # lesson, it sends a reader to a different one.
            target = redirect_sources.get(f"/lessons/{lesson_id}/")
            if target == f"/lessons/{slug}/":
                continue
            if target is not None:
                problems.append(
                    f"lesson {lesson_id!r}: {REDIRECTS.as_posix()} sends /lessons/{lesson_id}/ to "
                    f"{target}, but its recorded slug is /lessons/{slug}/ — the id resolves to the "
                    f"wrong lesson")
                continue
            problems.append(
                f"lesson {lesson_id!r}: no page on disk — looked for "
                + " and ".join(candidate.as_posix() for candidate in candidates)
                + f", and {REDIRECTS.as_posix()} carries no rule for /lessons/{lesson_id}/")
            continue
        # No recorded slug: the manifest is behind the corpus (a lesson new to the index, or a
        # hand-trimmed manifest). Say which of the two it is; both are failures, for the reason
        # `plan_with_slugs` gives — an unrecorded slug is a URL that can be re-derived and orphaned.
        derived = slugify(lesson.get("title") or "") if isinstance(lesson.get("title"), str) else ""
        derived_page = LESSONS_DIR / derived / "index.html" if derived else None
        found = next((page for page in (derived_page, alias_page)
                      if page is not None and (root / page).is_file()), None)
        if found is None:
            problems.append(
                f"lesson {lesson_id!r}: no page on disk and no slug recorded for its id in "
                f"{MANIFEST.as_posix()} — the page generator has never planned it")
        else:
            problems.append(
                f"lesson {lesson_id!r}: {MANIFEST.as_posix()} records no slug for its id, though the "
                f"page {found.as_posix()} is on disk — the recorded slug is what keeps a live URL "
                f"sticky, so the next run can re-derive it and orphan this page")
    return problems


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="report drift without writing; exit 1 if stale")
    parser.add_argument("--quiet", action="store_true", help="silent on success")
    parser.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    parser.add_argument(
        "--corpus-dir", default=None,
        help="root of a verified D1 corpus snapshot (default: MISAKANET_D1_CORPUS_DIR, else live D1)")
    args = parser.parse_args(argv)
    from scripts import export_d1_snapshots as d1_snapshot

    try:
        with d1_snapshot.open_corpus_snapshot(args.corpus_dir) as corpus_root:
            return _run(args, corpus_root)
    except d1_snapshot.SnapshotExportError as exc:
        print(f"❌ D1 corpus snapshot unavailable: {exc}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, corpus_root: Path) -> int:

    lessons = json.loads((args.root / LESSONS_JSON).read_text(encoding="utf-8"))

    # A lesson that can never get a page is a hard error in BOTH modes, and it is reported before
    # anything is written: planning around it is what used to leave it silently page-less
    # (2026-09-30). Refusing rather than writing a half-synced tree is the same call
    # `update_lessons_json.py` makes when the count SSOT cannot be refreshed.
    unpageable = unpageable_lessons(lessons)
    if unpageable:
        print(f"❌ {len(unpageable)} lesson(s) in {LESSONS_JSON.as_posix()} can never get a page:",
              file=sys.stderr)
        for item in unpageable[:20]:
            print(f"  - {item}", file=sys.stderr)
        if len(unpageable) > 20:
            print(f"  … and {len(unpageable) - 20} more", file=sys.stderr)
        print("\nFix: give each one a real `title` in its frontmatter (lesson_gate.py requires one). "
              "Until then no page is generated for it and the site has nothing behind a search hit.",
              file=sys.stderr)
        return 1

    known_slugs = load_slug_map(args.root)
    known_titles = load_title_map(args.root)
    files, slug_map = plan_with_slugs(lessons, known_slugs, root=args.root,
                                      known_titles=known_titles, corpus_root=corpus_root)
    if not args.quiet:
        print(f"Loaded {len(lessons)} lessons")
        print(f"Planned {sum(1 for p in files if p.startswith('docs/lessons/'))} lesson pages "
              f"+ {sum(1 for p in files if p.startswith('docs/topics/'))} topic pages + sitemap")

    if args.check:
        # Two independent gates. `check()` is the plan-versus-disk comparison; the corpus walk is
        # the relation the plan cannot express, so the two are reported separately (2026-09-30).
        problems = check(files, root=args.root)
        corpus_problems = corpus_page_problems(lessons, root=args.root)
        if problems or corpus_problems:
            if problems:
                print(f"❌ generated pages are stale ({len(problems)} path(s)):", file=sys.stderr)
                for problem in problems[:20]:
                    print(f"  - {problem}", file=sys.stderr)
                if len(problems) > 20:
                    print(f"  … and {len(problems) - 20} more", file=sys.stderr)
            if corpus_problems:
                print(f"❌ the corpus and the pages on disk disagree "
                      f"({len(corpus_problems)} problem(s)):", file=sys.stderr)
                for problem in corpus_problems[:20]:
                    print(f"  - {problem}", file=sys.stderr)
                if len(corpus_problems) > 20:
                    print(f"  … and {len(corpus_problems) - 20} more", file=sys.stderr)
            print("\nFix: python3 scripts/build_lesson_pages.py", file=sys.stderr)
            return 1
        if not args.quiet:
            print("✅ every generated page matches the index")
            print(f"✅ every one of the {len(lessons)} lessons in {LESSONS_JSON.as_posix()} has a page")
        return 0

    result = sync(files, root=args.root, slugs=slug_map,
                  titles={l.get("id", ""): l.get("title", "") for l in lessons
                          if l.get("id") and l.get("title")})
    if not args.quiet:
        # "Kept sticky" counts both keys: after a rename the id no longer matches, and the pin that
        # preserved the URL is the title one. Counting only `known_slugs` would report every renamed
        # lesson as having lost its URL when it had not.
        known_by_title = {known_titles[pid]: known_slugs[pid]
                          for pid in known_slugs if known_titles.get(pid)}
        title_of = {l.get("id", ""): l.get("title", "") for l in lessons}
        sticky = sum(1 for lesson_id, slug in slug_map.items()
                     if known_slugs.get(lesson_id) == slug
                     or known_by_title.get(title_of.get(lesson_id, "")) == slug)
        print(f"Wrote/updated {len(result['written'])} pages, pruned {len(result['pruned'])} stale pages "
              f"({sticky} URL(s) kept sticky)")
        for rel in result["pruned"][:10]:
            print(f"  pruned {rel}")
        if len(result["pruned"]) > 10:
            print(f"  … and {len(result['pruned']) - 10} more")
        if result["kept"]:
            print(f"Kept {len(result['kept'])} unmanaged page(s) (no generator marker): "
                  + ", ".join(result["kept"][:5]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
