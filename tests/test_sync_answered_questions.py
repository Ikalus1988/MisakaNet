"""Unit tests for scripts/sync_answered_questions.py.

Covers:
  - fnv1a_hex parity with JS worker hashString
  - parse_kind_and_problem (kind/problem/error extraction, fallback)
  - extract_answer (marker priority, fallback, rejection of automated markers)
  - ANSWER_MARKERS / AUTOMATED_MARKERS coverage
"""
from __future__ import annotations

import pytest

from scripts.sync_answered_questions import (
    ANSWER_MARKERS,
    AUTOMATED_MARKERS,
    _d1_rows,
    extract_answer,
    fnv1a_hex,
    parse_kind_and_problem,
    upsert_answered,
)


# ── fnv1a_hex ────────────────────────────────────────────────────────────


class TestFnv1aHex:
    """Verify Python impl matches JS worker hashString (FNV-1a 32-bit, hex8)."""

    @pytest.mark.parametrize("input_str, expected", [
        ("", "811c9dc5"),
        ("a", "e40c292c"),
        ("test", "afd071e5"),
        ("hello world", "d58b3fa7"),
        # Real dedupSource-like strings
        ("question:how to fix:Error 500", None),  # length-agnostic smoke
        ("bug:login fails:timeout", None),
    ])
    def test_basic_known_hashes(self, input_str, expected):
        result = fnv1a_hex(input_str)
        assert len(result) == 8
        assert result == result.lower()
        assert all(c in "0123456789abcdef" for c in result)
        if expected is not None:
            assert result == expected

    def test_parity_with_js_hash_known_values(self):
        """These are hand-verified from JS: hashString(''), hashString('a'), etc."""
        assert fnv1a_hex("") == "811c9dc5"
        assert fnv1a_hex("a") == "e40c292c"
        assert fnv1a_hex("test") == "afd071e5"

    def test_deterministic(self):
        s = "question:How do I configure?|:Connection refused"
        assert fnv1a_hex(s) == fnv1a_hex(s)

    def test_different_inputs_different_hashes(self):
        assert fnv1a_hex("question:a:b") != fnv1a_hex("bug:a:b")
        assert fnv1a_hex("question:a:b") != fnv1a_hex("question:a:c")

    def test_unicode(self):
        result = fnv1a_hex("question:如何配置:错误")
        assert len(result) == 8


# ── parse_kind_and_problem ────────────────────────────────────────────────


BODY_QUESTION = """**Kind:** question

## Problem
How do I configure the worker timeout?

## Error
Connection refused on port 8787
"""

BODY_BUG = """**Kind:** bug

## Problem
Login fails intermittently

## Error
500 Internal Server Error
"""

BODY_NO_SECTIONS = """**Kind:** question

Some free-text description of the problem without section headers.
It spans multiple lines and includes <details>hidden content</details>.
"""

BODY_EMPTY = ""
BODY_NO_KIND = """## Problem
Something is broken
"""


class TestParseKindAndProblem:

    def test_extracts_question_kind(self):
        kind, problem, error = parse_kind_and_problem(BODY_QUESTION)
        assert kind == "question"
        assert "configure the worker timeout" in problem
        assert "Connection refused" in error

    def test_extracts_bug_kind(self):
        kind, problem, error = parse_kind_and_problem(BODY_BUG)
        assert kind == "bug"
        assert "Login fails" in problem
        assert "500 Internal Server" in error

    def test_kind_case_insensitive(self):
        body = "**Kind:** Question\n## Problem\nTest"
        kind, _, _ = parse_kind_and_problem(body)
        assert kind == "question"

    def test_fallback_when_no_sections(self):
        kind, problem, error = parse_kind_and_problem(BODY_NO_SECTIONS)
        assert kind == "question"
        assert "free-text description" in problem
        assert error == ""  # No Error section

    def test_strips_details_tags_in_fallback(self):
        body = "**Kind:** question\n\n<details>hidden stuff</details>\nVisible text here"
        _, problem, _ = parse_kind_and_problem(body)
        assert "hidden stuff" not in problem
        assert "Visible text" in problem

    def test_empty_body(self):
        kind, problem, error = parse_kind_and_problem(BODY_EMPTY)
        assert kind == ""
        assert problem == ""
        assert error == ""

    def test_no_kind_header(self):
        kind, problem, _ = parse_kind_and_problem(BODY_NO_KIND)
        assert kind == ""
        assert "Something is broken" in problem

    def test_a_long_problem_is_not_truncated(self):
        """The 2,000-char cap this used to assert is the defect, not the contract (#2983).

        `parse_kind_and_problem` exists to reproduce the text the worker hashed, and the worker
        hashed the whole submission. Truncating here produced a `dedup_hash` no re-submission could
        ever match, so the answer sat in D1 unreachable. `tests/test_dedup_hash_agreement.py` pins
        the consequence; this pins that the text survives at all.
        """
        long_problem = "x" * 5000
        body = f"**Kind:** question\n## Problem\n{long_problem}"
        _, problem, _ = parse_kind_and_problem(body)
        assert len(problem) == 5000

    def test_a_long_error_is_not_truncated(self):
        long_error = "e" * 3000
        body = f"**Kind:** question\n## Problem\nP\n## Error\n{long_error}"
        _, _, error = parse_kind_and_problem(body)
        assert len(error) == 3000

    def test_the_fallback_branch_does_not_truncate_either(self):
        # The no-`## Problem` path had its own `[:2000]`, which would have diverged from the
        # section path on the same text.
        body = "**Kind:** question\n**Source:** github\n" + ("y" * 4000)
        _, problem, _ = parse_kind_and_problem(body)
        assert len(problem) == 4000

    def test_strips_source_and_dedup_from_fallback(self):
        body = "**Kind:** question\n**Source:** github\n**Dedup:** abc123\nActual content here"
        _, problem, _ = parse_kind_and_problem(body)
        assert "Source" not in problem
        assert "Dedup" not in problem
        assert "Actual content" in problem


