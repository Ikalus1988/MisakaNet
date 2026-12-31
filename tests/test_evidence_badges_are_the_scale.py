#!/usr/bin/env python3
"""The badge page and the badge artwork describe the same ladder as the code (issue #2747).

For two months `docs/evidence-badges.md` described a ladder that did not exist: E1
"self-reported", E2 "verified fix", E3 "peer-reviewed", E4 "maintainer-verified". Every cell
was wrong, and the page was self-consistent enough (a full "Design Rationale" restating it)
that a reader would take it for the design rather than for a mistake. The lesson pages,
`misakanet/evidence.py` and `docs/trust-semantics.md` were right the whole time.

There was a *third* copy too: `docs/assets/badges/evidence-e*.svg` carried its own short
labels, and the two disagreed with each other — the table's E4 row said "Reused" while the
E4 badge said "Maintainer-verified". Nothing compared any pair of them, which is why a
five-cell error survived a review, a rewrite of the E4 row and two addenda that described
the scale correctly.

So this file pins the two copies that are left, against the one that is the source of truth:

* the table's Meaning / How / Weight columns **are** `EVIDENCE_SEMANTICS` — same strings,
  same numbers, so a reworded claim in the module turns this red instead of drifting;
* each badge's `<title>` carries its level's canonical label, and its visible text is the
  level alone. An image has room for a level, not for a claim: that is how the third
  vocabulary grew;
* neither file may reintroduce the retired wording.

Deliberately not pinned here: the colours. They are the design-convergence gate's business
(`scripts/ci/check_design_convergence.py`, which reads the same SVG files), and a scale is a
ramp — repainting it is a design decision, not a truth claim.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from misakanet.evidence import EVIDENCE_SEMANTICS

REPO = Path(__file__).resolve().parents[1]
PAGE = REPO / "docs" / "evidence-badges.md"
BADGES = REPO / "docs" / "assets" / "badges"

LEVELS = ["E0", "E1", "E2", "E3", "E4"]

# The wording the page used to carry. Each of these is a claim the authoritative table does
# not make; "Self-reported" on its own is fine (E0's label contains it), these are the exact
# phrases that only ever existed in the wrong table.
RETIRED_WORDING = ("Verified fix", "Peer-reviewed", "Maintainer-verified")


def table_rows() -> dict[str, list[str]]:
    """`{level: [cells]}` for the ladder table on the badge page."""
    rows: dict[str, list[str]] = {}
    for line in PAGE.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| E"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        assert len(cells) >= 6, f"the ladder table lost a column: {line!r}"
        rows[cells[0]] = cells
    return rows


def test_the_page_carries_every_level_exactly_once():
    rows = table_rows()
    assert sorted(rows) == LEVELS, (
        f"the badge page describes {sorted(rows)} instead of {LEVELS} — a missing or duplicated "
        "level is a table nobody can read as a scale")


@pytest.mark.parametrize("level", LEVELS)
def test_the_meaning_column_is_the_module_s_table(level: str):
    """Same label, same condition, same weight — the module's tuple, not a paraphrase of it."""
    label, how, weight = EVIDENCE_SEMANTICS[level]
    cells = table_rows()[level]
    _, badge, _colour, meaning, achieved, shown_weight = cells[:6]
    assert meaning == label, (
        f"{level} is {label!r} in misakanet/evidence.py but {meaning!r} on the badge page — "
        "the page is describing a scale that does not exist (#2747)")
    # Backticks are markdown's, not the claim's: `search_signals` and search_signals are the
    # same identifier, and the page is allowed to typeset it.
    assert achieved.replace("`", "") == how, (
        f"{level}'s condition differs: module {how!r}, page {achieved!r}")
    assert shown_weight == f"{weight:.2f}", (
        f"{level}'s weight differs: module {weight}, page {shown_weight!r}")
    assert badge.startswith(f"![{level}]("), (
        f"the {level} row does not show its own badge: {badge!r}")


@pytest.mark.parametrize("level", LEVELS)
def test_each_badge_says_its_level_and_carries_the_canonical_label(level: str):
    svg = BADGES / f"evidence-{level.lower()}.svg"
    text = svg.read_text(encoding="utf-8")
    label = EVIDENCE_SEMANTICS[level][0]
    title = re.search(r"<title[^>]*>([^<]*)</title>", text)
    assert title, f"{level}'s badge has no <title>, so a screen reader gets a picture with no name"
    assert label in title.group(1), (
        f"{level}'s badge title is {title.group(1)!r}, which does not carry {label!r}")
    visible = re.search(r'<text[^>]*>([^<]*)</text>', text)
    assert visible, f"{level}'s badge has no visible text"
    assert visible.group(1).strip() == level, (
        f"{level}'s badge prints {visible.group(1).strip()!r}; the artwork may state the level "
        "and nothing more — a second short vocabulary is how the third copy of the scale grew")


@pytest.mark.parametrize("level", LEVELS)
def test_each_badge_points_its_accessible_name_at_its_title(level: str):
    text = (BADGES / f"evidence-{level.lower()}.svg").read_text(encoding="utf-8")
    named = re.search(r'aria-labelledby="([^"]+)"', text)
    assert named, f"{level}'s badge lost aria-labelledby"
    assert f'id="{named.group(1)}"' in text, (
        f"{level}'s badge names {named.group(1)!r} as its label but nothing carries that id")


def test_the_retired_wording_is_gone_from_both_copies():
    """The phrases that only the wrong table used, in the claims and in the artwork.

    Blockquotes are skipped on purpose: the page keeps its own history there, and a dated
    note that *quotes* the retired wording ("this used to say X") is a record rather than a
    claim. The assertions above are what stop that wording from being a claim again.
    """
    for path in (PAGE, *sorted(BADGES.glob("evidence-e*.svg"))):
        body = chr(10).join(
            line for line in path.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith(">"))
        found = [phrase for phrase in RETIRED_WORDING if phrase in body]
        assert not found, (
            f"{path.name} still carries {found}: those are the retired claims that made the "
            "page disagree with misakanet/evidence.py (#2747)")
