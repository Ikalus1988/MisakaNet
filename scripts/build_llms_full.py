#!/usr/bin/env python3
"""Generate docs/llms-full.txt from the canonical lesson index and pinned page slugs.

Why this exists (2026-12-28)
----------------------------
``docs/llms-full.txt`` was the published "full page index" advertised by
``docs/.well-known/agent.json`` (``endpoints.llmsFull``) and ``docs/.well-known/api-catalog``.
Nothing generated it after the original hand-curated pass, so by 2026-12-27 it still said
``## Lessons (205)`` while ``data/lessons.json`` and ``docs/lessons/`` held 1381 lessons, and 88
of its 205 lesson URLs pointed at ``docs/lessons/<slug>/index.html`` directories that did not
exist. A reader that trusted the index followed dead links and was told a stale corpus size.

What it generates
-----------------
* ``## Lessons (N)`` — one line per row in ``data/lessons.json`` (the count is read from the
  canonical index, never written in this file), with the URL achieved by the same sticky-slug
  rule as ``scripts/build_lesson_pages.py`` (``assign_slugs``: id pin, title pin, then a fresh
  title slug). Page directories are stored on disk as raw UTF-8 slugs; the site's canonical
  URLs and sitemap use those same raw UTF-8 slugs, so the generator emits them the same way.
* ``## Guides & articles (G)`` — the reference guides under ``docs/*.md`` (the same set the old
  hand list carried; see ``NON_GUIDE_DOCS``). Count derived from the discovered files.
* ``## Sections (S)`` — the static site sections (``install``, ``journey``, ``search``), each
  resolving to ``docs/<slug>/index.html``.
* The fixed ``## Support`` and ``## Primary interfaces`` footer.

``--check`` is the gate, and it checks **the filesystem as well as the text**: every lesson URL
must resolve to ``docs/lessons/<slug>/index.html``, every guide/section URL to a real source page,
the ``Lessons`` heading count and bullet count must equal ``sync_lesson_count.canonical_count()``.
It is also called by ``update_lessons_json.py`` whenever the canonical index changes, so the
daily/day-to-day generators refresh this file alongside the other main-side derived artifacts.

Usage
-----
    python3 scripts/build_llms_full.py            # regenerate docs/llms-full.txt
    python3 scripts/build_llms_full.py --check    # CI gate; exit 1 on drift/dead target
    python3 scripts/build_llms_full.py --quiet
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.parse
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.append(str(REPO / "scripts"))

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

from build_lesson_pages import (  # noqa: E402
    SITE_URL,
    assign_slugs,
    load_slug_map,
    load_title_map,
)
from scripts.sync_lesson_count import canonical_count  # noqa: E402
from scripts.write_if_changed import write_if_changed  # noqa: E402

OUTPUT = Path("docs") / "llms-full.txt"
LESSONS_JSON = Path("data") / "lessons.json"
DOCS_DIR = Path("docs")
LESSONS_PAGES_DIR = Path("docs") / "lessons"

#: Reference guides live as ``docs/<slug>.md`` and the published URL is ``/<slug>/``. These eight
#: docs pages are deliberately not guides (maintainer notes, policy pages, dated reports, install
#: detail); everything else under ``docs/*.md`` is discovered, so the old hand-kept list cannot
#: go stale as new guides are added.
NON_GUIDE_DOCS = frozenset({
    "CI",
    "auth",
    "collection-boundary",
    "compatibility",
    "dsh-installation",
    "maintenance",
    "mcp-eval-20260903",
    "mcp-intake-guide",
})

#: Static sections whose URL is ``/<slug>/`` served by ``docs/<slug>/index.html``.
SECTION_SLUGS = ("install", "journey", "search")

_HEADING = re.compile(r"^## (Lessons|Guides & articles|Sections) \((\d+)\)$")
_BULLET = re.compile(
    r"^- \[(Lesson|Guide|Section): ([^\]]+)\]\((https://misakanet\.org/[^)]+)\)$"
)
_KIND_FOR_SECTION = {"Lessons": "Lesson", "Guides & articles": "Guide", "Sections": "Section"}


def _load_lessons(root: Path) -> list:
    data = json.loads((root / LESSONS_JSON).read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise TypeError(f"{LESSONS_JSON}: root must be a list")
    return data


def _guide_slugs(root: Path) -> list[str]:
    docs = root / DOCS_DIR
    if not docs.is_dir():
        return []
    return sorted(
        path.stem for path in docs.glob("*.md")
        if path.is_file() and path.stem not in NON_GUIDE_DOCS
    )


def _lesson_slug_map(root: Path, lessons: list) -> dict[str, str]:
    """Pinned lesson-id -> page-slug map, identical to what build_lesson_pages will use."""
    assigned = assign_slugs(lessons, load_slug_map(root), load_title_map(root))
    missing = [str(lesson.get("id", "")) for lesson in lessons
               if not assigned.get(str(lesson.get("id", "")))]
    if missing:
        raise ValueError(
            "lessons without a page slug (no title or unpageable): " + ", ".join(missing[:10]))
    return assigned


def render(root: Path = REPO) -> str:
    """The exact llms-full.txt content derived from `root`'s corpus and docs pages."""
    root = Path(root)
    lessons = _load_lessons(root)
    slugs = _lesson_slug_map(root, lessons)
    guides = _guide_slugs(root)

    lines = [
        "# MisakaNet — Full index",
        "",
        "MisakaNet is a Git-backed failure lesson network for AI coding agents.",
        "This is the full page index (llms-full.txt). For the curated summary, see llms.txt.",
        "",
        f"## Lessons ({len(lessons)})",
        "",
    ]
    for lesson in lessons:
        slug = slugs[str(lesson.get("id", ""))]
        lines.append(f"- [Lesson: {slug}]({SITE_URL}/lessons/{slug}/)")
    lines += ["", f"## Guides & articles ({len(guides)})", ""]
    for slug in guides:
        lines.append(f"- [Guide: {slug}]({SITE_URL}/{slug}/)")
    lines += ["", f"## Sections ({len(SECTION_SLUGS)})", ""]
    for slug in SECTION_SLUGS:
        lines.append(f"- [Section: {slug}]({SITE_URL}/{slug}/)")
    lines += [
        "",
        "## Support",
        "",
        "Star the repository if MisakaNet helps: https://github.com/Ikalus1988/MisakaNet",
        "",
        "## Primary interfaces",
        "",
        "- **MCP:** https://misakanet.org/mcp",
        "- **Search:** https://misakanet.org/search/",
        "- **Repository:** https://github.com/Ikalus1988/MisakaNet",
        "",
    ]
    return "\n".join(lines)


