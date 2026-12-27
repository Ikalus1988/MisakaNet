#!/usr/bin/env python3
"""The collection-boundary page must keep matching the rule files it describes (#3964).

The page states, for a reader, what MisakaNet collects and what a crawler may do, then hands them a
command that proves it. The failure mode that matters is a policy page that drifts from `robots.txt`
(or from `llms.txt`) and nobody notices — so this test derives the expected output from the files
themselves and compares it with what the page prints.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PAGE = REPO / "docs" / "collection-boundary.md"
ROBOTS = REPO / "docs" / "robots.txt"
LLMS_RELPATHS = ("docs/llms.txt", "docs/.well-known/llms.txt")
MKDOCS = REPO / "mkdocs.yml"


def _fenced_blocks(text: str) -> list[str]:
    return re.findall(r"^```[^\n]*\n(.*?)^```", text, re.DOTALL | re.MULTILINE)


def _robots_facts() -> set[str]:
    """The lines the page's command prints, computed from robots.txt (not copied from the page)."""
    facts: set[str] = set()
    for raw in ROBOTS.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("Sitemap:") or line.startswith("Content-Signal:"):
            facts.add(line)
        elif line.startswith("Disallow:"):
            facts.add(line)
    return facts


def _page_expected_block() -> str:
    blocks = _fenced_blocks(PAGE.read_text(encoding="utf-8"))
    for block in blocks:
        if any(ln.strip().startswith("Sitemap: http") for ln in block.splitlines()):
            return block
    raise AssertionError("the page has no expected-output block that lists the Sitemap URL")


def test_page_exists_and_states_the_boundary_in_five_bullets_or_fewer():
    assert PAGE.is_file(), "docs/collection-boundary.md is missing"
    text = PAGE.read_text(encoding="utf-8")
    match = re.search(r"^## In five bullets\s*$(.*?)^## ", text, re.DOTALL | re.MULTILINE)
    assert match, "the page has no 'In five bullets' section"
    bullets = [ln for ln in match.group(1).splitlines() if ln.strip().startswith("- ")]
    assert 1 <= len(bullets) <= 5, f"the boundary must be 5 bullets or fewer, found {len(bullets)}"


def test_the_expected_output_matches_robots_txt():
    page_block = _page_expected_block()
    page_lines = {ln.strip() for ln in page_block.splitlines() if ln.strip()}
    assert page_lines == _robots_facts(), (
        "the collection-boundary page's expected output no longer matches docs/robots.txt\n"
        f"  page:   {sorted(page_lines)}\n  robots: {sorted(_robots_facts())}"
    )
    # The command in the page has to actually read robots.txt, or the "check it yourself" is theatre.
    command_blocks = [b for b in _fenced_blocks(PAGE.read_text(encoding="utf-8")) if "robots.txt" in b]
    assert command_blocks, "the page has no command block that reads robots.txt"


def missing_collection_boundary_links(root: Path = REPO) -> list[str]:
    """Which llms.txt copy (canonical and served `.well-known`) lacks the boundary link."""
    return [
        rel for rel in LLMS_RELPATHS
        if "collection-boundary" not in (root / rel).read_text(encoding="utf-8")
    ]


def test_the_page_is_linked_from_both_llms_copies_and_robots():
    missing = missing_collection_boundary_links()
    assert not missing, f"{missing} do not link the collection-boundary page"
    header = ROBOTS.read_text(encoding="utf-8").splitlines()[:3]
    assert any("collection-boundary" in ln for ln in header), \
        "docs/robots.txt header comment does not link the collection-boundary page"


def test_removing_the_link_from_the_served_llms_copy_fails_the_check(tmp_path):
    """The served `.well-known` copy is the bytes static hosting sends; it cannot lose the link."""
    for rel in LLMS_RELPATHS:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / rel, target)
    served = tmp_path / "docs" / ".well-known" / "llms.txt"
    lines = served.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if "collection-boundary" not in line]
    assert len(kept) < len(lines), "fixture no longer finds collection-boundary in the served copy"
    served.write_text("".join(kept), encoding="utf-8", newline="\n")
    assert missing_collection_boundary_links(tmp_path) == ["docs/.well-known/llms.txt"]
    from scripts import sync_lesson_count as slc  # noqa: PLC0415
    problems = slc.llms_copy_problems(tmp_path)
    assert problems and "docs/.well-known/llms.txt" in problems[0]


def test_the_page_is_in_the_mkdocs_nav():
    assert "collection-boundary.md" in MKDOCS.read_text(encoding="utf-8"), \
        "mkdocs.yml nav does not include collection-boundary.md, so it would build without a URL"
