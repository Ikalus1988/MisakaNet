#!/usr/bin/env python3
"""The homepage's unanswered-questions board (#6686): one request, four fields, two honest states.

What this file exists to hold
-----------------------------
The board answers a question a visitor can ask out loud: *what does the network not know yet?*
The answer is a public list of GitHub issues, so the risks are the ordinary ones:

* **a request nobody budgeted** — the homepage's whole request surface is a list a reviewer is
  asked to hold in their head, and `tests/test_site_request_fanout.py` keeps it under 14. One
  endpoint, one fetch, no fallback;
* **a row quoting something the endpoint does not publish** — the endpoint's own contract is
  `public-issues-only`, and the question body, the maintainer's answer and the reporter are not
  in the payload at all. A row may read four fields and no more;
* **a failure drawn as an empty board** — an unavailable board answers 502 with
  `total_pending: 0`, so an empty state decided *before* the availability check turns "we could
  not ask" into "nothing is waiting", which is a claim the request never made;
* **half a translation** — a key in one dictionary and not the other falls back to English
  silently, and a key nothing renders is the right wording one line away from the wrong one.

Each assertion below can go red on its own: a second fetch, an off-origin one, a row reading a
fifth field, a dropped `escapeHTML`/`safeHref`, the two state checks swapped, a missing key, or
a dead one.

Run: python3 -m pytest tests/test_site_question_board.py -q
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / "docs" / "index.html"
FANOUT = REPO / "tests" / "test_site_request_fanout.py"
LOCALES = {lang: REPO / "docs" / "locales" / f"{lang}.json" for lang in ("en", "zh")}

HOMEPAGE = INDEX.read_text(encoding="utf-8")
FANOUT_SOURCE = FANOUT.read_text(encoding="utf-8")

BOARD_URL = "/api/insights/question-board"
BOARD_KEYS = (
    "questionBoardTitle", "questionBoardCta", "questionBoardHot", "questionBoardTail",
    "questionBoardMore", "questionBoardCount", "questionBoardFirstSeen", "questionBoardEmpty",
    "questionBoardUnavailable", "questionBoardDegraded", "questionBoardUpdated",
    "questionBoardNewHeading", "questionBoardNoChannel",
)
#: The four fields a row may read. The payload carries more (`last_seen`, `kind`, `bounty`);
#: the board shows none of them, and this list is what says so.
ROW_FIELDS = {"title", "url", "count", "first_seen"}
#: What must never reach the DOM: the reporter's own words, the maintainer's answer, the dedup
#: hash and the author. None of them are in the payload, so a row that reached for one would be
#: reaching for something the endpoint does not publish.
FORBIDDEN_FIELDS = ("problem", "answer", "dedup_hash", "author", "query")


def uncommented(text: str) -> str:
    """The page with its comments removed: these assertions are about code, not prose.

    The sibling gate learned this the hard way — a comment documenting a forbidden field quotes
    that field, and the gate then fails on its own explanation.
    """
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?<!:)//[^\n]*", "", text)


UNCOMMENTED = uncommented(HOMEPAGE)


def function_body(source: str, name: str) -> str:
    """The body of `function <name>(…) { … }` — braces counted, so nested blocks are fine."""
    start = source.index(f"function {name}(")
    brace = source.index("{", start)
    depth = 0
    for i in range(brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[brace:i + 1]
    raise AssertionError(f"function {name}() has no closing brace")


def board_code() -> str:
    """The board's own JavaScript: from its endpoint constant to the next block's first function."""
    start = UNCOMMENTED.index("const QUESTION_BOARD_URL")
    end = UNCOMMENTED.index("function activityHistoryValid")
    return UNCOMMENTED[start:end]


def _fanout():
    """The sibling gate's own request-target reader — one rule, two authors."""
    spec = importlib.util.spec_from_file_location("site_request_fanout", FANOUT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── the request surface ──────────────────────────────────────────────────────────────────────────

def test_the_board_reads_one_same_origin_endpoint():
    """One endpoint, one fetch, same origin — and the surface still fits in a reviewer's head."""
    assert f'const QUESTION_BOARD_URL = "{BOARD_URL}"' in HOMEPAGE
    assert HOMEPAGE.count("fetchJSON(QUESTION_BOARD_URL)") == 1, (
        "the board is fetched more than once — the endpoint already answers with its last good "
        "board, so a second request would only spend one to say the same thing"
    )
    targets = _fanout().request_targets(UNCOMMENTED)
    # The reader records the *argument*, so the board's target is its constant — one entry for
    # one call site. The URL itself is checked above, where the constant is defined.
    board_targets = [t for t in targets if t == "QUESTION_BOARD_URL"]
    assert len(board_targets) == 1, board_targets
    off_origin = [t for t in targets if re.search(r"https?://", t)]
    assert not off_origin, f"an off-origin request appeared: {off_origin}"
    assert len(targets) <= 14, f"the request surface grew past what a reviewer can hold: {targets}"


def test_the_board_loader_is_deferred_with_the_other_panels():
    """The board is below the fold, so it starts with the other panels — never on the first paint."""
    at = HOMEPAGE.find("PANEL_DEFER_MS)")
    assert at != -1, "the single deferral constant is gone"
    window = HOMEPAGE[at - 400:at]
    assert "loadQuestionBoard();" in window, "the board is not deferred with the other panels"
    for loader in ("loadContributors();", "loadLatestUpdates();", "loadActivity();"):
        assert loader in window, f"{loader} is no longer deferred with the others"
    assert '"loadQuestionBoard()"' in FANOUT_SOURCE, (
        "the board is not in DEFERRED_LOADERS — the gate no longer covers it"
    )


# ── the privacy contract ────────────────────────────────────────────────────────────────────────

def test_a_row_reads_only_the_whitelisted_fields():
    """Four fields, and the two helpers that make a row safe to print.

    Every renderer is read, not just the two columns': the new-question slot has its own row
    function, and a field it reached for would be a field the endpoint does not publish.
    """
    fields = set()
    for name in ("questionBoardRow", "questionBoardNewRow", "questionBoardMeta"):
        body = function_body(UNCOMMENTED, name)
        fields |= set(re.findall(r"item\.(\w+)", body))
    assert fields <= ROW_FIELDS, f"a row reads {sorted(fields - ROW_FIELDS)}"
    body = function_body(UNCOMMENTED, "questionBoardRow")
    assert "escapeHTML(" in body, "the row prints a title without escaping it"
    assert "safeHref(" in body, "the row links an issue URL without checking where it points"


def test_the_board_never_reaches_for_a_field_the_endpoint_does_not_publish():
    """The question body, the answer, the dedup hash and the reporter are not in the payload."""
    code = board_code()
    for name in FORBIDDEN_FIELDS:
        assert not re.search(rf"\b{name}\b", code, re.IGNORECASE), (
            f"the board reaches for {name!r} — the endpoint does not publish it"
        )


# ── the two states, kept apart ──────────────────────────────────────────────────────────────────

def test_the_empty_board_and_the_unavailable_board_are_different_states():
    """A failure must never be drawn as an empty board."""
    body = function_body(UNCOMMENTED, "loadQuestionBoard")
    code = board_code()
    assert "t('questionBoardEmpty')" in code, "there is no empty state"
    assert "t('questionBoardUnavailable')" in code, "there is no unavailable state"
    assert "questionBoardUnavailable(state, grid)" in body, (
        "the loader never reaches the unavailable state"
    )
    assert "board.success === false" in body and "board.available === false" in body, (
        "the board does not read the endpoint's own availability flags"
    )
    assert body.index("board.available === false") < body.index("total === 0"), (
        "the empty state is decided before the availability check — an unavailable board answers "
        "502 with total_pending: 0, so this order draws a failure as an empty board"
    )
    assert "counts.total_pending" in body, "the empty state is not read from the pending count"
    assert "hotRows.length" in body and "tailRows.length" in body, (
        "pending questions with nothing to show are not detected"
    )


# ── the copy ────────────────────────────────────────────────────────────────────────────────────

def test_every_board_key_is_in_both_dictionaries():
    for lang in ("en", "zh"):
        locale = json.loads(LOCALES[lang].read_text(encoding="utf-8"))
        for key in BOARD_KEYS:
            assert key in locale, f"{lang}.json has no {key}"
            assert locale[key].strip(), f"{lang}.json's {key} is empty"


def test_no_board_key_is_dead():
    """A key nothing renders is the right wording one line away from the wrong one."""
    referenced = set(re.findall(r'data-i18n="([^"]+)"', HOMEPAGE))
    referenced |= set(re.findall(r"t\('([^']+)'\)", HOMEPAGE))
    dead = [key for key in BOARD_KEYS if key not in referenced]
    assert not dead, f"nothing on the page renders {dead}"


def test_the_board_is_a_labelled_section_that_links_to_the_unsolved_map():
    section = re.search(
        r'<section class="section" aria-labelledby="question-board-heading">(.*?)</section>',
        HOMEPAGE, re.S)
    assert section, "the board section is gone"
    assert 'href="/insights/unsolved-map.html"' in section.group(1), (
        "the block does not carry the link to the full unsolved map"
    )
    heading = re.search(r'<h2 id="question-board-heading"[^>]*>([^<]*)</h2>', HOMEPAGE)
    assert heading, "the board has no heading for its section to be named by"


def test_the_board_sits_after_the_hero_panel_and_before_the_browse_block():
    """The block belongs to the page's closing pair: what is missing, then what is there."""
    hero = HOMEPAGE.index("<!-- /.content-glass -->")
    board = HOMEPAGE.index('id="question-board-heading"')
    browse = HOMEPAGE.index("<!-- browse-by-topic:start -->")
    assert hero < board < browse, (
        "the board moved: it belongs after the hero panel and before the browse block"
    )


# ── the new-question slot (#6686) ───────────────────────────────────────────────────────────────

def test_the_new_slot_adds_no_request():
    """One endpoint, one fetch — the new slot is a field of the payload, not a new call."""
    targets = _fanout().request_targets(UNCOMMENTED)
    board_targets = [t for t in targets if t == "QUESTION_BOARD_URL"]
    assert len(board_targets) == 1, board_targets
    assert len(targets) <= 14, f"the request surface grew past what a reviewer can hold: {targets}"


def test_the_new_slot_is_capped_and_disappears_when_there_is_none():
    """Two rows at most, and no heading over an empty list."""
    body = function_body(UNCOMMENTED, "loadQuestionBoard")
    assert "const QUESTION_BOARD_NEW_LIMIT = 2;" in UNCOMMENTED, (
        "the new slot's cap is gone or is not two"
    )
    assert ".slice(0, QUESTION_BOARD_NEW_LIMIT)" in body, "the payload is not capped"
    assert "board.new_questions" in body, "the new slot does not read the payload's field"
    assert "newBlock.hidden = !newRows.length" in body, (
        "an empty new slot would leave its heading over nothing"
    )


def test_the_new_slot_has_its_own_path_and_borrows_no_column_slot():
    """The two columns render their own rows; the new slot renders its own."""
    body = function_body(UNCOMMENTED, "loadQuestionBoard")
    assert "hot.innerHTML = hotRows.map(questionBoardRow).join('')" in body
    assert "tail.innerHTML = tailRows.map(questionBoardRow).join('')" in body
    assert "newList.innerHTML = newRows.map(questionBoardNewRow).join('')" in body, (
        "the new slot does not have its own renderer"
    )
    for line in body.splitlines():
        if "hot.innerHTML" in line or "tail.innerHTML" in line:
            assert "new_questions" not in line, (
                "a new row leaked into one of the two columns: " + line.strip()
            )


def test_the_new_slot_is_marked_up_inside_the_board_section():
    """A heading and a list, both inside the block, and the list starts hidden."""
    section = re.search(
        r'<section class="section" aria-labelledby="question-board-heading">(.*?)</section>',
        HOMEPAGE, re.S)
    assert section, "the board section is gone"
    block = section.group(1)
    assert 'data-i18n="questionBoardNewHeading"' in block, "the new slot has no heading"
    assert 'id="question-board-new-list"' in block, "the new slot has no list"
    assert re.search(r'<div class="question-board-new" id="question-board-new" hidden>', block), (
        "the new slot does not start hidden — an empty slot would show its heading"
    )


def test_the_board_carries_thirteen_keys():
    """Eleven from the first round, two from the new slot — and no more."""
    assert len(BOARD_KEYS) == 13, BOARD_KEYS
    assert len(set(BOARD_KEYS)) == 13, "a key is listed twice"
