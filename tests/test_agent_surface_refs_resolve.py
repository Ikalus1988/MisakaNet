#!/usr/bin/env python3
"""Every file an agent-facing doc names must resolve — and no doc may deny a live policy (#6266).

Why this file exists
--------------------
The agent-facing surface is the one part of this repository that is *read as an instruction*.
When it names a path that has moved, the failure is silent in a specific way: the agent does not
error, it does the wrong thing confidently. A reader was told `python3 scripts/queue_lesson.py`
was how you contribute; the script existed, but nothing checked that the sentence around it was
still true, and nothing checked that the *other* surfaces agreed.

So this file checks the two properties that are decidable, and nothing else:

1. **A named path resolves.** Every `scripts/x.py`, `workers/x.js`, `.github/workflows/x.yml`,
   `docs/….md` and relative markdown link in the always-injected and skill surfaces must exist
   (or be a documented escape: a path that is generated at runtime and gitignored, or a path
   under a directory the doc deliberately describes rather than cites).
2. **A policy claim is not contradicted by the policy.** The read-quota story is the one that
   drifted: `AGENTS.md` §3.3 says reads are anonymous and unlimited (2026-09-18 policy), while
   `.cursor/rules/misakanet-failure-memory.mdc` still sold `≤5 free/day remote`. A user reading
   the Cursor rule would ration their own debugging. Both are prose; only a gate can hold them
   equal.

What this file deliberately does NOT do: check that a *sentence* is wise, current in tone, or
worth its bytes. That is what `docs/maintainer/agent-text-ablation-2026-12-06.md` measures, and
it is not a thing a test can assert.

The escape hatches are stated rather than discovered, because both have bitten this repo before:
a generated-then-gitignored path (`misakanet/profile.json`) legitimately does not exist on disk,
and a directory citation (`workers/email-register/`) is not a file. Claiming coverage this
scanner does not have is worse than the gap.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

#: The surfaces an agent loads or is handed. Always-injected first: a stale path there costs every
#: session, while the same staleness in a handoff costs one reader once.
ALWAYS_INJECTED = ("AGENTS.md", "CLAUDE.md")
SKILL_SURFACES = (
    "SKILL.md",
    "skills/misakanet/SKILL.md",
    ".cursor/rules/misakanet-failure-memory.mdc",
)
ALL_SURFACES = ALWAYS_INJECTED + SKILL_SURFACES

#: `scripts/x.py`, `workers/x.js`, `.github/workflows/x.yml`, `docs/**/*.md`, `tests/x.py` …
#: The leading `(?:\./)?` accepts the `./scripts/x.py` form and normalises it away.
PATH_RE = re.compile(
    r"(?<![\w/.-])"
    r"((?:\./)?(?:scripts|workers|tests|packages|integrations|schemas|bench|misakanet|lessons|data"
    r"|docs|\.github/workflows)/[A-Za-z0-9_./-]+\.[A-Za-z0-9]+)"
)
#: Relative markdown links `[text](path/to/file.md)`; absolute URLs and anchors are excluded.
LINK_RE = re.compile(r"\[[^\]]*\]\((?!https?:|#|mailto:)([^)\s#]+)")

#: Paths named in prose that are generated at runtime and gitignored, so they are *supposed* to be
#: absent. Each needs a reason; an unexplained entry is how this escape turns into a blind spot.
GENERATED = {
    "misakanet/profile.json": "written at runtime by the CLI; .gitignore owns its existence",
    "data/counter.json": "deleted 2026-09-28; it is named as history, not as a path to open",
    "docs/.generated-pages.json": "written by the page generator at build time",
}

#: Literal example paths a doc uses to teach a *shape* (`pass the path search gave you`). These are
#: not citations of a real file, and each is listed so the escape is visible rather than inferred.
#: A new entry here is a promise that the sentence is exemplary, not referential.
SHAPE_EXAMPLES = {
    "lessons/core/some-lesson.md":
        "the skill's `misakanet_get_lesson(path=…)` example: `some-lesson` is a placeholder, not a file",
}

#: A citation that is a *shape* rather than a path — the doc is teaching the naming convention.
SHAPE_NOT_PATH = re.compile(r"\*|\.\.\.|<|>$")


def _surface_text(relpath: str) -> str:
    return (REPO / relpath).read_text(encoding="utf-8")


def _named_paths(text: str) -> set[str]:
    found = set(m.group(1) for m in PATH_RE.finditer(text))
    for m in LINK_RE.finditer(text):
        target = m.group(1)
        if not SHAPE_NOT_PATH.search(target):
            found.add(target)
    return found


def _resolves(relpath: str) -> bool:
    """A citation resolves if it is a real file/dir, or one of the two stated escapes.

    `git check-ignore` is deliberately **not** an escape here. It matches by *pattern*, not by
    existence: `.gitignore` carries `scripts/_*.py`, so `git check-ignore scripts/_deleted.py`
    exits 0 for a file that was never written. Used as an escape, it would let any deleted name
    shaped like a private helper pass this gate — the first draft of this file did exactly that,
    and its own non-vacuity test caught it.
    """
    if relpath in GENERATED or relpath in SHAPE_EXAMPLES:
        return True
    if SHAPE_NOT_PATH.search(relpath):
        return True
    return (REPO / relpath).exists()


# ── 1. named paths resolve ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("surface", ALL_SURFACES)
def test_every_named_path_resolves(surface: str):
    """A path an agent is told to run must be a path that exists."""
    text = _surface_text(surface)
    broken = sorted(p for p in _named_paths(text) if not _resolves(p))
    assert not broken, (
        f"{surface} names {len(broken)} path(s) that do not resolve:\n"
        + "\n".join(f"  - {p}" for p in broken)
        + "\n\nEither the file moved (fix the sentence) or the sentence is describing a shape "
          "(then it does not belong in a backtick path). Generated-and-gitignored paths belong "
          "in GENERATED above, with a reason."
    )


def test_the_reader_is_not_vacuous():
    """A regex that matches nothing would pass every surface and gate nothing.

    This is the mutation check for the reader itself: the same extractor over a synthetic text
    must find the path, and `_resolves` must reject a plausible-looking one.
    """
    found = _named_paths("run `scripts/lesson_gate.py` and read docs/agents/repo-operations.md")
    assert "scripts/lesson_gate.py" in found
    assert "docs/agents/repo-operations.md" in found
    assert not _resolves("scripts/_definitely_deleted.py")


# ── 2. the read-quota policy is stated once ──────────────────────────────────────────────────────

#: The policy sentence lives in `AGENTS.md`; these are the shapes that *deny* it elsewhere. Each
#: pattern is a quota claim (`N free/day`, `N per day`) rather than the word "limit", because the
#: live policy does have a burst rate limit and saying so is correct.
#: The `≤N` form must be followed by `free` — `AGENTS.md` also says `单次 ≤5000 字符` about lesson
#: body size, which is a different number entirely and must not trip this rule.
QUOTA_DENIAL = re.compile(
    r"≤\s*\d+\s*free|\d+\s*free\s*/\s*day|\d+\s+free (?:reads|searches|queries|calls)?\s*per\s+(?:day|clone)|"
    r"\d+\s*次\s*/\s*(?:天|日)",
    re.IGNORECASE)

#: Public/release surfaces that repeat the read policy to a user; none may deny the unlimited-read
#: policy. (The release footer is deliberately included: release-please appends it to every release.
#: The historical ROADMAP and field reports quote the old policy as history and are not included.)
PUBLIC_READ_SURFACES = (
    ".github/release-notes-footer.md",
    "docs/agent-benchmark.md",
    "README.md",
    "README.zh-CN.md",
    "README.ja.md",
    "README.es.md",
    "SKILL.md",
    "docs/auth.md",
    "docs/agents/retrieval-and-contribution.md",
    "docs/llms.txt",
    "docs/.well-known/llms.txt",
    "JOIN.md",
)


@pytest.mark.parametrize("surface", ALL_SURFACES)
def test_no_surface_denies_the_anonymous_read_policy(surface: str):
    """`AGENTS.md` §3.3: reads are anonymous and unlimited (2026-09-18).

    The Cursor rule carried `≤5 free/day remote` for two months after that changed, and a reader
    who believed it would ration their own debugging. A quota number in an agent-facing surface
    is therefore asserted absent rather than merely discouraged.
    """
    text = _surface_text(surface)
    denials = [m.group(0) for m in QUOTA_DENIAL.finditer(text)]
    assert not denials, (
        f"{surface} states a read quota ({', '.join(map(repr, denials))}). Reads have been "
        "anonymous and unlimited since 2026-09-18 — only a per-address burst window remains, "
        "which is a speed limit, not a quota. Remove the number."
    )


def test_the_quota_pattern_would_catch_the_defect_it_was_written_for():
    """Positive control: the exact texts that shipped, and the correct text that must not fire."""
    shipped = "| `misakanet_search` | ≤5 free/day remote | Search lessons |"
    assert QUOTA_DENIAL.search(shipped), "the pattern no longer catches the shipped defect"
    footer = "读不需要注册（匿名 5 次/天/IP）；安装器会顺手注册一个匿名节点"
    assert QUOTA_DENIAL.search(footer), "the pattern no longer catches the Chinese release-footer defect"
    old_doc = "Search quota: 5 free searches per clone. Contributing a lesson resets quota."
    assert QUOTA_DENIAL.search(old_doc), "the pattern no longer catches the per-clone quota defect"
    correct = ("| `misakanet_search` | open (anonymous, unlimited; per-address burst window) | Search |")
    assert not QUOTA_DENIAL.search(correct), "the pattern fires on the current, correct policy"


@pytest.mark.parametrize("surface", PUBLIC_READ_SURFACES)
def test_public_read_surfaces_do_not_deny_the_anonymous_read_policy(surface: str):
    """The release footer / READMEs / auth docs must repeat the current unlimited-read policy."""
    text = _surface_text(surface)
    denials = [m.group(0) for m in QUOTA_DENIAL.finditer(text)]
    assert not denials, (
        f"{surface} states a read quota ({', '.join(map(repr, denials))}). Reads have been "
        "anonymous and unlimited since 2026-09-18; update the surface rather than reintroducing the quota."
    )


#: Public surfaces that still describe the corpus source. Stage 5 made D1 the sole source; the
#: old Git-backed/Git-hosted and `lessons/` wording is a stale claim on every one of them.
#: `SKILL.md` / `skills/misakanet/SKILL.md` are intentionally not listed here: they are byte-identical
#: and the installed copy's sha256 is pinned by `install_misakanet_agent.py` to a setup release tag,
#: so editing its wording requires a coordinated installer release (follow-up, not this docs PR).
STAGE5_PUBLIC_SURFACES = (
    "README.md",
    "README.zh-CN.md",
    "README.ja.md",
    "README.es.md",
    "docs/trust-semantics.md",
    "docs/CONCEPTS.md",
    "docs/llms.txt",
    "docs/.well-known/llms.txt",
    "docs/index.html",
    "docs/.well-known/agent.json",
    "docs/.well-known/agent-card.json",
    "docs/integrations/directory-blurbs.md",
    "docs/robots.txt",
    "ARCHITECTURE.md",
    "docs/quickstart.md",
    "docs/skill.md",
)


@pytest.mark.parametrize("surface", STAGE5_PUBLIC_SURFACES)
def test_public_surfaces_use_the_stage5_d1_source_narrative(surface: str):
    text = _surface_text(surface)
    stale = re.findall(
        r"Git-backed failure[- ](?:memory|lesson)|Git-hosted failure memory|tree/main/lessons", text)
    assert not stale, f"{surface} still carries stale Stage-5 corpus-source wording: {sorted(set(stale))}"


@pytest.mark.parametrize("surface", STAGE5_PUBLIC_SURFACES)
def test_public_surfaces_do_not_call_the_count_verified_lessons(surface: str):
    """`docs/trust-semantics.md`: a scale claim is "indexed lessons", never "N verified lessons"."""
    text = _surface_text(surface)
    # `docs/trust-semantics.md` carries the forbidden wording as a negative example (`❌ ...`).
    checked = "\n".join(line for line in text.splitlines() if "❌" not in line)
    hits = re.findall(r"\b\d[\d,]*\+?\s+verified\s+(?:failure\s+)?lessons\b", checked)
    assert not hits, f"{surface} calls a scale claim {hits}; use 'indexed lessons' instead"


#: Surfaces that tell readers how to search or contribute. Stage 5 retired the Git lessons PR flow;
#: a bare `git clone` no longer carries a local corpus (stdio can read a D1 snapshot via
#: `MISAKANET_D1_CORPUS_DIR`; the CLI is remote-first).
POST_STAGE5_FLOW_SURFACES = (
    "README.md",
    "README.zh-CN.md",
    "README.ja.md",
    "README.es.md",
    "JOIN.md",
    "ARCHITECTURE.md",
    "docs/quickstart.md",
    "docs/skill.md",
    "docs/trust-semantics.md",
    "docs/CONCEPTS.md",
    "docs/index.html",
)


@pytest.mark.parametrize("surface", POST_STAGE5_FLOW_SURFACES)
def test_public_flow_surfaces_do_not_send_readers_to_the_retired_git_lesson_flow(surface: str):
    text = _surface_text(surface)
    stale = re.findall(
        r"queue_lesson\.py|git add lessons/contrib|create a Markdown file under `lessons/contrib/"
        r"|git push origin fix/|open PR on GitHub targeting[^\n]*main",
        text, re.IGNORECASE)
    assert not stale, f"{surface} still documents the retired Git lessons flow: {sorted(set(stale))}"


#: Surfaces that state the MCP auth policy. Only `misakanet_write_lesson` needs the node token;
#: `misakanet_preflight` is read-only and open, and registration must not be framed as unlocking it.
PREFLIGHT_AUTH_SURFACES = (
    "README.zh-CN.md",
    "docs/auth.md",
    "docs/quickstart.md",
    "docs/skill.md",
    "docs/register/index.html",
    "docs/integrations/mcp-remote.md",
    "docs/integrations/claude-code.md",
    "docs/integration/deepseek-harness.md",
    "docs/locales/en.json",
    "docs/locales/zh.json",
)

PREFLIGHT_TOKEN_CLAIM = re.compile(
    r"\|\s*`?misakanet_preflight`?\s*\|\s*Required\b"
    r"|misakanet_preflight[^\n]{0,80}(?:needs? a token|requires? a token|需要\s*token)"
    r"|写入类工具[^\n]{0,30}风险检查")


@pytest.mark.parametrize("surface", PREFLIGHT_AUTH_SURFACES)
def test_preflight_is_not_framed_as_a_token_gated_write_tool(surface: str):
    hits = [m.group(0) for m in PREFLIGHT_TOKEN_CLAIM.finditer(_surface_text(surface))]
    assert not hits, (
        f"{surface} frames preflight as token-gated: {hits}. `misakanet_preflight` is read-only "
        "and anonymous; only `misakanet_write_lesson` needs a token.")


def test_retired_flow_and_preflight_guards_catch_the_shipped_defects():
    assert PREFLIGHT_TOKEN_CLAIM.search("| `misakanet_preflight` | Required | Check risk |")
    assert PREFLIGHT_TOKEN_CLAIM.search("| `mcp__misakanet__misakanet_preflight` | risk check (needs a token) |")
    assert PREFLIGHT_TOKEN_CLAIM.search("解锁写入类工具（提交课程 / 风险检查）")
    assert not PREFLIGHT_TOKEN_CLAIM.search(
        "| `misakanet_preflight` | Not required | Read-only risk check |")
    assert re.search(r"queue_lesson\.py", "python3 scripts/queue_lesson.py ...")
    assert not re.search(r"queue_lesson\.py", "提交走 `misakanet_submit_intake` 或 `misakanet_write_lesson`")


# ── 3. the tool tables name tools the code actually registers ────────────────────────────────────

def _registered_tool_names() -> set[str]:
    """The hosted worker's registered tool names — the measurement, from the file that serves it."""
    text = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    return set(re.findall(r'name:\s*"(misakanet_[a-z_]+)"', text))


