#!/usr/bin/env python3
"""Posting and closing the receipt — the mechanism, not the prose (#1528's remaining half).

The prose was already tested (`test_intake_receipt*.py`). What had never been tested is the act: on
2026-09-21 four intakes sat open for days after their lessons merged, and a sweep on 2026-11-19 found
64 more in exactly that state. A receipt that is composed but never posted is a receipt the reporter
never receives, and the queue reads "still owed" for work that is done.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import intake_receipt  # noqa: E402


class FakeGh:
    """Records the writes a real run would make, in order."""

    def __init__(self, fail_on: str | None = None):
        self.calls: list[tuple[list[str], str | None]] = []
        self.fail_on = fail_on

    def __call__(self, args, body=None):
        self.calls.append((list(args), body))
        if self.fail_on and self.fail_on in " ".join(args):
            return False, "boom"
        return True, "ok"


def test_a_receipt_that_posts_alsocloses_the_intake():
    gh = FakeGh()
    ok, detail = intake_receipt.post_receipt(1234, "receipt text", opener=gh)
    assert ok, detail
    verbs = [(c[0][1], c[0][2]) for c in gh.calls]
    assert verbs == [("comment", "1234"), ("close", "1234")], verbs
    assert gh.calls[0][1] == "receipt text", "the body goes in, not a temp path"
    assert gh.calls[1][0][-2:] == ["--reason", "completed"]


def test_a_failed_comment_does_not_close():
    """Closing without a receipt is worse than neither: the reporter loses the thread and the record."""
    gh = FakeGh(fail_on="comment")
    ok, detail = intake_receipt.post_receipt(1234, "receipt text", opener=gh)
    assert not ok and "comment failed" in detail, detail
    assert [c[0][1] for c in gh.calls] == ["comment"], gh.calls


def test_a_failed_close_says_the_comment_landed():
    gh = FakeGh(fail_on="close")
    ok, detail = intake_receipt.post_receipt(1234, "receipt text", opener=gh)
    assert not ok and "close failed" in detail, detail


@pytest.mark.live_corpus
def test_the_sweep_finds_an_open_intake_whose_lesson_exists():
    lesson = intake_receipt.lessons_citing(1130)
    assert lesson, "the case corpus pins #1130 as converted; if this fails the shape map moved"
    assert intake_receipt.converted_but_open(open_issues=[1130, 999999]) == [1130]


# ── Digest receipts (#6390 stage 4): a question is a comment, not an issue ──────────────────────
#
# The prose half is pinned by `test_intake_receipt_digest.py`; what was missing is the act. The
# container number is the only input, so the two refusals below *are* the safety property: a receipt
# must not land on a week that does not carry its question, and a re-run must leave exactly one.

DIGEST_BODY = "<!-- intake-receipt-for: 1a2b3c4d -->\n\n**回执：你的提问已经有课程答案**\n"


class DigestGh:
    """Stub for the calls digest posting makes: the paged thread read, then at most one write."""

    def __init__(self, rows: list[tuple[int, str]] | None = None, fail_on: str | None = None):
        self.calls: list[tuple[list[str], str | None]] = []
        self.rows = rows or []
        self.fail_on = fail_on

    def __call__(self, args, body=None):
        self.calls.append((list(args), body))
        if self.fail_on and self.fail_on in " ".join(args):
            return False, "boom"
        if "--paginate" in args:
            return True, "\n".join(f"{cid}\t{first}" for cid, first in self.rows)
        return True, "ok"


def test_a_digest_receipt_posts_on_the_thread_that_carries_the_question():
    gh = DigestGh([(11, "<!-- question:1a2b3c4d -->"), (12, "some other question")])
    ok, detail = intake_receipt.post_digest_receipt("q-1a2b3c4d", 6668, DIGEST_BODY, opener=gh)
    assert ok, detail
    assert [c[0][:2] for c in gh.calls] == [["api", "--paginate"], ["issue", "comment"]], gh.calls
    # The read is this thread of this repository, and the write carries the rendered body on stdin.
    assert gh.calls[0][0][2] == "/repos/Ikalus1988/MisakaNet/issues/6668/comments?per_page=100"
    assert "--repo" in gh.calls[1][0] and "6668" in gh.calls[1][0], gh.calls[1][0]
    assert gh.calls[1][1] == DIGEST_BODY


def test_a_digest_receipt_refuses_a_thread_without_that_question():
    """The container number is the only input; without this gate a wrong week is accepted silently."""
    gh = DigestGh([(11, "<!-- question:ffffffff -->")])
    ok, detail = intake_receipt.post_digest_receipt("q-1a2b3c4d", 6668, DIGEST_BODY, opener=gh)
    assert not ok and "wrong week" in detail, detail
    assert len(gh.calls) == 1, gh.calls


def test_an_existing_digest_receipt_is_edited_not_duplicated():
    """#6588's 2,500 duplicates came from trusting a ledger the loop never wrote; the thread is one."""
    gh = DigestGh([(11, "<!-- question:1a2b3c4d -->"),
                   (99, "<!-- intake-receipt-for: 1a2b3c4d -->")])
    ok, detail = intake_receipt.post_digest_receipt("1a2b3c4d", 6668, DIGEST_BODY, opener=gh)
    assert ok, detail
    writes = [c for c in gh.calls if "PATCH" in c[0]]
    assert len(writes) == 1, gh.calls
    assert writes[0][0][3] == "/repos/Ikalus1988/MisakaNet/issues/comments/99", writes[0][0]
    assert json.loads(writes[0][1] or "{}")["body"] == DIGEST_BODY, "the body travels as JSON, on stdin"
    assert not [c for c in gh.calls if c[0][:2] == ["issue", "comment"]], "no second receipt"


