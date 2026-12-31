#!/usr/bin/env python3
"""The hosted MCP tool count must be measured against something other than itself (#1822).

`update-badges.yml` computed the "MCP tools" badge with
``grep -cE 'name: "misakanet_' workers/register-proxy-sw.js``. The expected value and the measured
value read the same file, so the number could not be wrong — it could only prove the file had not been
deleted. Two other counts in that same job had already been routed through
``scripts/sync_lesson_count``'s ``canonical_*`` readers for exactly this reason (domains in #1687,
nodes in #1683); the tool count was the one left counting itself.

There are two copies of this list: `docs/mcp.md`'s hosted row (the set described by derivation from
the stdio list) and the worker (what answers `tools/list`). Nothing compared them. The old hand-kept
`AGENTS.md` §3.2 table was removed; `canonical_mcp_tools()` now takes its expectation from
`docs/mcp.md`'s derivation and its measurement from the worker, and **raises** on disagreement;
these tests pin both legs.

Those two legs were still not the whole surface. A fourth kind of copy **retypes** the number in
prose instead of deriving it: `README.md`'s interface line, its `ja` / `zh-CN` / `es` translations, the
"which surface" note in the two `SKILL.md` copies, `docs/quickstart.md`'s install check, and the
`B` criterion in `docs/agents/mcp-only-client-verification.md`. None of them was read by any gate,
so while the endpoint served 8 they sat at 7 — and the skill's second claim ("those same 7 plus
three") with them. Unpinned prose rots, which is the point of this file, so those surfaces are read
here too: the extraction fails loudly when its phrase disappears, and a surface that asserts two
different numbers fails with both numbers and their lines named.

What is deliberately *not* read: occurrences that record a measurement rather than make a claim —
`CHANGELOG.md`, the dated handoffs under `docs/maintainer/`, the Claude Code / Hermes rows of
`docs/integrations/status.md` (what *those clients* reported at the time), the Glama status line in
`docs/mcp-quickstart.md` (a third party's surface, which `scripts/ci/verify-glama-listing.py` owns),
and RFCs marked 历史文档. Rewriting those would not be a fix, it would be a fake measurement.

The `docs/mcp.md` row reader now refuses a *duplicated* surface label for the same reason. The table
really did carry two `| **local stdio** |` rows — the first with 11 tools, a stale second with 10 and
no `misakanet_me_events` — and because the reader returned the first match, every assertion here could
pass while a reader scrolling the table saw a contradiction.
"""
from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts.sync_lesson_count import (  # noqa: E402
    canonical_mcp_tools,
    documented_hosted_tools,
    registered_hosted_tools,
)

NAME_RE = re.compile(r"misakanet_[a-z_]+")
WORKFLOW = REPO / ".github" / "workflows" / "update-badges.yml"

