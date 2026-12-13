#!/usr/bin/env python3
"""The intake confirmation card must not hide its own buttons (#6648).

`renderIntakeCard()` pre-wraps every field and appends the action row last, inside a card the host
renders at a fixed 460 px. A long report therefore pushed 确认提交 below the visible area:

    measured 2026-12-02, three cards in one session
      ~700 characters   → submitted
      1,361 characters  → not submitted
      ~3,500 characters → not submitted

From the agent's side those two look exactly like "the user changed their mind", which is why the
defect survived: nothing anywhere records "the button was rendered off-screen".

The fix is structural, so the assertion is too: the field list lives in a bounded scroll container
and the action row is **after** it, outside that container. A quote in a comment would pass a
"mentions overflow" check while rendering exactly the old shape.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
OFFICIAL = REPO / ".cindy-plugin" / "main.js"
COMMUNITY = REPO / ".cindy-plugin-community" / "main.js"


def _function_body(text: str, name: str) -> str:
    start = text.index(f"function {name}(")
    depth = 0
    for index in range(text.index("{", start), len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    raise AssertionError(f"{name} has unbalanced braces")


@pytest.mark.parametrize("path", [OFFICIAL, COMMUNITY], ids=["official", "community"])
def test_the_field_list_scrolls_and_the_action_row_does_not(path):
    body = _function_body(path.read_text(encoding="utf-8"), "renderIntakeCard")

    rows_div = re.search(r"'<div style=\"([^\"]*)\">' \+ rows", body)
    assert rows_div, "the field list is not wrapped in its own div any more — re-read this test"
    style = rows_div.group(1)
    assert "max-height" in style and "overflow" in style, (
        "the field list has no bound, so a long report pushes the action row out of the card: "
        f"{style!r}")

    # Position is the assertion: a button rendered before the bounded container ends is inside it,
    # i.e. below the fold again.
    rows_at = body.index("+ rows +")
    confirm_at = body.index("CARD_ACTION_CONFIRM")
    assert rows_at < confirm_at, "the confirm button is rendered before the field list"


@pytest.mark.parametrize("path", [OFFICIAL, COMMUNITY], ids=["official", "community"])
def test_the_confirm_button_is_the_first_action_in_the_row(path):
    """A long report must not put 不提交 where 确认提交 used to be either."""
    body = _function_body(path.read_text(encoding="utf-8"), "renderIntakeCard")
    confirm = body.index("CARD_ACTION_CONFIRM")
    cancel = body.index("CARD_ACTION_CANCEL")
    assert confirm < cancel, "cancel is rendered before confirm"
