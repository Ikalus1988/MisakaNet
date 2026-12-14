#!/usr/bin/env python3
"""Quarantine policy for #6686 B: scoring, hard rejects, SSRF, and the missing-table preflight.

None of these tests reads D1 or GitHub. That is the point of keeping the policy pure: the score and
the SSRF decisions are where a quiet wrong answer would hide, and a fixture can be made to disagree
with them without a network.
"""
from __future__ import annotations

import re
import urllib.error

import pytest

from scripts import auto_accept_answers as accept

BODY = """\
Reproduced on Python 3.12. The failure is deterministic and the full log is attached below.

Steps to reproduce:
1. install the package
2. run the failing command

Expected: the command succeeds.
Version: 3.12.
Evidence: https://example.com/issue/log
"""


def comment(comment_id: int, login: str, body: str, created: str, *,
            association: str = "NONE", user_id: int | None = None,
            user_type: str = "User") -> dict:
    return {
        "id": comment_id,
        "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/1#issuecomment-{comment_id}",
        "body": body,
        "created_at": created,
        "author_association": association,
        "user": {"id": user_id or comment_id + 1000, "login": login, "type": user_type},
    }


def issue(number: int = 1, *, labels=("question",), body: str = "**Kind:** question") -> dict:
    return {
        "number": number,
        "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/{number}",
        "body": body,
        "labels": [{"name": name} for name in labels],
    }


def answer() -> dict:
    return comment(100, "reporter", BODY, "2026-12-01T10:00:00Z")


def test_trusted_association_is_two_points():
    result = accept.confirmation_points(
        answer=answer(),
        comments=[comment(1, "maintainer", "works for me", "2026-12-01T11:00:00Z",
                          association="MEMBER")],
        trusted_logins=set(),
    )
    assert result["confirmation_points"] == 2
    assert result["confirmations"][0]["points"] == 2


def test_two_independent_established_none_accounts_are_enough():
    result = accept.confirmation_points(
        answer=answer(),
        comments=[
            comment(1, "alice", "same here", "2026-12-01T11:00:00Z"),
            comment(2, "bob", "confirmed", "2026-12-01T11:10:00Z"),
        ],
        trusted_logins=set(),
        account_ages={"alice": 45, "bob": 90},
    )
    assert result["confirmation_points"] == 2


def test_new_bot_author_and_receipts_are_zero():
    result = accept.confirmation_points(
        answer=answer(),
        comments=[
            comment(1, "newbie", "works for me", "2026-12-01T11:00:00Z"),
            comment(2, "ci[bot]", "works for me", "2026-12-01T11:01:00Z", user_type="Bot"),
            comment(3, "reporter", "works for me", "2026-12-01T11:02:00Z"),
            comment(4, "ci[bot]", "works for me", "2026-12-01T11:03:00Z",
                    association="MEMBER", user_type="Bot"),
            # The issue author is allowed to confirm (owner decision 2); only the answer author is
            # excluded. This comment's account is old enough for one point.
            comment(5, "issue-author", "works for me", "2026-12-01T11:04:00Z"),
        ],
        trusted_logins=set(),
        account_ages={"newbie": 3, "issue-author": 31},
    )
    assert result["confirmation_points"] == 1
    assert [row["login"] for row in result["confirmations"]] == ["issue-author"]


def test_automated_receipts_and_comments_before_the_answer_are_not_confirmations():
    result = accept.confirmation_points(
        answer=answer(),
        comments=[
            comment(1, "early", "works for me", "2026-12-01T09:00:00Z"),
            comment(2, "receipt", "works for me\n<!-- misakanet-question-autopilot -->",
                    "2026-12-01T11:00:00Z"),
            comment(3, "after", "works for me", "2026-12-01T12:00:00Z"),
        ],
        trusted_logins=set(),
        account_ages={"early": 90, "receipt": 90, "after": 90},
    )
    assert [row["login"] for row in result["confirmations"]] == ["after"]
    assert result["confirmation_points"] == 1