def test_a_failed_thread_read_posts_nothing():
    gh = DigestGh(fail_on="--paginate")
    ok, detail = intake_receipt.post_digest_receipt("q-1a2b3c4d", 6668, DIGEST_BODY, opener=gh)
    assert not ok and "comment read failed" in detail, detail
    assert len(gh.calls) == 1, gh.calls


def test_a_digest_body_without_the_marker_is_refused_before_reading():
    gh = DigestGh()
    ok, detail = intake_receipt.post_digest_receipt("q-1a2b3c4d", 6668, "plain prose", opener=gh)
    assert not ok and "marker" in detail, detail
    assert gh.calls == [], "a body that names nothing must not even read the thread"


def test_the_digest_question_pattern_agrees_with_the_answer_sync():
    """One shape, two files: the receipt and the answer pairing must name the same comment."""
    import sync_answered_questions

    samples = [
        "<!-- question:1a2b3c4d -->",
        "<!--question:1a2b3c4d-->",
        " <!-- question: 1a2b3c4d -->",
        "<!-- question:1A2B3C4D -->",
        "<!-- question:1a2b3c4d --> body",
        "text <!-- question:1a2b3c4d -->",
        "<!-- question:1a2b3c -->",
        "<!-- question:zzzzzzzz -->",
    ]
    for sample in samples:
        mine = intake_receipt.DIGEST_QUESTION_RE.match(sample)
        theirs = sync_answered_questions.DIGEST_QUESTION_RE.match(sample)
        assert bool(mine) == bool(theirs), sample
        assert (mine.group(1) if mine else None) == (theirs.group(1) if theirs else None), sample


def test_the_digest_cli_refuses_post_without_a_container(monkeypatch, capsys):
    monkeypatch.setattr(intake_receipt, "lessons_citing_digest", lambda *a, **k: [])
    assert intake_receipt.main(["--digest", "q-1a2b3c4d", "--post"]) == 2
    err = capsys.readouterr().err
    assert "--digest-issue" in err, err
