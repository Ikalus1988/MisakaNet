#!/usr/bin/env python3
"""The independent population check must fail closed in every direction.

Four outcomes are tested against fake HTTP responses — never the network — because the one thing a
*check* may not do is turn "I could not tell" into "consistent":

* equal numbers → 0, one line naming all three;
* a different number → 1, with both sides printed;
* no token → 2 (nothing was checked);
* a D1 refusal → non-zero, carrying Cloudflare's own `code` (HTTP 400 + `code: 7500` is a quota
  refusal, not a malformed request — see `intake_pipeline._d1_query`).
"""
from __future__ import annotations

import importlib.util
import io
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "verify_question_population", REPO / "scripts" / "ci" / "verify_question_population.py")
vqp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vqp)


class _Resp:
    def __init__(self, payload):
        self._body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def _fake_d1(aggregate: int, grouped_pending: int, seen: list | None = None,
             digest_pending: int = 0, digest_answered: int = 0,
             answered_hashes: list[str] | None = None, digest_error: bool = False):
    """A `urlopen` stand-in that answers by the SQL it is given.

    The two tables are answered **separately**: a stub that returned the same aggregate for both
    would pass while the digest half was never read.
    """

    def opener(req, timeout=None):
        sql = json.loads(req.data.decode())["sql"]
        if seen is not None:
            seen.append({"url": req.full_url, "sql": sql})
        if "digest_questions" in sql:
            if digest_error:
                return _Resp({"success": False, "errors": [{"code": 7500, "message": "no such table"}]})
            if "GROUP BY" in sql:
                return _Resp({"success": True, "errors": [], "result": [{
                    "success": True,
                    "results": [{"status": "answered", "n": digest_answered},
                                {"status": "pending", "n": digest_pending}]}]})
            rows = [{"dedup_hash": h} for h in (answered_hashes or [])]
            return _Resp({"success": True, "errors": [], "result": [{
                "success": True, "results": rows}]})
        if "GROUP BY" in sql:
            return _Resp({"success": True, "errors": [], "result": [{
                "success": True,
                "results": [{"status": "answered", "n": 10},
                            {"status": "pending", "n": grouped_pending}]}]})
        return _Resp({"success": True, "errors": [], "result": [{
            "success": True, "results": [{"n": aggregate}]}]})

    return opener


def _fake_github(digests: dict[int, list[dict]], seen: list | None = None):
    """`urlopen` stand-in for the GitHub half: `/issues?labels=question-digest` + comments.

    Meanwhile D1 keeps answering through `_fake_d1`; `_both` below routes by host, because the check
    reads both and a test that stubs only one of them is testing a check that was never run.
    """
    import re as _re

    def opener(req, timeout=None):
        href = req.full_url
        if seen is not None:
            seen.append({"url": href})
        if "/issues?" in href:
            return _Resp([{"number": n} for n in digests])
        m = _re.search(r"/issues/(\d+)/comments", href)
        if m:
            return _Resp(digests.get(int(m.group(1)), []))
        raise AssertionError(f"unexpected GitHub call: {href}")

    return opener


def _both(*openers):
    def opener(req, timeout=None):
        host = req.full_url
        for fn, prefix in openers:
            if host.startswith(prefix):
                return fn(req, timeout=timeout)
        raise AssertionError(f"unexpected call: {host}")

    return opener


def _human(body: str, login: str = "Ikalus1988", association: str = "OWNER",
           cid: int = 1, created_at: str = "2026-12-13T00:00:00Z") -> dict:
    return {"body": body, "user": {"login": login}, "author_association": association,
            "id": cid, "created_at": created_at}


@pytest.fixture(autouse=True)
def _token(monkeypatch):
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-token")
    # Hermetic on purpose: a machine with GH_TOKEN in its environment must not turn the default
    # (non-`--digest-github`) path into a GitHub read, which is what this fixture guarantees.
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)


def test_agreement_passes_and_prints_three_numbers(monkeypatch, capsys):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 501))
    assert vqp.main(["--expected", "501"]) == 0
    out = capsys.readouterr().out
    assert "PASS" in out
    pass_line = next(line for line in out.splitlines() if line.startswith("PASS"))
    assert pass_line.count("501") == 3, pass_line


