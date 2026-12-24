#!/usr/bin/env python3
"""GHSA-57mx-7389-gxxr — stored XSS via an unescaped lesson title in the homepage's no-match
"Popular:" suggestions.

`docs/index.html` renders the homepage search. When a query matches nothing it shows a
"Popular: A, B, C" line built from the *titles* of the first few lessons. Lesson titles come
from frontmatter and are attacker-influenced (a merged lesson can carry any title), and that
line was concatenated straight into `container.innerHTML`:

    const suggestions = _allLessons….slice(0, 3).map(l => l.title).join(', ');
    container.innerHTML = '… Popular: ' + suggestions + '</div>' + …

So a lesson titled `<img src=x onerror=…>` ran script on every visitor whose search returned no
match. The matched-results branch below already wraps each title in `DOMPurify.sanitize`; this
pins that the suggestions branch escapes them too.

The check is source-shaped (the repo has no jsdom harness for the homepage), so it carries its
own self-test: the pre-fix expression must be rejected, or the gate proves nothing.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / "docs" / "index.html"

_ESCAPE_CALL = re.compile(r"(?:escapeHTML|DOMPurify\.sanitize)\(\s*l\.title")


def _suggestions_expr(html: str) -> str:
    match = re.search(r"const suggestions = (.+?);", html, re.S)
    assert match, (
        "the no-match `const suggestions = …;` assignment moved — re-point this test at whatever "
        "builds the 'Popular:' line now (docs/index.html, searchLessons)"
    )
    return match.group(1)


def _is_escaped(expr: str) -> bool:
    """A title is escaped iff it is passed through escapeHTML/DOMPurify while being mapped."""
    mapped = re.search(r"\.map\(\s*l\s*=>\s*(?:escapeHTML|DOMPurify\.sanitize)\(\s*l\.title", expr)
    return bool(mapped or _ESCAPE_CALL.search(expr))


def test_homepage_suggestions_escape_lesson_titles() -> None:
    html = INDEX.read_text(encoding="utf-8")
    expr = _suggestions_expr(html)
    assert _is_escaped(expr), (
        "lesson titles are interpolated into the homepage 'Popular:' innerHTML without escaping "
        f"(GHSA-57mx-7389-gxxr): {expr!r}"
    )
    # The exact vulnerable shape must not come back, even inside a helper.
    assert not re.search(r"\.map\(\s*l\s*=>\s*l\.title\s*\)", expr), (
        "raw `.map(l => l.title)` is back in the suggestions builder"
    )


def test_the_detector_rejects_the_vulnerable_shape() -> None:
    """Self-test: without this the gate could pass on a page that still has the bug."""
    vulnerable = "_allLessons.filter(isSearchableLesson).slice(0, 3).map(l => l.title).join(', ')"
    assert not _is_escaped(vulnerable), "detector wrongly accepts the raw-title shape"

    for fixed in (
        "_allLessons.filter(isSearchableLesson).slice(0,3).map(l => escapeHTML(l.title)).join(', ')",
        "_allLessons.filter(isSearchableLesson).slice(0,3).map(l => DOMPurify.sanitize(l.title)).join(', ')",
    ):
        assert _is_escaped(fixed), f"detector wrongly rejects a correctly escaped shape: {fixed!r}"
