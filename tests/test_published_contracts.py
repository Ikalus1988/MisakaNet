#!/usr/bin/env python3
"""The published contracts an agent reads first: tool arguments, open tools, and what may be crawled.

Three errors found by a live architecture review (2026-09-29), each verified against the running service
before it was fixed:

* `API.md` documented `misakanet_get_lesson`'s argument as `path_or_id`. The tool's schema has `id` and
  `path`; calling it the documented way returns `invalid_lesson_path` on the first call an agent makes.
* `docs/.well-known/agent.json` listed four `publicTools`, while `misakanet_search`,
  `misakanet_get_lesson` and `misakanet_me_events` all answer anonymously (the repository's own AGENTS.md
  §3.3 says so). A machine-readable card that understates the open surface makes a client ask permission
  it does not need.
* `docs/robots.txt` disallowed `/api/` for `User-agent: *` and then allowed it back for ten named AI
  crawlers, which is how robots.txt groups work: the most specific group wins, so the named ones could
  fetch `/api/analytics` — the endpoint that serves search text and per-client counts.

Each rule here can fail, and each has a fixture-driven guard where the repository itself is the input.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts.sync_lesson_count import (  # noqa: E402
    documented_hosted_tools,
    registered_hosted_tools,
)

ROBOTS = REPO / "docs" / "robots.txt"
CARD = REPO / "docs" / ".well-known" / "agent.json"
AGENT_CARD = REPO / "docs" / ".well-known" / "agent-card.json"
WORKER = REPO / "workers" / "register-proxy-sw.js"
API_MD = REPO / "API.md"


def worker_open_tools() -> set[str]:
    """The hosted tools the worker lets through without a Bearer token."""
    source = WORKER.read_text(encoding="utf-8")
    match = re.search(r"const openTools = \[(.*?)\];", source, re.S)
    assert match, "workers/register-proxy-sw.js no longer declares openTools — update this gate"
    names = set(re.findall(r'"(misakanet_[a-z_]+)"', match.group(1)))
    assert names, "workers/register-proxy-sw.js openTools parsed to an empty list"
    return names


def robots_groups(text: str) -> list[tuple[str, list[str]]]:
    """`(user-agent, directives)` for every group in a robots.txt body."""
    groups: list[tuple[str, list[str]]] = []
    agent, directives = None, []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if agent is not None:
                groups.append((agent, directives))
            agent, directives = value, []
        elif agent is not None:
            directives.append(f"{key}: {value}".lower())
    if agent is not None:
        groups.append((agent, directives))
    return groups


def api_paths_that_named_groups_reopen(text: str) -> list[str]:
    """Named agents whose group allows `/` without re-disallowing `/api/`."""
    offenders = []
    for agent, directives in robots_groups(text):
        if agent == "*":
            continue
        if "allow: /" in directives and "disallow: /api/" not in directives:
            offenders.append(agent)
    return offenders


def test_no_named_crawler_group_reopens_the_api_paths():
    offenders = api_paths_that_named_groups_reopen(ROBOTS.read_text(encoding="utf-8"))
    assert not offenders, (
        "these robots.txt groups allow `/` for a named crawler without the `Disallow: /api/` the `*` "
        f"group applies, so the more specific group wins and they may crawl the API: {offenders}")


def test_the_robots_rule_notices_a_reopened_group():
    """Guard: the rule reads the real file, so its failure mode needs a fixture."""
    reopened = "User-agent: *\nAllow: /\nDisallow: /api/\n\nUser-agent: GPTBot\nAllow: /\n"
    assert api_paths_that_named_groups_reopen(reopened) == ["GPTBot"], api_paths_that_named_groups_reopen(reopened)
    closed = "User-agent: *\nDisallow: /api/\n\nUser-agent: GPTBot\nAllow: /\nDisallow: /api/\n"
    assert api_paths_that_named_groups_reopen(closed) == [], "a group that re-disallows is fine"
    assert api_paths_that_named_groups_reopen("User-agent: *\nDisallow: /api/\n") == [], (
        "the `*` group is not this rule's business — it is where the rule comes from")


def ai_groups_missing_static_disallow(text: str) -> list[str]:
    """Named crawler groups that allow `/` but may still pull `/js/` static assets."""
    offenders = []
    for agent, directives in robots_groups(text):
        if agent == "*":
            continue
        if "allow: /" in directives and "disallow: /js/" not in directives:
            offenders.append(agent)
    return offenders


def test_named_ai_crawler_groups_disallow_static_js():
    offenders = ai_groups_missing_static_disallow(ROBOTS.read_text(encoding="utf-8"))
    assert not offenders, (
        "these robots.txt groups allow `/` for a named AI crawler without Disallow: /js/; "
        "/js/site.js is static UI code with no answer content and was the most-fetched asset: "
        f"{offenders}")


def test_the_static_js_rule_notices_a_group_without_the_disallow():
    broken = "User-agent: *\nAllow: /\nDisallow: /api/\n\nUser-agent: Applebot\nAllow: /\nDisallow: /api/\n"
    assert ai_groups_missing_static_disallow(broken) == ["Applebot"]
    fixed = "User-agent: Applebot\nAllow: /\nDisallow: /api/\nDisallow: /js/\n"
    assert ai_groups_missing_static_disallow(fixed) == []


def test_the_agent_card_lists_every_anonymously_readable_tool():
    """The card is what a client reads to decide whether it needs a token.

    `publicTools` is the set of hosted *tools* the worker's `openTools` gate admits without a
    Bearer token. Protocol methods (`initialize`, `tools/list`) are not tools and must not be
    listed here; `misakanet_preflight` is read-only and open (docs/mcp.md, worker openTools), and
    `misakanet_me_inbox` is an anonymous read path just like `misakanet_me_events`.
    """
    card = json.loads(CARD.read_text(encoding="utf-8"))
    public = set(card.get("authentication", {}).get("publicTools") or [])
    open_tools = worker_open_tools()
    hosted = set(registered_hosted_tools())
    assert open_tools <= hosted, (
        f"worker openTools names tools that are not in the hosted MCP registry: "
        f"{sorted(open_tools - hosted)}"
    )
    assert public == open_tools, {
        "missing_from_agent_json": sorted(open_tools - public),
        "extra_in_agent_json": sorted(public - open_tools),
    }
    # Protocol methods are not tools; listing them makes a reader think it can call them as tools.
    for method in ("initialize", "tools/list"):
        assert method not in public, f"{method} is an MCP method, not a tool: {sorted(public)}"
    # …and the card must not promise a write tool for free: it still needs a Bearer token.
    assert "misakanet_write_lesson" not in public, (
        "misakanet_write_lesson needs a token and must not be advertised as public"
    )
    for name in ("misakanet_me_events", "misakanet_me_inbox", "misakanet_preflight"):
        assert name in public, f"{name} answers anonymously but the agent card omits it: {sorted(public)}"


def test_the_agent_card_skills_match_the_hosted_mcp_registry():
    """The machine-readable card must advertise every hosted tool under its real name.

    The hosted registry is `workers/register-proxy-sw.js`'s `MCP_TOOLS` (measured), and its
    documented expectation is `docs/mcp.md`'s hosted derivation. Both must agree with the card's
    `skills` list: a card missing `misakanet_me_events` / `misakanet_me_inbox` hides two real
    tools, and a card advertising a removed/renamed tool teaches a call that cannot route.
    """
    card = json.loads(AGENT_CARD.read_text(encoding="utf-8"))
    skills = card.get("skills") or []
    names = [entry.get("name") for entry in skills]
    assert all(isinstance(name, str) and name for name in names), card
    assert len(names) == len(set(names)), f"duplicate skill names in agent-card.json: {names}"
    assert all(str(entry.get("description", "")).strip() for entry in skills), (
        f"every skill needs a description: {skills}"
    )
    documented = set(documented_hosted_tools())
    registered = set(registered_hosted_tools())
    assert set(names) == registered, {
        "missing_from_agent_card": sorted(registered - set(names)),
        "not_hosted": sorted(set(names) - registered),
    }
    assert set(names) == documented, {
        "missing_from_agent_card": sorted(documented - set(names)),
        "not_in_docs_mcp": sorted(set(names) - documented),
    }
    for method in ("initialize", "tools/list"):
        assert method not in names, f"{method} is an MCP method, not a hosted tool"


def test_api_md_names_the_arguments_the_tool_actually_has():
    """`API.md` is the reference an agent follows; a wrong argument name is an error on the first call."""
    text = API_MD.read_text(encoding="utf-8")
    row = next((line for line in text.splitlines() if "misakanet_get_lesson`" in line and "|" in line), None)
    assert row, "API.md no longer tabulates misakanet_get_lesson — this rule must move with it"
    assert "path_or_id" not in row, (
        "`path_or_id` is not an argument: the tool takes `id` or `path`, and the documented call fails")
    assert re.search(r"\bid\b", row) and re.search(r"\bpath\b", row), row