def test_the_same_account_counts_once_even_with_two_comments():
    result = accept.confirmation_points(
        answer=answer(),
        comments=[
            comment(1, "alice", "works for me", "2026-12-01T11:00:00Z"),
            comment(2, "alice", "confirmed", "2026-12-01T11:01:00Z"),
        ],
        trusted_logins=set(),
        account_ages={"alice": 45},
    )
    assert result["confirmation_points"] == 1


def test_cluster_authors_add_one_each_but_never_more_than_two():
    result = accept.confirmation_points(
        answer=answer(),
        comments=[comment(1, "maintainer", "verified", "2026-12-01T11:00:00Z",
                          association="OWNER")],
        trusted_logins=set(),
        cluster_authors=[
            {"user": {"id": 7, "login": "a"}},
            {"user": {"id": 8, "login": "b"}},
            {"user": {"id": 9, "login": "c"}},
        ],
    )
    assert result["confirmation_points"] == 4
    assert len(result["cluster_authors"]) == 2


def test_negative_comment_is_not_a_confirmation():
    result = accept.confirmation_points(
        answer=answer(),
        comments=[comment(1, "alice", "confirmed, but it still broken", "2026-12-01T11:00:00Z")],
        trusted_logins=set(),
        account_ages={"alice": 45},
    )
    assert result["confirmation_points"] == 0
    assert len(result["negative_reports"]) == 1


@pytest.mark.parametrize("text", [
    "ghp_" + "a" * 24,
    ("-----BEGIN " + "PRIVATE KEY-----"),
    "password: hunter2hunter2",
    "rm -rf /",
    "DROP TABLE questions;",
    "terraform destroy",
    "kubectl delete namespace production",
])
def test_hard_rejects_secrets_and_destructive_commands(text):
    assert accept.hard_reject(text)


def test_hard_reject_does_not_fire_on_an_ordinary_answer():
    assert accept.hard_reject(BODY) is None


def test_structure_requires_all_five_fields():
    complete = accept.structural_completeness(BODY)
    assert all(complete.values())

    missing = accept.structural_completeness("It works. Thanks!")
    assert not all(missing.values())


def test_no_evidence_and_no_reproduction_is_a_hard_reject():
    candidate = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "reporter", "Have you tried restarting it? " * 10,
                       "2026-12-01T10:00:00Z"),
        comments=[],
    )
    assert candidate["action"] == "hard_reject"
    assert candidate["reason"] == "no_evidence_and_not_reproducible"


def test_a_short_comment_is_ignored_before_it_can_quarantine():
    candidate = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "reporter", "Thanks, that fixed it.", "2026-12-01T10:00:00Z"),
        comments=[],
    )
    assert candidate["action"] == "ignore"
    assert candidate["reason"] == "too_short_for_answer"


def test_bot_authors_and_digest_threads_are_ignored():
    bot = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "ci[bot]", BODY, "2026-12-01T10:00:00Z", user_type="Bot"),
        comments=[],
    )
    assert bot["action"] == "ignore"
    digest = accept.build_candidate(
        issue=issue(labels=("question-digest",), body="**Kind:** question"),
        answer=comment(100, "reporter", BODY, "2026-12-01T10:00:00Z"),
        comments=[],
    )
    assert digest["action"] == "ignore"


def test_accepted_none_answer_quarantines_with_72h_and_a_score():
    reply = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "reporter", BODY, "2026-12-01T10:00:00Z"),
        comments=[
            comment(1, "alice", "same here", "2026-12-01T11:00:00Z"),
            comment(2, "bob", "confirmed", "2026-12-01T11:10:00Z"),
        ],
        account_ages={"alice": 45, "bob": 90},
        now=accept.datetime(2026, 12, 1, 12, 0, tzinfo=accept.UTC),
    )
    assert reply["action"] == "quarantine"
    assert reply["confirmation_points"] == 2
    assert reply["promotion_path"] == "quarantine"
    assert reply["observation_until"] == "2026-12-04T12:00:00Z"
    # Evidence was only parsed in PR1; unchecked is not reachable.
    assert reply["promotion_ready"] is False