# Surfaces whose prose *retypes* the hosted count instead of deriving it. Each entry is
# (path, pattern, where); the pattern must find at least one number (otherwise the gate is reading
# nothing) and every number it finds on that surface must be the same one. A surface can legitimately
# state the count twice (the skill says "8 tools" and then "those same 8"), so the rule is
# "one distinct number", not "one match".
# Digits or a spelled-out small number: the Claude Code guide sat at "seven" and a gate that only
# matches digits would report it as a missing phrase instead of a stale count (both fail, but the
# count error names 7 vs 8 for the reader).
_WORD_COUNT = r"\d+|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"
_WORD_COUNTS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}
HOSTED_COUNT_CLAIM = re.compile(r"(?:\*\*hosted\*\*\s+exposes|those same)\s+(\d+)\b")
HOSTED_COUNT_SURFACES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("README.md", re.compile(r"\[MCP server\]\(https://misakanet\.org/mcp\)\s*\((\d+)\s+tools?\)"),
     "the interface line in the lead block"),
    ("README.ja.md", re.compile(r"\[MCP サーバー\]\(https://misakanet\.org/mcp\)（(\d+)\s*ツール）"),
     "the interface line in the lead block"),
    # Added 2026-10-17 with the README rework: the zh-CN lead block now mirrors the English one, so the
    # count it retypes is pinned here rather than sitting in prose the gate cannot see.
    ("README.zh-CN.md", re.compile(r"\[MCP 服务器\]\(https://misakanet\.org/mcp\)（(\d+)\s*个工具）"),
     "the interface line in the lead block"),
    ("README.es.md", re.compile(r"endpoint MCP alojado ofrece\s+\*\*(\d+)\s+herramientas\*\*"),
     "the interface line in the lead block"),
    ("README.zh-CN.md", re.compile(r"Streamable HTTP，(\d+)\s*个工具"),
     "the service row of the three-layer table"),
    ("README.zh-CN.md", re.compile(r"\*\*(\d+)\s*个\s*`misakanet_\*`\s*工具"),
     "the self-check item 'you get N tools'"),
    ("README.zh-CN.md", re.compile(r"且\s*(\d+)\s*个工具"),
     "the evidence column of the self-check item"),
    ("SKILL.md", HOSTED_COUNT_CLAIM, "the surface note under Tools"),
    ("skills/misakanet/SKILL.md", HOSTED_COUNT_CLAIM, "the surface note under Tools"),
    ("docs/quickstart.md", re.compile(r"lists\s+`misakanet`\s+with\s+(\d+)\s+tools"),
     "the install check in Track A"),
    ("docs/agents/mcp-only-client-verification.md", re.compile(r"Does the client see\s+(\d+)\s+tools"),
     "the 'B' criterion row"),
    # Added 2026-10-23 (#3779): the same file retypes the count a second time, in the bullet that
    # tells a verifier what a good report looks like — and it said "Seven is the expected number"
    # next to a `tools/list` line that returned 8.
    ("docs/agents/mcp-only-client-verification.md", re.compile(r"(\d+)\s+is the expected number"),
     "the tools-visible bullet"),
    # Added 2026-10-23 (#3779): the integration page's tool table is what a user reads to learn the
    # tool names, and it said "seven" while listing seven rows — dropping `misakanet_me_inbox`.
    ("docs/integrations/README.md", re.compile(r"exposes\s+(\d+)\s*:"),
     "the remote tool table's lead sentence"),
    # Added 2026-12-27 (D3 scan): the Claude Code guide still said "the seven MCP tools" and
    # "the same seven tools" after the hosted endpoint served 8; the second sentence also
    # conflated hosted with the 11-tool local stdio server. Both the numeric and spelled-out
    # stale forms match so "seven" fails as a count mismatch (7 vs 8).
    ("docs/integrations/claude-code.md",
     re.compile(rf"\bthe\s+({_WORD_COUNT})\s+(?:hosted\s+)?MCP\s+tools\b"),
     "the mode B table row"),
)

# Surfaces that retype the **local stdio** count. A different number from the hosted one on
# purpose: the stdio server serves the hosted set plus three local-only tools (11 today). #3779
# found `API.md` saying 10 and the verification template saying 10, both after the server had 11.
STDIO_COUNT_SURFACES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("API.md", re.compile(r"Exposes\s+(\d+)\s+tools via MCP stdio"),
     "the stdio transport heading"),
    ("README.es.md", re.compile(r"servidor stdio local incluye\s+(\d+)"),
     "the interface line in the lead block"),
    ("docs/agents/mcp-only-client-verification.md",
     re.compile(r"Python stdio server exposes\s+\*\*(\d+)\*\*"),
     "the tools-visible bullet"),
    # Added 2026-12-27 (D3 scan): the offline alternative in the Claude Code guide called the
    # local stdio server "the same seven tools" as hosted; it is the 11-tool local surface.
    ("docs/integrations/claude-code.md",
     re.compile(rf"serves\s+the\s+({_WORD_COUNT})\s+local\s+stdio\s+tools\b"),
     "the offline stdio alternative paragraph"),
)


def _mcp_doc_rows(text: str, label: str) -> list[str]:
    """Every `docs/mcp.md` surface-table row that carries `label`."""
    return [line for line in text.splitlines() if line.startswith("|") and label in line]