#: Agent-facing surfaces that legitimately name no tool, and why. Empty today: every surface in
#: `ALL_SURFACES` names at least one. The escape exists so adding, say, a data-model page to the
#: list does not fail CI for the crime of not mentioning a tool — with an escape hatch, "names no
#: tool" stays a decision instead of a reason to put a tool name in prose to satisfy a test.
TOOL_FREE: dict[str, str] = {}

#: A tool name as an agent-facing surface writes it. The lookbehind and lookahead keep
#: `scripts/misakanet_cli.py` out: that is a script whose *name* starts with `misakanet_`, not a
#: tool, and a reader cannot call it over MCP.
TOOL_MENTION = re.compile(r"(?<![\w/.-])(misakanet_[a-z_]+)(?![\w.-])")


@pytest.mark.parametrize("surface", ALL_SURFACES)
def test_every_tool_a_surface_names_is_registered(surface: str):
    """A doc naming a tool the endpoint does not serve sends a reader to a dead end.

    The Cursor rule listed `misakanet_submit_usage` in its "MCP Tools Available" table; that tool
    exists only on the local stdio server, so on the hosted endpoint the table promised a call that
    cannot be made.

    This reads **every mention**, not only table rows. The first version scanned rows and `skip`ped
    a surface with no table — which meant a surface that *deleted* its table went green, and the two
    `SKILL.md` copies (which list tools in call syntax rather than a table) were never checked at
    all. Naming a tool is the claim; the table was only ever one way of making it.
    """
    text = _surface_text(surface)
    named = {match.group(1) for match in TOOL_MENTION.finditer(text)}
    if not named:
        if surface in TOOL_FREE:
            pytest.skip(TOOL_FREE[surface])
        raise AssertionError(
            f"{surface} names no `misakanet_*` tool at all. A surface that legitimately does not "
            "belongs in TOOL_FREE with the reason; otherwise this is either a deleted tool list or "
            "a regex that stopped matching, and both are worth failing on.")
    local = (REPO / "misakanet" / "server" / "tools.py").read_text(encoding="utf-8")
    local_names = set(re.findall(r'"name":\s*"(misakanet_[a-z_]+)"', local))
    unknown = sorted(named - _registered_tool_names() - local_names)
    assert not unknown, (
        f"{surface} names tool(s) that neither the hosted worker nor the local stdio server "
        f"registers: {', '.join(unknown)}"
    )


def test_the_tool_name_reader_is_not_vacuous():
    """It must see a real mention, and it must not see a script that merely shares the prefix."""
    found = {m.group(1) for m in TOOL_MENTION.finditer(
        "call `misakanet_search`, then `misakanet_get_lesson`; see scripts/misakanet_cli.py")}
    assert found == {"misakanet_search", "misakanet_get_lesson"}, found