# ── extract_answer ────────────────────────────────────────────────────────


def _comment(body: str, login: str = "maintainer", cid: int = 1,
             created_at: str = "2026-01-01T00:00:00Z") -> dict:
    return {"body": body, "user": {"login": login}, "id": cid, "created_at": created_at}


class TestExtractAnswer:

    def test_marker_priority_misakanet_answer(self):
        comments = [
            _comment("some earlier comment", cid=1),
            _comment("<!-- misakanet-answer -->\nThe answer is 42.", cid=2),
        ]
        answer, at, cid = extract_answer(comments)
        assert "The answer is 42" in answer
        assert cid == 2

    def test_marker_priority_answered_header(self):
        comments = [
            _comment("## ✅ Answered\nUse the new config flag.", cid=3),
        ]
        answer, _, cid = extract_answer(comments)
        assert cid == 3

    def test_marker_priority_answer_bracket(self):
        comments = [
            _comment("## [ANSWER]\nSet WORKER_TIMEOUT=30.", cid=4),
        ]
        answer, _, cid = extract_answer(comments)
        assert cid == 4

    def test_rejects_automated_marker(self):
        """A comment with both an answer marker AND an automated marker is skipped."""
        comments = [
            _comment("<!-- misakanet-answer --><!-- misakanet-intake-triage -->auto reply", cid=5),
            _comment("Real maintainer answer here, long enough to pass the 100-character fallback threshold that the function checks.", cid=6),
        ]
        answer, _, cid = extract_answer(comments)
        assert cid == 6

    def test_fallback_to_last_non_bot_comment(self):
        comments = [
            _comment("short", login="bot[bot]", cid=1),
            _comment("<!-- misakanet-intake-triage -->auto", login="bot[bot]", cid=2),
            _comment("This is a substantial maintainer reply with enough length to qualify for the fallback detection logic.", cid=3),
        ]
        answer, _, cid = extract_answer(comments)
        assert cid == 3

    def test_fallback_skips_short_comments(self):
        """Comments under 100 chars are too short for fallback."""
        comments = [
            _comment("ok", login="user", cid=1),
            _comment("sure thing", login="user", cid=2),
            _comment("This is a detailed maintainer response that exceeds the minimum length threshold for fallback detection.", cid=3),
        ]
        answer, _, cid = extract_answer(comments)
        assert cid == 3

    def test_no_answer_found(self):
        comments = [
            _comment("short", login="user", cid=1),
            _comment("<!-- misakanet-intake-triage -->auto reply", login="bot[bot]", cid=2),
        ]
        answer, at, cid = extract_answer(comments)
        assert answer is None
        assert cid is None

    def test_empty_comments(self):
        answer, at, cid = extract_answer([])
        assert answer is None
        assert cid is None

    def test_returns_created_at(self):
        comments = [_comment("<!-- misakanet-answer -->Answer text.", created_at="2026-06-15T10:00:00Z", cid=10)]
        _, at, _ = extract_answer(comments)
        assert at == "2026-06-15T10:00:00Z"

    def test_automated_markers_exhaustive(self):
        """Every AUTOMATED_MARKERS value causes rejection when paired with an answer marker."""
        for marker in AUTOMATED_MARKERS:
            body = f"<!-- misakanet-answer -->{marker}"
            comments = [
                _comment(body, cid=1),
                _comment("Genuine maintainer response that is definitely long enough for the 100-character fallback detection threshold to pass.", cid=2),
            ]
            _, _, cid = extract_answer(comments)
            assert cid == 2, f"marker {marker!r} should have been rejected"


# ── marker constants ─────────────────────────────────────────────────────


class TestMarkerConstants:

    def test_answer_markers_non_empty(self):
        assert len(ANSWER_MARKERS) >= 3

    def test_automated_markers_non_empty(self):
        assert len(AUTOMATED_MARKERS) >= 5

    def test_no_overlap(self):
        overlap = set(ANSWER_MARKERS) & set(AUTOMATED_MARKERS)
        assert not overlap, f"overlapping markers: {overlap}"