def _mcp_doc_row(label: str, root: Path = REPO) -> str:
    """The one `docs/mcp.md` surface-table row for one surface.

    A duplicated label is an error, not a first match. The table carried two
    `| **local stdio** — what this page installs |` rows — the correct one with 11 tools, and a
    stale second with 10 that omitted `misakanet_me_events` — and returning the first made the
    contradiction invisible to every assertion in this file: whichever row was stale, the gate read
    the other one and passed. A label that names two rows is a label a reader cannot resolve either.
    """
    rows = _mcp_doc_rows((root / "docs" / "mcp.md").read_text(encoding="utf-8"), label)
    if not rows:
        raise AssertionError(f"docs/mcp.md has no surface row containing {label!r}")
    if len(rows) > 1:
        raise AssertionError(
            f"docs/mcp.md has {len(rows)} surface rows containing {label!r} — a duplicated surface "
            f"label makes the pinned row ambiguous (returning the first match is how a stale second "
            f"row contradicts the pinned one unnoticed). Keep one row per surface:\n"
            + "\n".join(rows)
        )
    return rows[0]


def _retyped_number(text: str, pattern: re.Pattern[str], surface: str, label: str) -> int:
    """The tool count a surface retypes in prose, or a failure that says why it cannot answer.

    Two rules, both learned from this defect:

    * the phrase has to be found — a pattern that stops matching would leave the surface unpinned
      again, and "a gate that quietly stops looking" is the failure class this file is about;
    * one surface may repeat the *same* number, but two *different* numbers mean a reader cannot
      tell which is the claim, so the gate names both numbers and their lines instead of picking one.
    """
    claims: dict[int, list[int]] = {}
    # The whole text, not one line at a time: these sentences wrap, and `exposes\n**11**` is the
    # same claim as `exposes **11**`. The line number is reported for the fix, not for the match.
    for match in pattern.finditer(text):
        lineno = text.count("\n", 0, match.start()) + 1
        raw = match.group(1)
        value = _WORD_COUNTS.get(raw.lower(), None)
        if value is None:
            value = int(raw)
        claims.setdefault(value, []).append(lineno)
    if not claims:
        raise ValueError(
            f"{surface} no longer contains the phrase this gate reads its {label} tool count from "
            f"({pattern.pattern!r}). Restore the count rather than dropping the gate: this surface "
            f"was unpinned once and then drifted."
        )
    if len(claims) > 1:
        raise ValueError(
            f"{surface} asserts {len(claims)} different {label} tool counts: "
            + "; ".join(
                f"{n} (line {', '.join(map(str, lines))})" for n, lines in sorted(claims.items())
            )
            + " — a reader cannot tell which one is the claim, so neither can this gate."
        )
    return next(iter(claims))


def _retyped_hosted_count(text: str, pattern: re.Pattern[str], surface: str) -> int:
    """The hosted count, with the message the older tests quote ("hosted tool counts")."""
    return _retyped_number(text, pattern, surface, "hosted")


def assert_hosted_count_surface(root: Path, relpath: str, pattern: re.Pattern[str], where: str) -> None:
    """A retyped hosted count must equal the set `docs/mcp.md`'s hosted row derives — the canonical one."""
    count = _retyped_hosted_count((root / relpath).read_text(encoding="utf-8"), pattern, relpath)
    canonical = len(documented_hosted_tools(root))
    if count != canonical:
        raise ValueError(
            f"{relpath} says the hosted MCP server has {count} tools ({where}) and the documented, "
            f"served set has {canonical}. This line retypes the count instead of deriving it, which "
            f"is why nothing noticed it sitting at 7 — update it, or stop quoting a second number."
        )


# A tool name at the start of a table row: the tables are the lists a reader copies names from.
TABLE_ROW = re.compile(r"^\|\s*`(?P<name>misakanet_[a-z_]+)`", re.M)


def _table_tools(path: Path) -> frozenset[str]:
    """The tool names a Markdown table lists, one per row — not names mentioned in its prose."""
    return frozenset(TABLE_ROW.findall(path.read_text(encoding="utf-8")))


def _stdio_tools() -> frozenset[str]:
    """The local stdio server's real tool set — the measurement leg for the 11-tool surfaces."""
    from misakanet.server import TOOLS  # noqa: PLC0415 — the repo package, imported for one check

    return frozenset(
        tool["name"] if isinstance(tool, dict) else str(tool) for tool in TOOLS
    )


def assert_stdio_count_surface(root: Path, relpath: str, pattern: re.Pattern[str], where: str) -> None:
    """A retyped stdio count must equal what `misakanet.server.TOOLS` actually registers.

    The hosted number is a different one on purpose (its set is a subset of this one), so a line
    that copies 8 into the stdio sentence is as wrong as the reverse — #3779 found both directions.
    """
    count = _retyped_number(
        (root / relpath).read_text(encoding="utf-8"), pattern, relpath, "stdio"
    )
    actual = len(_stdio_tools())
    if count != actual:
        raise ValueError(
            f"{relpath} says the local stdio server has {count} tools ({where}) and it registers "
            f"{actual}. The hosted endpoint's count is a different number on purpose; do not copy "
            f"one surface's number into the other."
        )