def test_a_different_number_fails_with_both_sides(monkeypatch, capsys):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 501))
    assert vqp.main(["--expected", "499"]) == 1
    err = capsys.readouterr().err
    assert "MISMATCH" in err
    assert "501" in err and "499" in err, err


def test_the_two_aggregates_must_agree_too(monkeypatch, capsys):
    # The job's own number matches the COUNT(*), but the GROUP BY disagrees — that is a bug in one
    # of the two statements, and this check exists exactly to notice it instead of picking a winner.
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 500))
    assert vqp.main(["--expected", "501"]) == 1
    err = capsys.readouterr().err
    assert "501" in err and "500" in err, err


def test_no_token_is_not_a_pass(monkeypatch, capsys):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)

    def boom(*_a, **_k):
        raise AssertionError("a missing token must not reach the network")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    assert vqp.main(["--expected", "501"]) == 2
    err = capsys.readouterr().err
    assert "NOT CHECKED" in err


def test_a_d1_refusal_carries_the_cloudflare_code(monkeypatch, capsys):
    body = json.dumps({"success": False, "errors": [
        {"code": 7500, "message": "daily read quota exceeded"}]}).encode()

    def refuse(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(body))

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    rc = vqp.main(["--expected", "501"])
    assert rc != 0 and rc != 1
    err = capsys.readouterr().err
    assert "7500" in err and "quota" in err, err


def test_the_read_does_not_go_through_the_shared_query_function(monkeypatch):
    """The whole point: its own POST to the D1 HTTP API, not `intake_pipeline._d1_query`."""
    seen: list = []
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 501, seen))
    assert vqp.main(["--expected", "501"]) == 0
    # Three now: the `questions` aggregate, its GROUP BY, and the `digest_questions` count (#6390
    # stage 3). Deliberately asserted as a number so that a *fourth* read is a decision, not a drift.
    assert len(seen) == 3, [c["sql"] for c in seen]
    for call in seen:
        assert call["url"].startswith("https://api.cloudflare.com/client/v4/accounts/")
        assert "/d1/database/" in call["url"] and call["url"].endswith("/query")
    assert any("COUNT(*)" in c["sql"] for c in seen)
    assert any("GROUP BY status" in c["sql"] for c in seen)
    assert any("FROM digest_questions" in c["sql"] for c in seen)


# ── The second table (#6390 stage 3) ──────────────────────────────────────────────────────────


def test_both_answered_tables_are_counted(monkeypatch, capsys):
    """A question on a digest is pending work too, and the old script could not see it.

    The headline `--expected` number stays the `questions` table (that is what the autopilot
    publishes), so the digest half is printed as its own line rather than folded into a number the
    job never published.
    """
    monkeypatch.setattr(urllib.request, "urlopen",
                        _fake_d1(501, 501, digest_pending=7, digest_answered=3))
    assert vqp.main(["--expected", "501"]) == 0
    out = capsys.readouterr().out
    assert "digest_questions: pending=7 answered=3" in out, out
    assert "questions` table only" in out, out


def test_a_broken_digest_read_is_not_a_pass(monkeypatch, capsys):
    monkeypatch.setattr(urllib.request, "urlopen", _fake_d1(501, 501, digest_error=True))
    assert vqp.main(["--expected", "501"]) == 3
    err = capsys.readouterr().err
    assert "NOT CHECKED" in err and "7500" in err, err


def test_digest_github_check_without_a_token_is_not_a_pass(monkeypatch, capsys):
    def boom(*_a, **_k):
        raise AssertionError("no token must not reach GitHub")

    monkeypatch.setattr(urllib.request, "urlopen", _both(
        (_fake_d1(501, 501), "https://api.cloudflare.com"), (boom, "https://api.github.com")))
    assert vqp.main(["--expected", "501", "--digest-github"]) == 2
    err = capsys.readouterr().err
    assert "NOT CHECKED" in err and "GH_TOKEN" in err, err