class TestStoredAnswerHasNoRoutingMarkers:
    """What gets stored is what agents later receive, so the routing marker must not be in it.

    Measured 2026-09-25 while answering issue #2099 — the first answer written with the
    `<!-- misakanet-answer -->` marker rather than the older `## ✅ Answered` heading: the stored row began
    with the HTML comment, and both delivery paths serve the row verbatim (`misakanet_search` as
    `type=faq`, the re-submission pull as `answer`). So every agent retrieving it got an HTML comment as
    the first line of the FAQ entry. The earlier answers were unaffected, which is why it went unnoticed.
    """

    def test_the_html_comment_marker_is_not_stored(self):
        comments = [_comment("<!-- misakanet-answer -->\nThe answer is 42.", cid=2)]
        answer, _, _ = extract_answer(comments)
        assert "misakanet-answer" not in answer, "the routing marker is being stored as content"
        assert answer.startswith("The answer is 42"), answer[:60]

    def test_a_marker_on_its_own_line_leaves_no_leading_blank(self):
        answer, _, _ = extract_answer([_comment("<!-- misakanet-answer -->\n\nBody starts here.")])
        assert answer == "Body starts here."

    def test_the_visible_headings_are_kept(self):
        """`## ✅ Answered` is a heading a maintainer wrote — it is content, not a routing signal.

        Stripping it would be editing the answer, and the three older rows in D1 use exactly this shape.
        """
        answer, _, _ = extract_answer([_comment("## ✅ Answered\nUse the new config flag.")])
        assert answer.startswith("## ✅ Answered"), answer[:60]

    def test_the_bracket_heading_is_kept(self):
        answer, _, _ = extract_answer([_comment("## [ANSWER]\nSet WORKER_TIMEOUT=30.")])
        assert answer.startswith("## [ANSWER]"), answer[:60]

    def test_the_fallback_path_also_stores_served_text(self):
        """The fallback (no marker at all) returns what it stores too, so it is held to the same rule."""
        comments = [_comment("A plain maintainer answer, long enough to clear the fallback threshold. " * 3,
                             login="maintainer", cid=9)]
        answer, _, cid = extract_answer(comments)
        assert cid == 9
        assert "misakanet-answer" not in answer
        assert answer.startswith("A plain maintainer answer")


# ── the two paths must agree on the same data (#3012) ─────────────────────


class TestLabelAndBodyDisagreement:
    """An issue can carry the `question` label and declare another kind in its body.

    Two code paths read that: `main(--issue N)` and the daily sweep. Until #3012 they disagreed —
    the sweep skipped it in silence while `--issue` returned 1 and turned the closing workflow
    red. Neither wrote a row, which is the safe outcome; the silence is what made it invisible.
    """

    @staticmethod
    def _issue(number: int, body: str, labels: list[str], state: str = "closed") -> dict:
        return {
            "number": number,
            "body": body,
            "state": state,
            "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/{number}",
            "labels": [{"name": n} for n in labels],
        }

    def test_the_sweep_records_a_mismatch_instead_of_dropping_it_silently(self, monkeypatch):
        from scripts import sync_answered_questions as s

        monkeypatch.setattr(s, "MISMATCHES", [])
        monkeypatch.setattr(s, "gh_api", lambda _path: [
            self._issue(2895, "## a body with no Kind marker at all", ["question", "answered"]),
        ])
        assert s.fetch_question_issues(closed=True) == []
        assert s.MISMATCHES == [(2895, "")], (
            "the label/body disagreement must be recorded; a silent skip is the bug"
        )

    def test_the_sweep_does_not_record_a_real_question(self, monkeypatch):
        from scripts import sync_answered_questions as s

        monkeypatch.setattr(s, "MISMATCHES", [])
        monkeypatch.setattr(s, "gh_api", lambda _path: [
            self._issue(1, "**Kind:** question\n\n## Problem\nq", ["question"]),
        ])
        assert len(s.fetch_question_issues(closed=True)) == 1
        assert s.MISMATCHES == []

    def test_the_issue_path_skips_cleanly_instead_of_failing(self, monkeypatch, capsys):
        """Returning 1 here made every such close turn a required-looking job red for nothing."""
        from scripts import sync_answered_questions as s

        monkeypatch.setattr(s, "gh_api", lambda _path: self._issue(
            2895, "## no Kind marker", ["question", "answered"]))
        monkeypatch.setattr(s.sys, "argv", ["sync_answered_questions.py", "--issue", "2895"])
        assert s.main() == 0, "not-a-question is a skip, not a sync failure"
        out = capsys.readouterr().out
        assert "2895" in out and "nothing" in out, out[:200]


