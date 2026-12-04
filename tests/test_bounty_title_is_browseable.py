"""The bounty title has to be readable in a list, because that is the only place it is read.

Measured 2026-12-04: **74 open bounty issues carried two titles between them** — "Answer the 3
linked question(s)" and "Answer the 2 linked question(s)" — because the generated title contained
nothing but the count. GitHub's issue list shows the title and no body, so a reader scanning it
cannot tell one failure from another. The reading "nobody picks these up" was therefore not
disinterest: the list could not be browsed.

These tests pin the properties a browseable title needs, and the two ways truncation can go wrong.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from scripts.question_autopilot import TITLE_MAX, bounty_title  # noqa: E402


def test_the_topic_is_in_the_title_and_comes_before_the_count():
    title = bounty_title(["database", "locked", "sqlite"], 2)
    assert "database" in title, title
    assert "locked" in title, title
    # The topic is what a reader decides on, so it must precede the count.
    assert title.index("database") < title.index("2 linked"), title


def test_two_different_topics_give_two_different_titles():
    """The failure this exists for: different clusters, identical titles."""
    a = bounty_title(["database", "locked"], 2)
    b = bounty_title(["pip", "install", "timeout"], 2)
    assert a != b, (a, b)
    # Same count on purpose — the old title would have been identical here.
    assert "2 linked" in a and "2 linked" in b


def test_every_title_is_one_line():
    title = bounty_title(["a topic\nwith a newline", "and\ttab"], 3)
    assert "\n" not in title and "\r" not in title, repr(title)


def test_a_long_topic_is_cut_and_marked_with_an_ellipsis_inside_the_backticks():
    title = bounty_title(["averylongtoken" * 6], 2)
    assert len(title) <= TITLE_MAX, (len(title), title)
    # The ellipsis marks a truncated *topic*, so it sits inside the backticks — the title itself
    # still ends with the count, which survives truncation (asserted separately below).
    topic = title[title.index("`") + 1:title.index("`", title.index("`") + 1)]
    assert topic.endswith("…"), title
    assert title.endswith("answer 2 linked question(s)"), title


def test_a_word_boundary_is_preferred_when_one_exists():
    """Two real words that overflow: the cut lands between them, not mid-token."""
    title = bounty_title(["database", "locked", "sqlite", "wal", "contention", "timeout"], 2)
    topic = title[title.index("`") + 1:title.index("`", title.index("`") + 1)]
    if topic.endswith("…"):
        # No dangling partial word: everything before the ellipsis is one of the input tokens,
        # or a space-joined prefix of them.
        assert not topic[:-1].endswith(" "), title
        for word in topic[:-1].split(" "):
            assert word in ("database", "locked", "sqlite", "wal", "contention", "timeout"), (
                word, title)


def test_the_backticks_always_pair_off():
    """An unterminated backtick renders the rest of the title as inline code in every client."""
    for shared, n in (
        (["database", "locked"], 2),
        (["averylongtoken" * 6], 7),
        (["one"], 2),
    ):
        title = bounty_title(shared, n)
        assert title.count("`") % 2 == 0, title
        assert title.count("`") <= 2, title


def test_truncation_never_leaves_the_topic_outside_its_backticks():
    """The topic is either fully inside a pair or absent — never half-emitted."""
    title = bounty_title(["averylongtoken" * 6], 2)
    if "`" in title:
        opening = title.index("`")
        closing = title.index("`", opening + 1)
        assert closing > opening + 1, title  # not an empty pair
        topic = title[opening + 1:closing]
        assert topic.strip(), title


def test_an_empty_topic_still_produces_a_usable_title():
    """No topic is not a licence to emit a dangling separator or an empty backtick pair."""
    title = bounty_title([], 2)
    assert title.startswith("[Bounty] "), title
    assert "`" not in title, title
    assert "2 linked" in title, title
    assert "—" not in title.split("]", 1)[1].lstrip(), title


def test_the_count_survives_truncation():
    """The count is the budget a reader plans with; truncating the topic must not eat it."""
    for shared in (["database", "locked"], ["averylongtoken" * 6]):
        for n in (2, 13):
            title = bounty_title(shared, n)
            assert f"answer {n} linked question(s)" in title, title


@pytest.mark.parametrize("count", [2, 3, 10, 74])
def test_the_shape_is_stable_across_counts(count):
    title = bounty_title(["database", "locked"], count)
    assert title.startswith("[Bounty] `"), title
    assert title.endswith(f"answer {count} linked question(s)"), title