def test_trusted_author_uses_immediate_path_but_is_still_quarantined_in_pr1():
    candidate = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "maintainer", BODY, "2026-12-01T10:00:00Z",
                       association="OWNER"),
        comments=[],
        now=accept.datetime(2026, 12, 1, 12, 0, tzinfo=accept.UTC),
    )
    assert candidate["action"] == "quarantine"
    assert candidate["promotion_path"] == "immediate"
    assert candidate["observation_until"] == "2026-12-01T12:00:00Z"
    assert candidate["promotion_ready"] is False  # evidence not actually probed yet


def test_age_lookup_only_asks_for_positive_none_accounts_after_the_answer():
    candidate = answer()
    comments = [
        comment(1, "owner", "works for me", "2026-12-01T11:00:00Z", association="OWNER"),
        comment(2, "needs-age", "confirmed", "2026-12-01T11:10:00Z"),
        comment(3, "negative", "still broken", "2026-12-01T11:20:00Z"),
        comment(4, "before", "works for me", "2026-12-01T09:00:00Z"),
        comment(5, "ci[bot]", "works for me", "2026-12-01T11:30:00Z", user_type="Bot"),
    ]
    assert accept.age_lookup_logins(
        answer=candidate, comments=comments, trusted_logins={"owner"}) == {"needs-age"}

    calls = []
    accept._ACCOUNT_AGE_CACHE.clear()

    def fake_gh(path, retries=4):
        calls.append(path)
        return {"created_at": "2025-01-01T00:00:00Z"}

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(accept, "gh_api", fake_gh)
    try:
        ages = accept._account_ages({"needs-age"})
    finally:
        monkeypatch.undo()
    assert calls == ["/users/needs-age"]
    assert ages["needs-age"] > 30


def test_missing_table_is_a_warning_and_no_write(capsys):
    def absent(sql, params=None):
        return {"result": [{"results": []}]}

    assert accept.table_ready(query=absent) is False
    assert "schema not applied yet" in capsys.readouterr().err
    assert accept.table_ready(query=lambda sql, params=None: {
        "result": [{"results": [{"present": 1}]}]}) is True


def test_missing_table_makes_an_apply_run_a_noop(monkeypatch, capsys):
    """The deployment-order guard: an issue_comment run before schema apply is not a red job."""
    calls = []
    monkeypatch.setattr(accept, "d1_query", lambda *args, **kwargs: calls.append(args) or {})
    assert accept.main(["--apply", "--issue", "999"]) == 0
    assert calls and all("INSERT" not in sql and "UPDATE" not in sql for (sql,) in calls)
    assert "schema not applied yet" in capsys.readouterr().err


def test_write_quarantine_inserts_one_row_without_touching_questions():
    candidate = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "reporter", BODY, "2026-12-01T10:00:00Z"),
        comments=[comment(1, "alice", "same here", "2026-12-01T11:00:00Z"),
                  comment(2, "bob", "confirmed", "2026-12-01T11:10:00Z")],
        account_ages={"alice": 45, "bob": 90},
    )
    calls = []

    def fake(sql, params=None):
        calls.append((sql, params))
        if sql.startswith("SELECT id"):
            return {"result": [{"results": []}]}
        return {"result": [{"results": []}]}

    assert accept.write_quarantine(candidate, query=fake) == "inserted"
    assert calls[0][0].startswith("SELECT id")
    assert calls[1][0].startswith("INSERT INTO answer_acceptances")
    assert "questions SET" not in calls[1][0]
    assert "answer_acceptances" in calls[1][0]