def test_an_answer_in_github_with_no_answered_row_fails(monkeypatch, capsys):
    """The whole point of the cross-check: the answer exists, and nothing the reporter reads does."""
    monkeypatch.setenv("GH_TOKEN", "gh-test")
    monkeypatch.setattr(urllib.request, "urlopen", _both(
        (_fake_d1(501, 501, digest_pending=1, digest_answered=0, answered_hashes=[]),
         "https://api.cloudflare.com"),
        (_fake_github({700: [
            {"body": "<!-- question:aaaa1111 -->\n\n**Kind:** question\n\n## Problem\nq",
             "user": {"login": "someone"}, "author_association": "NONE", "id": 1},
            _human("<!-- answer-for: aaaa1111 -->\nDo the thing.", cid=2),
        ]}), "https://api.github.com"),
    ))
    assert vqp.main(["--expected", "501", "--digest-github"]) == 1
    err = capsys.readouterr().err
    assert "aaaa1111" in err, err
    assert "MISMATCH" in err, err


def test_the_two_stores_agreeing_passes(monkeypatch, capsys):
    monkeypatch.setenv("GH_TOKEN", "gh-test")
    monkeypatch.setattr(urllib.request, "urlopen", _both(
        (_fake_d1(501, 501, digest_pending=0, digest_answered=1, answered_hashes=["aaaa1111"]),
         "https://api.cloudflare.com"),
        (_fake_github({700: [_human("<!-- answer-for: aaaa1111 -->\nDo the thing.", cid=2)]}),
         "https://api.github.com"),
    ))
    assert vqp.main(["--expected", "501", "--digest-github"]) == 0
    assert "PASS digest answers: GitHub=1 == answered rows=1" in capsys.readouterr().out


def test_a_question_comments_instruction_footer_is_not_an_answer(monkeypatch, capsys):
    """The digest question comment embeds the reply template in its footer.

    Its body starts with `<!-- question: aaaa1111 -->` and ends with
    `_To answer: reply with `<!-- answer-for: aaaa1111 -->` as the first line…_`.
    The question itself is posted by a human (OWNER), so scanning every human comment for the
    answer marker counted all 16 unanswered questions in #6668 as answered and turned the daily
    Question Autopilot verification red for two days (2026-12-15/16).
    """
    monkeypatch.setenv("GH_TOKEN", "gh-test")
    question_body = (
        "<!-- question:aaaa1111 -->\n\n**Kind:** question\n\n## Problem\nq\n\n---\n"
        "_To answer: reply with `<!-- answer-for: aaaa1111 -->` as the first line, then your answer._"
    )
    monkeypatch.setattr(urllib.request, "urlopen", _both(
        (_fake_d1(501, 501, digest_pending=1, digest_answered=0, answered_hashes=[]),
         "https://api.cloudflare.com"),
        (_fake_github({700: [_human(question_body, cid=1)]}), "https://api.github.com"),
    ))
    assert vqp.main(["--expected", "501", "--digest-github"]) == 0
    out = capsys.readouterr().out
    assert "PASS digest answers: GitHub=0 == answered rows=0" in out, out


def test_a_bots_answer_marker_is_not_an_answer_in_github_either(monkeypatch, capsys):
    """Otherwise the closure receipt (`github-actions[bot]`, `<!-- answer-for: … -->` quoted from the
    digest body) would report a permanent, permanent-looking mismatch."""
    monkeypatch.setenv("GH_TOKEN", "gh-test")
    monkeypatch.setattr(urllib.request, "urlopen", _both(
        (_fake_d1(501, 501, digest_answered=0, answered_hashes=[]), "https://api.cloudflare.com"),
        (_fake_github({700: [
            {"body": "<!-- answer-for: aaaa1111 -->\nreceipt", "user": {"login": "github-actions[bot]"},
             "author_association": "NONE", "id": 3},
            _human("A human reply with no marker at all.", association="MEMBER", cid=4),
        ]}), "https://api.github.com"),
    ))
    assert vqp.main(["--expected", "501", "--digest-github"]) == 0
    out = capsys.readouterr().out
    assert "PASS digest answers: GitHub=0 == answered rows=0" in out, out