def _safe_slug(raw: str) -> str | None:
    """Decode a URL path segment to the on-disk slug, or None when it cannot be a page name."""
    try:
        decoded = urllib.parse.unquote(raw, errors="strict")
    except UnicodeDecodeError:
        return None
    if not decoded or decoded != decoded.strip():
        return None
    if decoded in (".", "..") or any(ch in decoded for ch in "/\\\x00\r\n\t?#"):
        return None
    return decoded


def _resolve_guide(root: Path, slug: str) -> bool:
    docs = root / DOCS_DIR
    return any(
        (docs / candidate).is_file()
        for candidate in (f"{slug}.md", Path(slug) / "index.html", f"{slug}.html")
    )


def validate_document(root: Path, text: str) -> list[str]:
    """Problems with one llms-full document against `root`'s corpus and local files.

    Reads the document itself and the filesystem, so a page deleted from `root` makes this red
    even when the document is byte-identical to what the generator would write today.
    """
    root = Path(root)
    problems: list[str] = []
    expected_count = canonical_count(root)

    headings: dict[str, int] = {}
    bullets: dict[str, list[tuple[str, str, str]]] = {}
    current: str | None = None
    for lineno, line in enumerate(text.splitlines(), 1):
        heading = _HEADING.match(line)
        if heading:
            name, count = heading.group(1), int(heading.group(2))
            if name in headings:
                problems.append(f"{OUTPUT}:{lineno}: duplicate section heading {name!r}")
            headings[name] = count
            current = name
            bullets.setdefault(name, [])
            continue
        if line.startswith("## "):
            current = None
            continue
        bullet = _BULLET.match(line)
        if bullet:
            kind, label, url = bullet.groups()
            if current is not None and _KIND_FOR_SECTION.get(current) != kind:
                problems.append(
                    f"{OUTPUT}:{lineno}: {kind} bullet is in the {current!r} section")
            if current is not None:
                bullets[current].append((label, url, str(lineno)))
            continue
        if line.startswith("- [") and current in bullets:
            problems.append(f"{OUTPUT}:{lineno}: malformed index bullet: {line[:120]!r}")

    for section in ("Lessons", "Guides & articles", "Sections"):
        if section not in headings:
            problems.append(f"{OUTPUT}: missing section heading '## {section} (N)'")
            continue
        items = bullets.get(section, [])
        if headings[section] != len(items):
            problems.append(
                f"{OUTPUT}: '## {section} ({headings[section]})' disagrees with "
                f"{len(items)} listed item(s)")

    if "Lessons" in headings and headings["Lessons"] != expected_count:
        problems.append(
            f"{OUTPUT}: Lessons heading says {headings['Lessons']}, canonical count is "
            f"{expected_count}")

    seen_lessons: set[str] = set()
    for label, url, lineno in bullets.get("Lessons", []):
        prefix = f"{SITE_URL}/lessons/"
        if not url.startswith(prefix) or not url.endswith("/"):
            problems.append(f"{OUTPUT}:{lineno}: malformed lesson URL {url!r}")
            continue
        segment = url[len(prefix):-1]
        slug = _safe_slug(segment)
        if slug is None:
            problems.append(f"{OUTPUT}:{lineno}: unsafe/invalid lesson URL segment {segment!r}")
            continue
        if slug in seen_lessons:
            problems.append(f"{OUTPUT}:{lineno}: duplicate lesson URL for slug {slug!r}")
        seen_lessons.add(slug)
        if label != slug:
            problems.append(
                f"{OUTPUT}:{lineno}: lesson label {label!r} does not match URL slug {slug!r}")
        page = root / LESSONS_PAGES_DIR / slug / "index.html"
        if not page.is_file():
            problems.append(
                f"{OUTPUT}:{lineno}: lesson URL {url} has no local page "
                f"({LESSONS_PAGES_DIR.as_posix()}/{slug}/index.html)")
    if len(seen_lessons) != expected_count and "Lessons" in headings:
        problems.append(
            f"{OUTPUT}: {len(seen_lessons)} distinct lesson target(s), canonical count is "
            f"{expected_count}")

    seen_guides: set[str] = set()
    for label, url, lineno in bullets.get("Guides & articles", []):
        prefix = f"{SITE_URL}/"
        if not url.startswith(prefix) or not url.endswith("/"):
            problems.append(f"{OUTPUT}:{lineno}: malformed guide URL {url!r}")
            continue
        segment = url[len(prefix):-1]
        slug = _safe_slug(segment)
        if slug is None or "/" in segment:
            problems.append(f"{OUTPUT}:{lineno}: unsafe/invalid guide URL segment {segment!r}")
            continue
        if slug in seen_guides:
            problems.append(f"{OUTPUT}:{lineno}: duplicate guide URL for slug {slug!r}")
        seen_guides.add(slug)
        if label != slug:
            problems.append(
                f"{OUTPUT}:{lineno}: guide label {label!r} does not match URL slug {slug!r}")
        if not _resolve_guide(root, slug):
            problems.append(
                f"{OUTPUT}:{lineno}: guide URL {url} has no local source page "
                f"(docs/{slug}.md or docs/{slug}/index.html)")

    seen_sections: set[str] = set()
    for label, url, lineno in bullets.get("Sections", []):
        prefix = f"{SITE_URL}/"
        if not url.startswith(prefix) or not url.endswith("/"):
            problems.append(f"{OUTPUT}:{lineno}: malformed section URL {url!r}")
            continue
        segment = url[len(prefix):-1]
        slug = _safe_slug(segment)
        if slug is None or "/" in segment:
            problems.append(f"{OUTPUT}:{lineno}: unsafe/invalid section URL segment {segment!r}")
            continue
        if slug in seen_sections:
            problems.append(f"{OUTPUT}:{lineno}: duplicate section URL for slug {slug!r}")
        seen_sections.add(slug)
        if label != slug:
            problems.append(
                f"{OUTPUT}:{lineno}: section label {label!r} does not match URL slug {slug!r}")
        if not (root / DOCS_DIR / slug / "index.html").is_file():
            problems.append(
                f"{OUTPUT}:{lineno}: section URL {url} has no local page "
                f"(docs/{slug}/index.html)")

    return problems