def assert_hosted_table_matches(root: Path = REPO) -> None:
    """The integration page's tool table must list exactly the hosted set, name for name.

    A count can be right while the table under it is short: `docs/integrations/README.md` said
    "seven" *and* listed seven rows, so nothing compared the rows a reader copies tool names from
    with the set the endpoint serves — `misakanet_me_inbox` was simply absent (#3779).
    """
    documented = _table_tools(root / "docs" / "integrations" / "README.md")
    canonical = documented_hosted_tools(root)
    missing = sorted(canonical - documented)
    extra = sorted(documented - canonical)
    if missing or extra:
        raise ValueError(
            "docs/integrations/README.md's tool table does not list the hosted set"
            + (f"; missing: {missing}" if missing else "")
            + (f"; not hosted: {extra}" if extra else "")
        )


def assert_stdio_table_matches(root: Path = REPO) -> None:
    """`API.md`'s stdio table must list exactly what the local server registers (#3779)."""
    documented = _table_tools(root / "API.md")
    actual = _stdio_tools()
    missing = sorted(actual - documented)
    extra = sorted(documented - actual)
    if missing or extra:
        raise ValueError(
            "API.md's stdio tool table does not list what the server registers"
            + (f"; missing: {missing}" if missing else "")
            + (f"; not registered: {extra}" if extra else "")
        )


# ── the three copies ────────────────────────────────────────────────────────────────
def test_the_documented_and_registered_sets_are_identical():
    documented, registered = documented_hosted_tools(), registered_hosted_tools()
    assert documented == registered, {
        "documented only": sorted(documented - registered),
        "registered only": sorted(registered - documented),
    }
    assert len(documented) == 8, sorted(documented)


def test_the_docs_page_states_the_hosted_count_its_row_derives():
    """`docs/mcp.md`'s hosted row prints a number (`8:`) a human retypes. The reader derives the set
    from the stdio row instead, and this makes the printed number answerable to that derivation."""
    row = _mcp_doc_row("**hosted**")
    stated = re.search(r"\|\s*(\d+)\s*:\s+the stdio set\b", row)
    assert stated, "the docs/mcp.md hosted row stopped naming its count (`N: the stdio set ...`)"
    assert int(stated.group(1)) == len(documented_hosted_tools()), (
        f"the row says {stated.group(1)} and the derivation lists {len(documented_hosted_tools())}"
    )


def test_the_docs_page_derives_the_same_set_from_the_stdio_list():
    """`docs/mcp.md` never lists the hosted names: it describes them as "the stdio set minus …".

    Since 2026-09-30 (D4=A, #2000) the hosted set *is* the stdio set minus the three local-only
    tools, so the row no longer needs a `**plus**` leg — the reader accepts either form, because the
    derivation it can express is exactly what the surfaces must agree on."""
    stdio = set(NAME_RE.findall(_mcp_doc_row("**local stdio**")))
    # 11: 10 on 2026-09-30 (`misakanet_me_events`, proxied so the skill's reuse-evidence step works
    # on either surface, D4=A / #2000), plus `misakanet_me_inbox` from #2494.
    assert len(stdio) == 11, sorted(stdio)

    hosted = _mcp_doc_row("**hosted**")
    derivation = hosted.split("**minus**")[1]
    derived = stdio - set(NAME_RE.findall(derivation.split("**plus**")[0]))
    if "**plus**" in derivation:
        derived |= set(NAME_RE.findall(derivation.split("**plus**")[1]))

    assert derived == documented_hosted_tools(), {
        "docs/mcp.md derivation only": sorted(derived - documented_hosted_tools()),
        "documented_hosted_tools only": sorted(documented_hosted_tools() - derived),
    }


def test_the_reader_returns_the_count_the_worker_serves():
    assert canonical_mcp_tools() == len(registered_hosted_tools())
    assert canonical_mcp_tools() == 8