class TestAnsweredNonQuestionIntake:
    """The salvage pass answers reports that were never questions (#4454).

    The worker's re-submission pull looks the dedup hash up in the same `questions` table ("works
    for questions and any intake"), so an answered `missing_lesson` report is reachable through
    `misakanet_me_inbox` — but only if `--issue` stops refusing every non-question kind.
    """

    @staticmethod
    def _issue(number: int, body: str, labels: list[str]) -> dict:
        return {
            "number": number,
            "body": body,
            "state": "closed",
            "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/{number}",
            "labels": [{"name": n} for n in labels],
        }

    def test_an_answered_missing_lesson_is_stored(self, monkeypatch, capsys):
        from scripts import sync_answered_questions as s

        body = "**Kind:** missing_lesson\n**Dedup:** `e141aeb5-cb3`\n\n## Problem\nsomething broke"
        monkeypatch.setattr(s, "gh_api", lambda path: (
            [{"body": "<!-- misakanet-answer -->\n## ✅ Answered\nuse the cache"}]
            if "comments" in path else self._issue(2846, body, ["answered", "intake"])
        ))
        calls = []
        monkeypatch.setattr(s, "upsert_answered", lambda issue: calls.append(issue["number"]) or True)
        monkeypatch.setattr(s.sys, "argv", ["sync_answered_questions.py", "--issue", "2846"])

        assert s.main() == 0
        assert calls == [2846], "an answered non-question intake must still be stored"
        assert "upserted" in capsys.readouterr().out

    def test_an_unanswered_non_question_still_skips(self, monkeypatch, capsys):
        from scripts import sync_answered_questions as s

        body = "**Kind:** missing_lesson\n\n## Problem\nsomething broke"
        monkeypatch.setattr(s, "gh_api", lambda path: self._issue(2846, body, ["intake"]))
        monkeypatch.setattr(s.sys, "argv", ["sync_answered_questions.py", "--issue", "2846"])

        assert s.main() == 0
        out = capsys.readouterr().out
        assert "nothing" in out, out[:200]


# ── The digest half (#6390 stage 3) ──────────────────────────────────────────────────────────
#
# A question filed on its week's digest is **one comment**, its answer is **another comment carrying
# `<!-- answer-for: <dedup8> -->`**, and its row lives in `digest_questions` keyed by `dedup_hash`
# instead of `issue_number`. The cases below are the ones that decide whether an answer can be lost:
# the pairing rules (marker + human), the mismatch shapes (marker naming nothing, two answers to one
# question, an answer to a question whose row never landed), and the "never store a receipt as an
# answer" rule that #6383 cost.


def _digest_comment(body: str, login: str = "Ikalus1988", association: str = "OWNER",
                    cid: int = 1, created_at: str = "2026-12-13T00:00:00Z",
                    html_url: str | None = None) -> dict:
    return {
        "body": body,
        "user": {"login": login},
        "author_association": association,
        "id": cid,
        "created_at": created_at,
        "html_url": html_url or f"https://github.com/Ikalus1988/MisakaNet/issues/700#issuecomment-{cid}",
    }


QUESTION_BODY = """<!-- question:aaaa1111 -->

**Kind:** question
**Source:** claude-code
**Dedup:** `aaaa1111`

## Problem
How do I rotate the MCP token without losing the node?

---

_Submitted via remote MCP (claude-code). No account required._

_To answer: reply with `<!-- answer-for: aaaa1111 -->` as the first line, then your answer._
"""


def _answer(body: str, dedup: str = "aaaa1111", **kw) -> dict:
    return _digest_comment(f"<!-- answer-for: {dedup} -->\n{body}", **kw)


