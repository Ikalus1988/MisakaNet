#!/usr/bin/env python3
"""The four READMEs must agree on the facts that make a newcomer act.

Why this exists (2026-12-02)
----------------------------
An external review compared `README.md` against `README.zh-CN.md` / `.ja.md` / `.es.md` and found
the gap was not wording — it was **entry points**. Measured that day:

* the pinned trial issue (#6077) was linked from `README.md`, `CONTRIBUTING.md` and `JOIN.md`, and
  from **none** of the three translations. The audience it was written for (a visitor who just ran
  one entry point) is exactly the audience a translation serves;
* all four carried a "translate this page" item that said the README ships in **three** languages
  and a fourth is one PR away — stale since `README.es.md` landed on 2026-11-14;
* `README.zh-CN.md` and `README.ja.md` put the installer command in a table row, `README.md` and
  `README.es.md` left it in a paragraph underneath, and the Chinese/Japanese versions omitted the
  DeepSeek Harness caveat entirely (that the installer writes the **rules half only**, and its
  tools come from the plugin row above).

Prose can be reworded in translation — it should be. So this gate pins only the four things that
have exactly one correct answer per language, and reads the truth from the repository rather than
hardcoding it:

1. **The translation list is the file list.** Every README links every README. Adding a fifth
   translation without touching the other four turns this red, which is the reminder the review
   asked for.
2. **The claimed language count matches the actual count.** The sentence is allowed to be phrased
   any way; what must match is the number in it. Failing this is how "three languages; a fourth is
   one PR away" survived fourteen days after the fourth shipped.
3. **The pinned trial issue is linked from every README.** That is the participation entry point,
   and a call for testing that three quarters of the audience cannot find collects nothing.
4. **The installer command appears in every README, next to the host list**, as a line before the
   install table — so a reader who scans the table and stops does not have to find it in prose
   underneath. The English `| Installer-managed |` row itself stays pinned by
   `tests/test_integration_docs_truth.py`; this gate refuses to weaken that one.

What is deliberately *not* asserted: headings, ordering, and the surrounding sentences. The four
have drifted structurally (the install section sits second in `zh-CN`/`ja` and fourth in `en`/`es`),
and a gate that forced structural identity would be a translation rewrite tool, not a truth check.

Usage:
    python3 tests/test_readme_entry_points_agree.py
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = re.compile(r"^README[A-Za-z.\-]*\.md$")

#: Every README in the repository, canonical first. Read from disk so a new translation is covered
#: by the gate the moment it is committed, instead of the day someone remembers to register it.
READMES = sorted(
    (p.name for p in REPO.iterdir() if p.is_file() and README.match(p.name)),
    key=lambda name: (name != "README.md", name),
)

#: The pinned, zero-bounty trial issue: the only participation entry point that is *current*.
TRIAL_ISSUE = "https://github.com/Ikalus1988/MisakaNet/issues/6077"

#: `npx @misaka-net/misakanet-setup` — the one command that covers every installer-managed host.
INSTALLER = "npx @misaka-net/misakanet-setup"

#: The DeepSeek Harness caveat: the installer writes its rules file, its tools come from the plugin.
#: Each README may say this in its own words; what is checked is that it is said at all.
DSH_CAVEAT = ("DSH_HOME", "AGENTS.md")


def text(name: str) -> str:
    return (REPO / name).read_text(encoding="utf-8")


def test_the_readme_set_is_not_empty() -> None:
    """A parity gate over zero files passes vacuously and reads as coverage."""
    assert len(READMES) >= 4, f"expected the four READMEs, found {READMES}"
    assert READMES[0] == "README.md", "README.md is the canonical one and sorts first"


def test_every_readme_links_every_readme() -> None:
    """The switcher is the only way a reader finds the other languages."""
    problems = []
    for name in READMES:
        body = text(name)
        for other in READMES:
            if other == name:
                continue
            if f"]({other})" not in body:
                problems.append(f"{name} does not link {other}")
    assert not problems, (
        "every README must link every other README (a translation nobody can find is a file, "
        "not a translation):\n  " + "\n  ".join(problems)
    )


def test_the_claimed_language_count_matches_the_files() -> None:
    """The "translate this page" item states a number; that number must be the real one.

    The phrasing is free — `zh-CN` writes 四种语言, `ja` writes 4 言語, `es` writes cuatro idiomas.
    What is pinned is the **number**, parsed from each of those forms, against `len(READMES)`.
    """
    words = {
        2: ("two", "二", "2 言語", "dos"),
        3: ("three", "三", "3 言語", "tres"),
        4: ("four", "四", "4 言語", "cuatro"),
        5: ("five", "五", "5 言語", "cinco"),
        6: ("six", "六", "6 言語", "seis"),
    }
    expected = len(READMES)
    problems = []
    for name in READMES:
        body = text(name)
        # The claim lives in the item that tells the reader how to translate the page.
        block = re.search(r"(?is)(translate this page|翻译这一页|翻訳する|Traduce esta página).{0,400}",
                          body)
        if not block:
            problems.append(f"{name}: no 'translate this page' item found")
            continue
        piece = block.group(0)
        found = {n for n, forms in words.items()
                 if any(re.search(rf"(?<![A-Za-z]){re.escape(form)}(?![A-Za-z])", piece)
                        or form in piece for form in forms)}
        if expected not in found:
            problems.append(
                f"{name}: claims {sorted(found) or 'no'} language(s) but the repository ships "
                f"{expected} README files")
    assert not problems, (
        "the language count in each README must match the number of README files: "
        f"{READMES}\n  " + "\n  ".join(problems)
    )


def test_every_readme_links_the_pinned_trial_issue() -> None:
    """The trial issue is the current participation entry point — in every language."""
    missing = [name for name in READMES if TRIAL_ISSUE not in text(name)]
    assert not missing, (
        "the pinned trial issue must be linked from every README, not just the English one "
        f"(missing from: {missing}). It is the call for testing; a report nobody can find "
        "collects nothing."
    )


def _host_table_start(body: str) -> int:
    """Where the install table begins.

    Not "the first table in the document": all four READMEs carry tables above this one (the
    capability rows in `en`/`es`), so anchoring on the first `|---` measured the wrong thing.
    Not "the row naming Claude Code and Codex" either: `zh-CN`/`ja` keep those on separate rows.
    The anchor is the row every one of the four has — the one pointing an MCP client at the
    endpoint — and a table row is the only place that string appears with a leading `|`.
    """
    for line_start in (m.start() for m in re.finditer(r"(?m)^\|", body)):
        line_end = body.find("\n", line_start)
        line = body[line_start:line_end if line_end != -1 else len(body)]
        if "misakanet.org/mcp" in line:
            sep = body.rfind("\n|---", 0, line_start)
            return sep if sep != -1 else line_start
    return -1


def test_the_installer_command_is_visible_before_the_install_table() -> None:
    """A reader who scans the table and stops must still see the one command that covers the hosts.

    The English `| Installer-managed |` row is pinned cell-for-cell by
    `tests/test_integration_docs_truth.py`, so the command cannot go *inside* that row. The shape
    these four now share puts it on its own line immediately before the table, which is both
    readable and compatible with that gate.
    """
    problems = []
    for name in READMES:
        body = text(name)
        if INSTALLER not in body:
            problems.append(f"{name}: the installer command `{INSTALLER}` appears nowhere")
            continue
        table = _host_table_start(body)
        if table == -1:
            problems.append(f"{name}: no install table found (looking for the row that points an MCP "
                            "client at misakanet.org/mcp)")
            continue
        if body.index(INSTALLER) > table:
            problems.append(
                f"{name}: the installer command first appears only after the host-list table, "
                "which is the shape the review called a hidden command")
    assert not problems, "\n  ".join(problems)


def test_every_readme_states_the_deepseek_harness_caveat() -> None:
    """Without it, a DSH reader installs the rules half and finds no tools.

    `README.zh-CN.md` and `README.ja.md` omitted this entirely until 2026-12-02 while `en`/`es`
    carried it — the translations said "installer-managed" and left out the one host for which
    that means half an install.
    """
    missing = [name for name in READMES if not all(part in text(name) for part in DSH_CAVEAT)]
    assert not missing, (
        "every README must say that the installer writes only DeepSeek Harness's rules file "
        f"(`{'`, `'.join(DSH_CAVEAT)}`); missing from: {missing}"
    )


def test_every_readme_says_what_this_is_before_it_says_how_to_install() -> None:
    """A reader who does not know what this is cannot decide to install it.

    Measured 2026-12-05: `README.md` carried a `## What is MisakaNet?` section (the pitch, the
    evidence ladder E0→E4, and the "it is not / it is" table). All three translations jumped
    straight from the badge wall to `## Install`, so `ja` / `zh-CN` / `es` readers were asked to
    run an install command for a project nobody had described to them — and the install section
    sat at line 61-63 in those files against line 88 in English, which is how the omission was
    visible in the line numbers before anyone read the prose.

    The section is allowed to be worded however a translation words it. What is pinned: it
    exists, and it comes **before** the install heading. A translation is not required to be a
    literal rendering — it is required to tell the reader the same thing in the same order.
    """
    intro = re.compile(
        r"^##\s+(What is MisakaNet\?|MisakaNet\s*とは|什么是\s*MisakaNet|¿Qué es MisakaNet\?)",
        re.MULTILINE)
    install = re.compile(r"^##\s+(Install|インストール|安装|Instalación)", re.MULTILINE)

    problems = []
    for name in READMES:
        body = text(name)
        found = intro.search(body)
        if not found:
            problems.append(f"{name}: no 'what is this' section")
            continue
        heading = install.search(body)
        if not heading:
            problems.append(f"{name}: no install heading to order against")
            continue
        if found.start() > heading.start():
            problems.append(
                f"{name}: the 'what is this' section comes after `{heading.group(0).strip()}`, "
                f"so the reader is asked to install before being told what it is")
    assert not problems, (
        "every README must describe the project before it asks for an install:\n  "
        + "\n  ".join(problems)
    )


def test_the_intro_section_is_not_empty_prose() -> None:
    """A heading with one sentence would satisfy the rule above without informing anyone.

    The English section carries the two facts a newcomer needs to decide: what problem it solves
    and how a lesson earns trust. Pinned as **length and two structural markers** rather than as
    wording, so a translation keeps the substance without copying the sentences.
    """
    intro = re.compile(
        r"^##\s+(What is MisakaNet\?|MisakaNet\s*とは|什么是\s*MisakaNet|¿Qué es MisakaNet\?)"
        r"([\s\S]*?)(?=^##\s)", re.MULTILINE)
    problems = []
    for name in READMES:
        match = intro.search(text(name))
        if not match:
            problems.append(f"{name}: no intro section")
            continue
        body = match.group(2)
        if len(body.strip()) < 400:
            problems.append(f"{name}: intro section is {len(body.strip())} chars — too thin to inform")
        if body.count("|") < 6:
            problems.append(f"{name}: intro section has no comparison table")
        if not re.search(r"E[0-4]", body):
            problems.append(f"{name}: intro section does not mention the evidence ladder")
    assert not problems, (
        "the intro section must carry the pitch, the table and the evidence ladder:\n  "
        + "\n  ".join(problems)
    )


if __name__ == "__main__":  # pragma: no cover - manual run
    import sys

    sys.exit(__import__("pytest").main([__file__, "-v"]))