def test_write_quarantine_is_idempotent_for_the_same_comment():
    candidate = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "reporter", BODY, "2026-12-01T10:00:00Z"),
        comments=[],
    )
    calls = []

    def fake(sql, params=None):
        calls.append((sql, params))
        if sql.startswith("SELECT id"):
            return {"result": [{"results": [{"id": 1, "comment_id": 100,
                                             "status": "quarantined"}]}]}
        return {"result": [{"results": []}]}

    assert accept.write_quarantine(candidate, query=fake) == "updated"
    assert calls[1][0].startswith("UPDATE answer_acceptances")
    assert calls[1][1][-1] == 1


def test_a_weak_candidate_does_not_block_a_later_real_answer():
    weak = accept.build_candidate(
        issue=issue(),
        answer=comment(100, "reporter", BODY, "2026-12-01T10:00:00Z"),
        comments=[],
    )
    strong = accept.build_candidate(
        issue=issue(),
        answer=comment(200, "reporter", BODY, "2026-12-02T10:00:00Z"),
        comments=[
            comment(1, "alice", "same here", "2026-12-02T11:00:00Z"),
            comment(2, "bob", "confirmed", "2026-12-02T11:10:00Z"),
        ],
        account_ages={"alice": 45, "bob": 90},
    )
    rows = []

    def fake(sql, params=None):
        if sql.startswith("SELECT id"):
            return {"result": [{"results": [row for row in rows
                                             if row["comment_id"] == params[0]]}]}
        if sql.startswith("INSERT"):
            columns = re.search(r"\(([^)]+)\)", sql).group(1).split(",")
            row = dict(zip((c.strip() for c in columns), params))
            row["id"] = len(rows) + 1
            rows.append(row)
            return {"result": [{"results": []}]}
        raise AssertionError("unexpected query")

    assert accept.write_quarantine(weak, query=fake) == "inserted"
    assert accept.write_quarantine(strong, query=fake) == "inserted"
    assert len(rows) == 2
    assert strong["confirmation_points"] > weak["confirmation_points"]
    assert strong["promotion_ready"] is False  # evidence not probed in PR1


def _resolver(addresses):
    def resolve(host, port, *args, **kwargs):
        return [(0, 0, 0, "", (address, port)) for address in addresses]
    return resolve


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/x",
    "http://169.254.169.254/latest/meta-data/",
    "http://10.1.2.3/",
    "http://[::1]/",
    "http://metadata.google.internal/",
    "ftp://example.com/x",
    "http://user:pass@example.com/x",
    "https://example.com:8443/x",
])
def test_ssrf_rejects_private_and_non_http_urls(url):
    with pytest.raises(ValueError):
        accept.validate_public_url(url, resolver=_resolver(["8.8.8.8"]))


def test_ssrf_rejects_a_hostname_with_any_private_answer():
    with pytest.raises(ValueError):
        accept.validate_public_url("https://example.com/x",
                                   resolver=_resolver(["8.8.8.8", "10.0.0.1"]))


def test_ssrf_accepts_a_public_address():
    assert accept.validate_public_url(
        "https://example.com/x", resolver=_resolver(["8.8.8.8"])) == "https://example.com/x"


def test_evidence_probe_marks_404_dead_and_timeout_unknown():
    class Response:
        status = 200
        peer_ip = "8.8.8.8"

        def geturl(self):
            return "https://example.com/log"

        def read(self, limit):
            return b"ok"

        def close(self):
            pass

    class Opener:
        def __init__(self, outcome):
            self.outcome = outcome

        def open(self, request, timeout=None):
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome

    reachable = accept.probe_evidence_url(
        "https://example.com/log", resolver=_resolver(["8.8.8.8"]), opener=Opener(Response()))
    assert reachable["status"] == "reachable"

    dead = accept.probe_evidence_url(
        "https://example.com/missing", resolver=_resolver(["8.8.8.8"]),
        opener=Opener(urllib.error.HTTPError("https://example.com/missing", 404, "Not Found",
                                             {}, None)))
    assert dead["status"] == "dead"

    unknown = accept.probe_evidence_url(
        "https://example.com/slow", resolver=_resolver(["8.8.8.8"]),
        opener=Opener(urllib.error.URLError("timed out")))
    assert unknown["status"] == "unknown"