class TestPairDigestAnswers:

    def test_a_marker_from_a_human_pairs(self):
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([_digest_comment(QUESTION_BODY), _answer("Rotate it with `POST /mcp/pair`.", cid=2)])
        assert paired["questions"]["aaaa1111"]["comment_id"] == 1
        assert "rotate the MCP token" in paired["questions"]["aaaa1111"]["problem"]
        assert paired["answers"]["aaaa1111"]["comment_id"] == 2
        assert paired["answers"]["aaaa1111"]["text"] == "Rotate it with `POST /mcp/pair`."
        assert paired["orphans"] == [] and paired["ambiguous"] == []

    def test_the_stored_answer_does_not_carry_the_marker(self):
        """`digest_questions.answer` is served verbatim to agents as an FAQ entry."""
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([_digest_comment(QUESTION_BODY), _answer("Body.", cid=2)])
        assert "answer-for" not in paired["answers"]["aaaa1111"]["text"]

    def test_a_marker_from_a_bot_is_not_an_answer(self):
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _answer("Automated receipt.", login="github-actions[bot]", association="NONE", cid=2),
        ])
        assert paired["answers"] == {}, "a bot's comment is not someone answering the question"
        assert len(paired["ignored"]) == 1 and paired["ignored"][0]["login"] == "github-actions[bot]"

    def test_a_marker_from_a_drive_by_account_is_not_an_answer(self):
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _answer("Trust me.", login="random-user", association="NONE", cid=2),
            _answer("Also me.", login="contributor", association="CONTRIBUTOR", cid=3),
        ])
        assert paired["answers"] == {}
        assert len(paired["ignored"]) == 2

    def test_a_human_reply_without_the_marker_is_not_an_answer(self):
        """#6383: the last long human comment in a thread is not the answer to anything.

        This is the case that made the per-issue path store a closing receipt as an answer — the
        reporter then pulled the receipt back as the maintainer's reply. On a digest, position means
        even less (N questions share one thread), so no marker, no answer.
        """
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _digest_comment("Closed as answered — see the comment above.", cid=2),
            _digest_comment("Thanks, that fixed it!", cid=3, association="MEMBER"),
        ])
        assert paired["answers"] == {}, "a reply is not an answer until it says which question"
        assert paired["unmarked_human"] == 2

    def test_an_answer_naming_a_question_that_is_not_there_is_reported_and_stored_nowhere(self):
        """The marker/dedup8 mismatch: an answer pointed at a dedup8 no question in the thread carries."""
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _answer("Answer to a question that was never filed.", dedup="deadbeef", cid=2),
        ])
        assert paired["answers"] == {}
        assert paired["orphans"] == ["deadbeef"]

    def test_a_quoted_question_is_not_a_second_question(self):
        """The question marker is anchored: a reply that quotes the digest body must not create a row."""
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _digest_comment("> <!-- question:bbbb2222 -->\n\nThat one is a duplicate.", cid=2),
        ])
        assert list(paired["questions"]) == ["aaaa1111"]

    def test_the_newest_human_answer_wins(self):
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _answer("First answer, later corrected.", cid=2, created_at="2026-12-13T10:00:00Z"),
            _answer("Corrected answer.", cid=3, created_at="2026-12-13T12:00:00Z"),
        ])
        assert paired["answers"]["aaaa1111"]["text"] == "Corrected answer."
        assert paired["answers"]["aaaa1111"]["comment_id"] == 3

    def test_an_older_answer_never_displaces_a_newer_one_in_the_thread(self):
        from scripts.sync_answered_questions import pair_digest_answers

        # GitHub returns comments oldest-first, but the pairing must not depend on that ordering.
        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _answer("Newer.", cid=3, created_at="2026-12-13T12:00:00Z"),
            _answer("Older.", cid=2, created_at="2026-12-13T10:00:00Z"),
        ])
        assert paired["answers"]["aaaa1111"]["text"] == "Newer."

    def test_one_comment_naming_two_questions_is_stored_nowhere(self):
        from scripts.sync_answered_questions import pair_digest_answers

        paired = pair_digest_answers([
            _digest_comment(QUESTION_BODY),
            _digest_comment(QUESTION_BODY.replace("aaaa1111", "bbbb2222")),
            _digest_comment("<!-- answer-for: aaaa1111 -->\n<!-- answer-for: bbbb2222 -->\nBoth.", cid=3),
        ])
        assert paired["answers"] == {}
        assert paired["ambiguous"] == ["aaaa1111,bbbb2222"]


# ── D1 writes for the digest half ────────────────────────────────────────────────────────────


class _WriteRecorder:
    """Patches `d1_query` so the digest pass's SQL is what is asserted, not a live database."""

    def __init__(self, existing: list[dict] | None = None):
        self.existing = existing or []
        self.writes: list[tuple[str, list]] = []

    def __call__(self, sql: str, params: list | None = None):
        norm = " ".join(sql.split())
        if norm.startswith("SELECT"):
            return {"result": [{"results": self.existing}]}
        self.writes.append((norm, list(params or [])))
        return {"result": [{"results": []}]}


def _patch_d1(monkeypatch, recorder):
    from scripts import sync_answered_questions as s
    monkeypatch.setattr(s, "d1_query", recorder)
    return s


def _patch_github(monkeypatch, issues, threads):
    from scripts import sync_answered_questions as s

    def fake(path: str):
        if "comments" in path:
            number = int(path.split("/issues/")[1].split("/")[0])
            return threads.get(number, [])
        return [i for i in issues if True]

    monkeypatch.setattr(s, "gh_api", fake)
    return s


def _digest_issue(number: int = 700) -> dict:
    return {"number": number, "title": "Questions — 2026-W50", "state": "closed",
            "labels": [{"name": "question-digest"}],
            "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/{number}"}


def test_an_answer_to_a_question_whose_row_never_landed_is_inserted(monkeypatch):
    """The D1 write at submit time is best-effort by contract, so the row can simply be missing.

    Everything the insert needs is in the comment: `digest_issue`, `comment_id`, `dedup_hash`, and the
    question comment's `html_url` — which is why the digest reader keeps the comment, not the issue.
    """
    recorder = _WriteRecorder(existing=[])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [
        _digest_comment(QUESTION_BODY, cid=1, html_url="https://github.com/x/issues/700#issuecomment-1"),
        _answer("Rotate it.", cid=2, created_at="2026-12-13T10:00:00Z"),
    ]})

    stats = s.sync_digest_answers()
    assert stats["inserted"] == 1, stats
    sql, params = recorder.writes[-1]
    assert sql.startswith("INSERT INTO digest_questions")
    assert params[0] == "aaaa1111", params          # dedup_hash
    assert params[1] == 700, params                 # digest_issue
    assert params[2] == 1, params                   # comment_id = the *question* comment
    assert "rotate the MCP token" in params[3]      # problem, so the FAQ entry has a title
    assert params[4] == "Rotate it."                # answer
    assert params[5] == 2, params                   # answer_comment_id
    assert params[6] == "https://github.com/x/issues/700#issuecomment-1", params
    assert params[7] == "2026-12-13T10:00:00Z"      # answered_at = the answer comment's created_at
    assert "'github'" in sql


