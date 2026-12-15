#!/usr/bin/env python3
"""Current copy must not glue punctuation onto the MCP endpoint URL.

Measured from the AI-crawler "demand signals": three of the top five failed requests were
`/mcp` with a Chinese close-parenthesis, full stop or comma appended, because the endpoint was
printed as `https://misakanet.org/mcp）` in prose the crawler read. Markdown links, code spans
and angle brackets delimit the URL; raw prose punctuation does not.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# ASCII sentence punctuation and full-width CJK punctuation that an LLM/crawler copies with the URL.
GLUED = re.compile(r"https?://misakanet\.org/mcp(?P<after>[,.;:!?，。、；：！？）】》」』])")

SURFACES = (
    "README.md",
    "README.zh-CN.md",
    "README.ja.md",
    "README.es.md",
    "JOIN.md",
    "SKILL.md",
    "skills/misakanet/SKILL.md",
    "docs/index.html",
    "docs/llms.txt",
    "docs/llms-full.txt",
    ".cindy-plugin/ghost.json",
    ".cindy-plugin/main.js",
    ".cindy-plugin-community/ghost.json",
    ".cindy-plugin-community/main.js",
)
LOCALES = (
    sorted((REPO / ".cindy-plugin" / "locales").glob("*.json"))
    + sorted((REPO / ".cindy-plugin-community" / "locales").glob("*.json"))
    + sorted((REPO / "docs" / "locales").glob("*.json"))
)


def glued_urls(text: str) -> list[str]:
    return [match.group(0) for match in GLUED.finditer(text)]


def test_no_current_copy_glues_punctuation_to_the_mcp_url():
    problems: list[str] = []
    paths = [REPO / rel for rel in SURFACES if (REPO / rel).is_file()] + LOCALES
    for path in paths:
        text = path.read_text(encoding="utf-8")
        found = glued_urls(text)
        if found:
            problems.append(f"{path.relative_to(REPO)}: {sorted(set(found))}")
    assert not problems, "punctuation is glued to the MCP URL in current copy:\n  " + "\n  ".join(problems)


def test_the_rule_allows_markdown_delimiters_and_catches_prose_punctuation():
    assert glued_urls("see [MCP](https://misakanet.org/mcp), then `https://misakanet.org/mcp`.") == []
    assert glued_urls("see <https://misakanet.org/mcp> and https://misakanet.org/mcp.") == [
        "https://misakanet.org/mcp."]
    assert glued_urls("端点（https://misakanet.org/mcp）。") == ["https://misakanet.org/mcp）"]