# ── the surfaces that retype the count ──────────────────────────────────────────────
@pytest.mark.parametrize(
    "relpath,pattern,where", HOSTED_COUNT_SURFACES,
    ids=[f"{relpath}: {where}" for relpath, _pattern, where in HOSTED_COUNT_SURFACES],
)
def test_a_retyped_hosted_count_matches_the_canonical_one(relpath, pattern, where):
    """The sentences a reader meets *before* `docs/mcp.md`, pinned to the same number.

    `canonical_mcp_tools()` pins the count against the worker; nothing pinned the README or the
    skill, which is why both sat at 7 while the endpoint answered `tools/list` with 8.
    """
    assert_hosted_count_surface(REPO, relpath, pattern, where)


@pytest.mark.parametrize(
    "relpath,pattern,where", STDIO_COUNT_SURFACES,
    ids=[f"{relpath}: {where}" for relpath, _pattern, where in STDIO_COUNT_SURFACES],
)
def test_a_retyped_stdio_count_matches_the_server(relpath, pattern, where):
    """The 11-tool surface has its own number: copying the hosted 8 into it is the same defect."""
    assert_stdio_count_surface(REPO, relpath, pattern, where)


def test_the_integration_tool_table_lists_the_hosted_set():
    """A count can be right while the table under it is short — that is how `me_inbox` vanished."""
    assert_hosted_table_matches()


def test_the_api_stdio_table_lists_the_stdio_set():
    """`API.md` said 10 and listed 10 while the server registered 11 (#3779)."""
    assert_stdio_table_matches()


# ── the badge job must stop measuring itself ────────────────────────────────────────
def _run_commands(path: Path) -> list[str]:
    """Every `run:` block in a workflow, with shell comments stripped.

    Comments have to go: the step now *quotes* the old grep to explain why it was wrong, and the first
    version of this test matched that quotation and failed on its own explanation.
    """
    import yaml

    blocks = []
    for job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).values():
        for step in job.get("steps") or []:
            run = step.get("run")
            if not run:
                continue
            blocks.append("\n".join(
                line for line in run.splitlines() if not line.lstrip().startswith("#")
            ))
    return blocks


def test_the_badge_job_no_longer_greps_the_file_it_badges():
    commands = "\n".join(_run_commands(WORKFLOW))
    assert "canonical_mcp_tools" in commands, "the badge job is not using the cross-checking reader"
    assert not re.search(r"grep -cE? '[^']*name: \"misakanet_", commands), (
        "the self-referential grep is back: an expectation read from the file it measures cannot fail"
    )


def test_the_badge_step_can_go_red(monkeypatch, capsys):
    """The whole point: a documented tool that is not registered must fail the job, not print a
    number. Simulated through the reader rather than by editing the worker."""
    def fake_documented(root=REPO):
        return frozenset({"misakanet_search", "misakanet_imaginary"})

    def fake_registered(root=REPO):
        return frozenset({"misakanet_search"})

    monkeypatch.setattr("scripts.sync_lesson_count.documented_hosted_tools", fake_documented)
    monkeypatch.setattr("scripts.sync_lesson_count.registered_hosted_tools", fake_registered)
    with pytest.raises(ValueError) as excinfo:
        canonical_mcp_tools()
    message = str(excinfo.value)
    assert "misakanet_imaginary" in message and "#1822" in message, message


# ── the reader's own failure modes ─────────────────────────────────────────────────
@pytest.fixture()
def fake_root(tmp_path: Path) -> Path:
    """A repo-shaped root with real copies of the files the readers compare."""
    shutil.copytree(REPO / "workers", tmp_path / "workers",
                    ignore=shutil.ignore_patterns("node_modules", "*.test.mjs"))
    shutil.copy(REPO / "README.md", tmp_path / "README.md")
    shutil.copy(REPO / "README.es.md", tmp_path / "README.es.md")
    shutil.copy(REPO / "SKILL.md", tmp_path / "SKILL.md")
    shutil.copy(REPO / "API.md", tmp_path / "API.md")
    (tmp_path / "docs").mkdir()
    shutil.copy(REPO / "docs" / "mcp.md", tmp_path / "docs" / "mcp.md")
    (tmp_path / "docs" / "integrations").mkdir()
    shutil.copy(REPO / "docs" / "integrations" / "README.md",
                tmp_path / "docs" / "integrations" / "README.md")
    shutil.copy(REPO / "docs" / "integrations" / "claude-code.md",
                tmp_path / "docs" / "integrations" / "claude-code.md")
    (tmp_path / "skills" / "misakanet").mkdir(parents=True)
    shutil.copy(REPO / "skills" / "misakanet" / "SKILL.md",
                tmp_path / "skills" / "misakanet" / "SKILL.md")
    return tmp_path