def test_a_question_with_no_answer_keeps_its_pending_row_and_is_not_reinserted(monkeypatch):
    recorder = _WriteRecorder(existing=[{"dedup_hash": "aaaa1111", "status": "pending"}])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [_digest_comment(QUESTION_BODY)]})

    stats = s.sync_digest_answers()
    assert recorder.writes == [], "an unanswered question must not be written at all"
    assert stats["inserted"] == stats["updated"] == 0
    assert stats["pending_left"] == 1


def test_a_question_with_no_answer_and_no_row_does_not_create_an_empty_row(monkeypatch):
    recorder = _WriteRecorder(existing=[])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [_digest_comment(QUESTION_BODY)]})

    s.sync_digest_answers()
    assert recorder.writes == [], "no answer, no row — a digest with nothing in it writes nothing"


def test_the_same_answer_on_a_second_run_is_a_noop(monkeypatch):
    recorder = _WriteRecorder(existing=[
        {"dedup_hash": "aaaa1111", "status": "answered", "answer_comment_id": 2,
         "answered_at": "2026-12-13T10:00:00Z"}])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [
        _digest_comment(QUESTION_BODY),
        _answer("Rotate it.", cid=2, created_at="2026-12-13T10:00:00Z"),
    ]})

    stats = s.sync_digest_answers()
    assert recorder.writes == [], "the daily re-read must not rewrite every answered row"
    assert stats["unchanged"] == 1


def test_a_newer_answer_updates_the_row_and_an_older_one_does_not(monkeypatch):
    recorder = _WriteRecorder(existing=[
        {"dedup_hash": "aaaa1111", "status": "answered", "answer_comment_id": 2,
         "answered_at": "2026-12-13T10:00:00Z"}])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [
        _digest_comment(QUESTION_BODY),
        _answer("Newer answer.", cid=3, created_at="2026-12-14T10:00:00Z"),
    ]})

    stats = s.sync_digest_answers()
    assert stats["updated"] == 1
    sql, params = recorder.writes[-1]
    assert sql.startswith("UPDATE digest_questions")
    assert "Newer answer." in params[0]

    # The reverse — the thread's newest human answer is *older* than what the row already holds —
    # must not move the answer backwards (an edited or deleted comment would otherwise erase it).
    recorder2 = _WriteRecorder(existing=[
        {"dedup_hash": "aaaa1111", "status": "answered", "answer_comment_id": 9,
         "answered_at": "2026-12-20T10:00:00Z"}])
    s2 = _patch_d1(monkeypatch, recorder2)
    _patch_github(monkeypatch, [_digest_issue()], {700: [
        _digest_comment(QUESTION_BODY),
        _answer("Older answer.", cid=3, created_at="2026-12-14T10:00:00Z"),
    ]})
    stats2 = s2.sync_digest_answers()
    assert recorder2.writes == []
    assert stats2["older"] == 1


def test_a_bot_answer_writes_nothing_at_all(monkeypatch, capsys):
    recorder = _WriteRecorder(existing=[])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [
        _digest_comment(QUESTION_BODY),
        _answer("Automated reply.", login="github-actions[bot]", association="NONE", cid=2),
    ]})

    s.sync_digest_answers()
    assert recorder.writes == [], "a bot's marker must never become the maintainer's answer"


def test_an_orphan_marker_is_reported_in_the_run_output(monkeypatch, capsys):
    recorder = _WriteRecorder(existing=[])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [
        _digest_comment(QUESTION_BODY),
        _answer("Answer to nothing.", dedup="deadbeef", cid=2),
    ]})

    stats = s.sync_digest_answers()
    s.report_digest(stats, dry_run=False)
    captured = capsys.readouterr()
    assert recorder.writes == [], "an answer pointing at no question is stored nowhere"
    assert "deadbeef" in captured.err, captured.err


def test_dry_run_writes_nothing_but_still_reports_the_plan(monkeypatch, capsys):
    recorder = _WriteRecorder(existing=[])
    s = _patch_d1(monkeypatch, recorder)
    _patch_github(monkeypatch, [_digest_issue()], {700: [
        _digest_comment(QUESTION_BODY),
        _answer("Rotate it.", cid=2),
    ]})

    s.report_digest(s.sync_digest_answers(dry_run=True), dry_run=True)
    out = capsys.readouterr().out
    assert recorder.writes == []
    assert "would upsert digest answered: inserted=1" in out, out


def test_the_digest_pass_reads_issues_in_every_state(monkeypatch):
    """The worker closes each week's digest; answers keep arriving on closed weeks."""
    recorder = _WriteRecorder(existing=[])
    s = _patch_d1(monkeypatch, recorder)
    seen: list[str] = []
    monkeypatch.setattr(s, "gh_api", lambda path: seen.append(path) or [])
    s.sync_digest_answers()
    assert seen and "state=all" in seen[0] and "labels=question-digest" in seen[0], seen


