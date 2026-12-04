#!/usr/bin/env python3
"""`check_portfolio_drift.py` must be able to say three different things.

The script is the only thing standing between "the portfolio quotes a number the
corpus outgrew" and "nobody notices for four months", so its verdicts are the
product. Measured 2026-12-03, the real drift it was written for was 1,200 quoted
against a 1,236 corpus — and the failure mode worth guarding is the opposite:
a floor claim (`1.2k+`) is allowed to be *behind* the corpus and is not allowed
to be *ahead* of it, because a `+` means "at least this many".

Every case injects a fake fetcher; no test touches the network.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import scripts.check_portfolio_drift as drift  # noqa: E402


def _run(monkeypatch, pages: dict[str, str], truth: int = 1236) -> tuple[int, list[str]]:
    """Run `compare` against canned pages and a canned badge."""
    monkeypatch.setattr(drift, "read_badge", lambda ref: truth)

    def fake_fetch(url: str, timeout: int = 0) -> str:  # noqa: ARG001
        page = url.split("ikalus1988.github.io", 1)[-1].lstrip("/")
        # A page that is not in the fixture answers "nothing to see", not "site down":
        # the unreadable case is spelled by raising from the empty fixture below.
        if not pages:
            raise OSError(f"no fixture for {url}")
        return pages.get(page, "<p>nothing numeric here</p>")

    monkeypatch.setattr(drift, "fetch", fake_fetch)
    return drift.run("https://ikalus1988.github.io/", "origin/data")


def test_floor_below_corpus_is_consistent(monkeypatch):
    pages = {p: "<p>1.2k+ verified lessons</p>" for p in drift.PAGES}
    code, lines = _run(monkeypatch, pages)
    assert code == 0, lines
    assert any("<= 1236" in line for line in lines)


def test_floor_above_corpus_is_drift(monkeypatch):
    """"1.3k+" against a 1,236 corpus claims more than exists."""
    pages = {p: "<p>1.3k+ verified lessons</p>" for p in drift.PAGES}
    code, lines = _run(monkeypatch, pages)
    assert code == 1
    assert any("AHEAD OF THE CORPUS" in line for line in lines)


def test_bare_absolute_count_is_drift_even_when_correct(monkeypatch):
    """`1,236` is true today and wrong tomorrow — reported anyway."""
    pages = {p: "<p>1,236 verified lessons</p>" for p in drift.PAGES}
    code, lines = _run(monkeypatch, pages, truth=1236)
    assert code == 1
    assert any("absolute count will drift" in line for line in lines)


def test_the_real_2026_12_03_drift_is_caught(monkeypatch):
    """The exact text that was live when this was written."""
    pages = {"": "<b>568★</b> · 1,200 verified lessons · <b>#13</b> / 2,074"}
    code, lines = _run(monkeypatch, pages)
    assert code == 1
    assert any("1,200" in line for line in lines)


def test_unreadable_page_cannot_answer(monkeypatch):
    """A site that is down is not evidence that its numbers are wrong."""
    code, lines = _run(monkeypatch, {})  # every fetch raises
    assert code == 2
    assert any("COULD NOT READ" in line for line in lines)


def test_page_with_no_claim_is_not_a_finding(monkeypatch):
    pages = {p: "<p>nothing numeric here</p>" for p in drift.PAGES}
    code, lines = _run(monkeypatch, pages)
    assert code == 0
    assert any("quotes no absolute lesson count" in line for line in lines)


def test_kilo_without_plus_reported(monkeypatch):
    """`1.2k` reads as an absolute claim, so it must not pass silently."""
    pages = {p: "<p>1.2k verified lessons</p>" for p in drift.PAGES}
    code, lines = _run(monkeypatch, pages)
    assert code == 1
    assert any("absolute count will drift" in line for line in lines)


def test_duplicate_claims_reported_once(monkeypatch):
    """The homepage repeats the sentence inside the terminal script."""
    pages = {p: "<p>1,200 verified lessons</p><script>'1,200 verified lessons'</script>"
             for p in drift.PAGES}
    code, lines = _run(monkeypatch, pages)
    assert code == 1
    reported = [line for line in lines if "absolute count will drift" in line]
    assert len(reported) == len(drift.PAGES), reported


def test_number_parsing():
    assert drift.compare("1.2k+ lessons", 1236) == 1200
    assert drift.compare("1,200+ lessons", 1236) == 1200
    assert drift.compare("999+ lessons", 1236) == 999