def test_an_undocumented_registration_is_reported(fake_root):
    worker = fake_root / "workers" / "register-proxy-sw.js"
    worker.write_text(worker.read_text(encoding="utf-8").replace(
        'name: "misakanet_me_events"', 'name: "misakanet_secret_tool"', 1), encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        canonical_mcp_tools(fake_root)
    assert "misakanet_secret_tool" in str(excinfo.value)


def test_an_unregistered_documentation_row_is_reported(fake_root):
    doc = fake_root / "docs" / "mcp.md"
    text = doc.read_text(encoding="utf-8")
    row = _mcp_doc_row("**local stdio**", fake_root)
    mutated = row.replace("`misakanet_me_inbox`", "`misakanet_me_inbox`, `misakanet_promised_only`", 1)
    assert mutated != row, "the fixture no longer finds the tool name it extends"
    doc.write_text(text.replace(row, mutated, 1), encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        canonical_mcp_tools(fake_root)
    assert "misakanet_promised_only" in str(excinfo.value)


def test_the_reader_does_not_depend_on_agents_md(fake_root):
    """The old anchor was a hand-kept `AGENTS.md` table that has been deleted; docs/mcp.md is enough."""
    assert not (fake_root / "AGENTS.md").exists()
    assert len(documented_hosted_tools(fake_root)) == 8


def test_a_missing_table_is_an_error_not_an_empty_set(fake_root):
    """A reader that silently finds nothing is how a gate stops existing — the failure this whole
    issue is about. Both legs raise instead."""
    (fake_root / "docs" / "mcp.md").write_text("# no tool table here\n", encoding="utf-8")
    with pytest.raises(ValueError, match="docs/mcp.md"):
        documented_hosted_tools(fake_root)


def test_the_reader_is_not_fooled_by_a_tool_name_in_the_prose(fake_root):
    """A tool name outside the surface table's derivation cells must not enter the set."""
    doc = fake_root / "docs" / "mcp.md"
    text = doc.read_text(encoding="utf-8")
    mutated = text + "\n正文里提到的 `misakanet_prose_only` 不算表格行。\n"
    assert mutated != text
    doc.write_text(mutated, encoding="utf-8")
    assert "misakanet_prose_only" not in documented_hosted_tools(fake_root)


# ── the retyped surfaces can go red ─────────────────────────────────────────────────
def _retype_to_seven(path: Path, pattern: re.Pattern[str]) -> None:
    """Rewrite every claim `pattern` finds in `path` to the stale 7 this branch fixes."""
    text = path.read_text(encoding="utf-8")
    mutated = pattern.sub(lambda match: match.group(0).replace(match.group(1), "7"), text)
    assert mutated != text, f"{path.name} no longer carries the phrase this fixture mutates"
    path.write_text(mutated, encoding="utf-8")


def test_a_readme_left_at_seven_is_reported(fake_root):
    """Red fixture for the README rule — the README really did say 7 while the endpoint served 8."""
    _retype_to_seven(fake_root / "README.md", HOSTED_COUNT_SURFACES[0][1])
    with pytest.raises(ValueError) as excinfo:
        assert_hosted_count_surface(fake_root, *HOSTED_COUNT_SURFACES[0])
    message = str(excinfo.value)
    assert "README.md" in message and "7" in message and "8" in message, message


@pytest.mark.parametrize("relpath", ("SKILL.md", "skills/misakanet/SKILL.md"))
def test_a_skill_left_at_seven_is_reported(fake_root, relpath):
    """Both `SKILL.md` copies taught the stale number, so both are pinned and both can go red."""
    _retype_to_seven(fake_root / relpath, HOSTED_COUNT_CLAIM)
    with pytest.raises(ValueError) as excinfo:
        assert_hosted_count_surface(
            fake_root, relpath, HOSTED_COUNT_CLAIM, "the surface note under Tools")
    message = str(excinfo.value)
    assert relpath in message and "7" in message and "8" in message, message


def test_a_spanish_readme_left_at_seven_is_reported(fake_root):
    """README.es.md retypes the same hosted count in Spanish and is now pinned too."""
    surface = next(entry for entry in HOSTED_COUNT_SURFACES if entry[0] == "README.es.md")
    _retype_to_seven(fake_root / surface[0], surface[1])
    with pytest.raises(ValueError) as excinfo:
        assert_hosted_count_surface(fake_root, *surface)
    message = str(excinfo.value)
    assert "README.es.md" in message and "7" in message and "8" in message, message


def test_a_spanish_readme_stdio_left_at_ten_is_reported(fake_root):
    """README.es.md also retypes the local stdio count (11); it must fail on the stale 10."""
    surface = next(entry for entry in STDIO_COUNT_SURFACES if entry[0] == "README.es.md")
    path = fake_root / surface[0]
    text = path.read_text(encoding="utf-8")
    mutated = surface[1].sub(lambda match: match.group(0).replace(match.group(1), "10"), text)
    assert mutated != text, "README.es.md no longer carries the phrase this fixture mutates"
    path.write_text(mutated, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        assert_stdio_count_surface(fake_root, *surface)
    message = str(excinfo.value)
    assert "README.es.md" in message and "10" in message and "11" in message, message


def test_an_integration_count_left_at_seven_is_reported(fake_root):
    """Red fixture for the new surface: the page really did say "seven" while the endpoint served 8."""
    surface = next(entry for entry in HOSTED_COUNT_SURFACES
                   if entry[0] == "docs/integrations/README.md")
    _retype_to_seven(fake_root / surface[0], surface[1])
    with pytest.raises(ValueError) as excinfo:
        assert_hosted_count_surface(fake_root, *surface)
    message = str(excinfo.value)
    assert "docs/integrations/README.md" in message and "7" in message and "8" in message, message


@pytest.mark.parametrize("stale", ("7", "seven"))
def test_a_claude_code_integration_left_at_seven_is_reported(fake_root, stale):
    """Red fixture for D3: the Claude Code guide said 7 / seven while the hosted endpoint served 8."""
    surface = next(entry for entry in HOSTED_COUNT_SURFACES
                   if entry[0] == "docs/integrations/claude-code.md")
    page = fake_root / surface[0]
    text = page.read_text(encoding="utf-8")
    mutated = text.replace("the 8 hosted MCP tools", f"the {stale} hosted MCP tools", 1)
    assert mutated != text, "the fixture no longer finds the mode B count"
    page.write_text(mutated, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        assert_hosted_count_surface(fake_root, *surface)
    message = str(excinfo.value)
    assert ("docs/integrations/claude-code.md" in message
            and "7" in message and "8" in message), message


def test_the_old_claude_code_seven_sentence_is_caught_as_a_count_not_a_missing_phrase(fake_root):
    """The old wording "the seven MCP tools" must report 7 vs 8, not vanish past the regex."""
    surface = next(entry for entry in HOSTED_COUNT_SURFACES
                   if entry[0] == "docs/integrations/claude-code.md")
    page = fake_root / surface[0]
    text = page.read_text(encoding="utf-8")
    mutated = text.replace("the 8 hosted MCP tools", "the seven MCP tools", 1)
    assert mutated != text
    page.write_text(mutated, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        assert_hosted_count_surface(fake_root, *surface)
    message = str(excinfo.value)
    assert "7" in message and "8" in message, message


def test_a_claude_code_integration_stdio_count_left_at_ten_is_reported(fake_root):
    """The local stdio alternative serves 11; copying the hosted 8 or old 10 into it must fail."""
    surface = next(entry for entry in STDIO_COUNT_SURFACES
                   if entry[0] == "docs/integrations/claude-code.md")
    page = fake_root / surface[0]
    text = page.read_text(encoding="utf-8")
    mutated = text.replace("serves the 11 local stdio tools", "serves the 10 local stdio tools", 1)
    assert mutated != text
    page.write_text(mutated, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        assert_stdio_count_surface(fake_root, *surface)
    message = str(excinfo.value)
    assert ("docs/integrations/claude-code.md" in message
            and "10" in message and "11" in message), message


def test_an_integration_table_missing_a_tool_is_reported(fake_root):
    """The row-level gate, not the count: a stale table can keep "8" while dropping a row."""
    page = fake_root / "docs" / "integrations" / "README.md"
    text = page.read_text(encoding="utf-8")
    mutated = text.replace("| `misakanet_me_inbox` |", "| `misakanet_missing_inbox` |", 1)
    assert mutated != text, "the fixture no longer finds the row it removes"
    page.write_text(mutated, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        assert_hosted_table_matches(fake_root)
    message = str(excinfo.value)
    assert "misakanet_me_inbox" in message and "misakanet_missing_inbox" in message, message


def test_an_api_count_left_at_ten_is_reported(fake_root):
    """Red fixture for the stdio count: `API.md` said 10 after the server had 11 (#3779)."""
    api = fake_root / "API.md"
    text = api.read_text(encoding="utf-8")
    mutated = text.replace("Exposes 11 tools", "Exposes 10 tools", 1)
    assert mutated != text, "the fixture no longer finds the sentence it mutates"
    api.write_text(mutated, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        assert_stdio_count_surface(fake_root, *STDIO_COUNT_SURFACES[0])
    message = str(excinfo.value)
    assert "10" in message and "11" in message, message


def test_an_api_table_missing_a_tool_is_reported(fake_root):
    """The table is the list a reader copies names from; the count alone cannot catch a gap."""
    api = fake_root / "API.md"
    text = api.read_text(encoding="utf-8")
    mutated = text.replace("| `misakanet_me_inbox` |", "| `misakanet_missing_inbox` |", 1)
    assert mutated != text, "the fixture no longer finds the row it removes"
    api.write_text(mutated, encoding="utf-8")
    with pytest.raises(ValueError) as excinfo:
        assert_stdio_table_matches(fake_root)
    message = str(excinfo.value)
    assert "misakanet_me_inbox" in message and "misakanet_missing_inbox" in message, message


def test_a_surface_asserting_two_hosted_counts_is_rejected():
    """Two numbers, both named with their lines — the reader must not be left to pick one."""
    text = (
        "> * **hosted** exposes 8 tools, `misakanet_me_events` among them;\n"
        "> * a **local stdio** install exposes those same 7 **plus three**;\n"
    )
    with pytest.raises(ValueError) as excinfo:
        _retyped_hosted_count(text, HOSTED_COUNT_CLAIM, "SKILL.md")
    message = str(excinfo.value)
    assert "2 different hosted tool counts" in message, message
    assert "8 (line 1)" in message and "7 (line 2)" in message, message


def test_the_same_number_twice_is_one_claim_not_a_contradiction():
    """Positive control for the rule above: repetition is how the skill is actually written."""
    text = (
        "> * **hosted** exposes 8 tools, `misakanet_me_events` among them;\n"
        "> * a **local stdio** install exposes those same 8 **plus three**;\n"
    )
    assert _retyped_hosted_count(text, HOSTED_COUNT_CLAIM, "SKILL.md") == 8


def test_a_hosted_count_phrase_that_disappeared_is_an_error_not_a_skip():
    """A reworded surface fails loudly rather than leaving the gate asserting nothing."""
    with pytest.raises(ValueError) as excinfo:
        _retyped_hosted_count("Agent-native interfaces: the MCP server, WebMCP\n",
                              HOSTED_COUNT_SURFACES[0][1], "README.md")
    assert "README.md" in str(excinfo.value)


def test_a_duplicated_surface_row_is_rejected(fake_root):
    """Red fixture for the duplicate-label rule, on the row the table actually duplicated.

    `docs/mcp.md` carried `| **local stdio** |` twice: the correct 11-tool row, then a stale 10-tool
    row without `misakanet_me_events`. The old reader returned the first match, so the stale row
    could contradict the pinned one with every assertion in this file still green.
    """
    doc = fake_root / "docs" / "mcp.md"
    row = _mcp_doc_row("**local stdio**", fake_root)
    doc.write_text(doc.read_text(encoding="utf-8").replace(row, row + "\n" + row, 1),
                   encoding="utf-8")
    assert len(_mcp_doc_rows(doc.read_text(encoding="utf-8"), "**local stdio**")) == 2
    with pytest.raises(AssertionError, match="2 surface rows"):
        _mcp_doc_row("**local stdio**", fake_root)
    with pytest.raises(ValueError, match="2 surface rows"):
        documented_hosted_tools(fake_root)