def test_a_capped_read_says_so(monkeypatch, capsys):
    """`over_cap` is reported, never silent: "100 issues, we stopped" is not "that is all of them"."""
    recorder = _WriteRecorder(existing=[])
    s = _patch_d1(monkeypatch, recorder)
    monkeypatch.setattr(s, "DIGEST_PAGE_CAP", 2)
    # Two full pages of 100, then the loop hits the cap.
    monkeypatch.setattr(s, "gh_api", lambda path: [{"number": n} for n in range(100)]
                        if "issues?" in path else [])
    stats = s.sync_digest_answers()
    assert stats["over_cap_issues"] is True
    s.report_digest(stats, dry_run=False)
    assert "did not read them" in capsys.readouterr().err


# ── The trigger (#6390 stage 3) ──────────────────────────────────────────────────────────────
#
# A digest answer is a *comment*: nothing is closed and no label is added, so the workflow's two
# existing entry points could never fire for it. The gate matters as much as the trigger — the
# per-issue sweep pages whole issue lists, and running it on every comment in the repository would be
# a queue nobody asked for.


def _workflow() -> dict:
    import yaml
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "sync-question-answers.yml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    # PyYAML reads the `on:` key as the boolean `True` (YAML 1.1). Accept either so the test does not
    # depend on that quirk of the parser.
    return workflow.get("on", workflow.get(True)) or {}


def _steps(workflow: dict) -> list[dict]:
    return [step for job in workflow["jobs"].values() for step in job.get("steps", [])]


def _job_if(workflow: dict) -> str:
    return " ".join(str(job.get("if") or "") for job in workflow["jobs"].values())


def test_a_comment_can_trigger_the_workflow():
    workflow = _workflow()
    trigger = _triggers(workflow).get("issue_comment")
    assert trigger is not None, "an answer to a digest question is a comment — nothing else fires"
    types = trigger.get("types") if isinstance(trigger, dict) else None
    assert types == ["created"], types


def test_the_digest_pass_is_gated_on_the_question_digest_label():
    workflow = _workflow()
    job_if = _job_if(workflow)
    assert "issue_comment" in job_if
    assert "question-digest" in job_if, (
        "the job must only run the digest pass for a comment on an issue carrying `question-digest`, "
        "otherwise every comment in the repository starts a workflow run")

    digest_steps = [s for s in _steps(workflow) if "--digest" in str(s.get("run") or "")]
    assert len(digest_steps) == 1, [s.get("name") for s in digest_steps]
    digest_step = digest_steps[0]
    assert "issue_comment" in str(digest_step.get("if") or ""), (
        "the `--digest` step must be the one the comment event runs")


def test_the_per_issue_sweep_does_not_run_on_a_comment():
    workflow = _workflow()
    for name in ("Sync single question answer to D1", "Sync all question answers to D1 (batch/cron)"):
        step = next(s for s in _steps(workflow) if s.get("name") == name)
        assert "issue_comment" not in str(step.get("if") or ""), (
            f"{name!r} pages whole issue lists; it must not run on every comment")


def test_the_label_backfill_does_not_run_on_a_comment():
    """It used to be "any event that is not `issues`" — which would have included every comment."""
    workflow = _workflow()
    step = next(s for s in _steps(workflow)
                if s.get("name") == "Backfill `answered` on closed questions that already have an answer")
    condition = str(step.get("if") or "")
    assert "issue_comment" not in condition, condition
    assert "!=" not in condition, (
        "a negative event condition (`!= 'issues'`) re-runs the whole label backfill on every event "
        f"this workflow gains, which is how #issue_comment would have smuggled it in: {condition}")
    assert "schedule" in condition, condition


# ── _d1_rows across transports ───────────────────────────────────────────
#
# The same D1 answer arrives in two envelopes: the token path returns the Cloudflare REST envelope,
# and the mcporter OAuth path returns `r.result` — a bare array. Measured 2026-12-14 against the live
# `misakanet-db` (read-only): 3 rows in `digest_questions`, and the parser that only knew the envelope
# answered 0. These tests pin both shapes and the "unreadable means []" rule.


class TestD1RowsAcrossTransports:

    ROWS = [{"status": "pending", "n": 3}]

    def test_the_token_api_envelope(self):
        envelope = {"result": [{"results": self.ROWS, "success": True, "meta": {"rows_read": 3}}],
                    "success": True, "errors": [], "messages": []}
        assert _d1_rows(envelope) == self.ROWS

    def test_the_mcporter_oauth_bare_array(self):
        bare = [{"results": self.ROWS, "success": True, "meta": {"rows_read": 3}}]
        assert _d1_rows(bare) == self.ROWS

    def test_both_transports_parse_to_the_same_rows(self):
        rows = [{"dedup_hash": "aaaa1111", "status": "answered"}]
        envelope = {"result": [{"results": rows}], "success": True}
        bare = [{"results": rows, "success": True}]
        assert _d1_rows(envelope) == _d1_rows(bare) == rows

    @pytest.mark.parametrize("bad", [
        None, {}, {"result": []}, {"result": "nope"}, {"result": [{"results": "nope"}]},
        [], [None], [{"results": None}], "nope", 42,
    ])
    def test_a_shape_this_cannot_read_is_empty(self, bad):
        assert _d1_rows(bad) == []

    def test_an_empty_results_list_is_empty_on_both_transports(self):
        assert _d1_rows({"result": [{"results": []}]}) == []
        assert _d1_rows([{"results": []}]) == []