def problems(root: Path = REPO, text: str | None = None) -> list[str]:
    """Every reason `root`'s llms-full.txt is stale or points at nothing, or [] when healthy."""
    root = Path(root)
    if text is None:
        try:
            text = (root / OUTPUT).read_text(encoding="utf-8")
        except OSError as exc:
            return [f"{OUTPUT}: unreadable ({exc}) — run python3 scripts/build_llms_full.py"]

    issues: list[str] = []
    try:
        expected = render(root)
    except Exception as exc:  # noqa: BLE001 - the gate must report a bad corpus, not traceback
        issues.append(f"{OUTPUT}: could not derive expected index ({exc})")
    else:
        if text != expected:
            issues.append(
                f"{OUTPUT}: stale — differs from the generated index "
                "(run python3 scripts/build_llms_full.py)")
    issues.extend(validate_document(root, text))
    return issues


def sync(root: Path = REPO) -> bool:
    """Write `root`'s llms-full.txt when its content differs. Returns True when it wrote."""
    root = Path(root)
    payload = render(root)
    return write_if_changed(root / OUTPUT, payload)


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="verify only; exit 1 on drift or a lesson URL with no local page")
    parser.add_argument("--quiet", action="store_true", help="silent on success")
    parser.add_argument("--root", type=Path, default=REPO, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    root = args.root

    if args.check:
        issues = problems(root)
        if issues:
            for issue in issues[:50]:
                print(f"❌ {issue}", file=sys.stderr)
            if len(issues) > 50:
                print(f"… and {len(issues) - 50} more", file=sys.stderr)
            print("Fix: python3 scripts/build_llms_full.py", file=sys.stderr)
            return 1
        if not args.quiet:
            print(f"✅ {OUTPUT.as_posix()} matches the corpus ({canonical_count(root)} lessons)")
        return 0

    wrote = sync(root)
    if not args.quiet:
        if wrote:
            print(f"✅ {OUTPUT.as_posix()} updated ({canonical_count(root)} lessons)")
        else:
            print(f"✅ {OUTPUT.as_posix()} already current ({canonical_count(root)} lessons)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