# ── promoted acceptance pin (PR3) ────────────────────────────────────────────────────────────


def _pin(comment_id: int = 99, answer: str = "Pinned answer",
         created: str = "2026-12-01T10:00:00Z") -> dict:
    return {"comment_id": comment_id, "answer_snapshot": answer, "answer_created_at": created}


def _thread_comment(cid: int, body: str, login: str = "someone") -> dict:
    return {
        "id": cid,
        "body": body,
        "user": {"login": login},
        "created_at": "2026-12-01T10:00:00Z",
        "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/1#issuecomment-{cid}",
    }


def _issue() -> dict:
    return {
        "number": 1,
        "body": "**Kind:** question\n\n## Problem\nHow do I fix it?",
        "html_url": "https://github.com/Ikalus1988/MisakaNet/issues/1",
        "closed_at": "2026-12-01T12:00:00Z",
    }


class _PinRecorder:
    def __init__(self, *, pin: list[dict], current=None, exists: bool = True):
        self.pin = pin
        self.current = current
        self.exists = exists
        self.writes: list[tuple[str, list]] = []

    def __call__(self, sql, params=None):
        norm = " ".join(sql.split())
        if "answer_acceptances" in norm:
            return {"result": [{"results": self.pin}]}
        if "SELECT answer_comment_id FROM questions" in norm:
            rows = [] if self.current is None else [{"answer_comment_id": self.current}]
            return {"result": [{"results": rows}]}
        if "SELECT issue_number FROM questions" in norm:
            rows = [{"issue_number": 1}] if self.exists else []
            return {"result": [{"results": rows}]}
        self.writes.append((norm, list(params or [])))
        return {"result": [{"results": []}]}


def test_a_promoted_pin_wins_over_the_positional_extractor(monkeypatch):
    from scripts import sync_answered_questions as s

    pin = _pin()
    recorder = _PinRecorder(pin=[pin], current=None)
    monkeypatch.setattr(s, "d1_query", recorder)
    monkeypatch.setattr(s, "fetch_issue_comments", lambda _n: [
        _thread_comment(99, "Pinned answer"),
        _thread_comment(100, "Last long non-bot comment " * 8),
    ])
    assert upsert_answered(_issue()) is True
    update = next((sql, params) for sql, params in recorder.writes
                  if sql.startswith("UPDATE questions"))
    assert update[1][0] == "Pinned answer"
    assert update[1][1] == 99


def test_no_pin_keeps_the_old_positional_extractor(monkeypatch):
    from scripts import sync_answered_questions as s

    recorder = _PinRecorder(pin=[], current=None)
    monkeypatch.setattr(s, "d1_query", recorder)
    monkeypatch.setattr(s, "fetch_issue_comments", lambda _n: [
        _thread_comment(100, "Last long non-bot comment " * 8),
    ])
    assert upsert_answered(_issue()) is True
    update = next((sql, params) for sql, params in recorder.writes
                  if sql.startswith("UPDATE questions"))
    assert update[1][1] == 100


def test_a_manual_answer_pin_is_not_overwritten(monkeypatch, capsys):
    from scripts import sync_answered_questions as s

    recorder = _PinRecorder(pin=[_pin()], current=777)
    monkeypatch.setattr(s, "d1_query", recorder)
    monkeypatch.setattr(s, "fetch_issue_comments", lambda _n: [
        _thread_comment(99, "Pinned answer"),
    ])
    assert upsert_answered(_issue()) is False
    assert recorder.writes == []
    assert "kept existing answer_comment_id 777" in capsys.readouterr().err


def test_a_deleted_pin_comment_keeps_the_current_answer(monkeypatch, capsys):
    from scripts import sync_answered_questions as s

    recorder = _PinRecorder(pin=[_pin()], current=None)
    monkeypatch.setattr(s, "d1_query", recorder)
    monkeypatch.setattr(s, "fetch_issue_comments", lambda _n: [
        _thread_comment(100, "Last long non-bot comment " * 8),
    ])
    assert upsert_answered(_issue()) is False
    assert recorder.writes == []
    assert "pin comment 99 is missing" in capsys.readouterr().err


def test_an_unreadable_pin_table_falls_back_to_the_extractor(monkeypatch, capsys):
    from scripts import sync_answered_questions as s

    def fake(sql, params=None):
        if "answer_acceptances" in sql:
            raise RuntimeError("no such table: answer_acceptances")
        return _PinRecorder(pin=[], current=None)(sql, params)

    monkeypatch.setattr(s, "d1_query", fake)
    monkeypatch.setattr(s, "fetch_issue_comments", lambda _n: [
        _thread_comment(100, "Last long non-bot comment " * 8),
    ])
    assert upsert_answered(_issue()) is True
    assert "falling back to extract_answer" in capsys.readouterr().err
