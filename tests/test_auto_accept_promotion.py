#!/usr/bin/env python3
"""Promotion/demotion policy for #6686 B (PR2).

The tests are deliberately pure or fake-D1: promotion writes are the one place a quiet mistake
would reach the FAQ, so each gate is exercised without a network or production database.
"""
from __future__ import annotations

from scripts import auto_accept_answers as accept

NOW = accept.datetime(2026, 12, 2, 12, 0, tzinfo=accept.UTC)
STRUCTURE = {"repro": True, "steps": True, "expected": True, "version": True, "evidence": True}


def candidate(**overrides) -> dict:
    value = {
        "comment_id": 100,
        "question_key": "123",
        "confirmation_points": 2,
        "structure": dict(STRUCTURE),
        "answer_created_at": "2026-12-01T10:00:00Z",
        "observation_until": "2026-12-01T10:00:00Z",
        "promotion_path": "quarantine",
        "evidence": [{"status": "reachable"}],
        "negative_reports_count": 0,
        "negative_reports": [],
        "body_sha256": "abc123",
        "answer_snapshot": "the answer",
        "rules": {},
        "confirmations": [],
        "reporters": [],
        "evidence_urls": [],
    }
    value.update(overrides)
    return value


def d1(rows):
    return {"result": [{"results": rows}]}


def test_rank_prefers_points_then_structure_then_newest():
    weak = candidate(comment_id=1, confirmation_points=1)
    strong = candidate(comment_id=2, confirmation_points=3)
    same_points_less_structure = candidate(
        comment_id=3, confirmation_points=3,
        structure={"repro": True, "steps": True, "expected": True, "version": False,
                   "evidence": True})
    newest = candidate(comment_id=4, confirmation_points=3,
                       answer_created_at="2026-12-02T10:00:00Z")
    ranked = accept.rank_candidates([weak, same_points_less_structure, newest, strong])
    assert [row["comment_id"] for row in ranked] == [4, 2, 3, 1]


def test_observation_window_and_all_hard_gates_are_checked():
    future = candidate(observation_until="2026-12-03T12:00:00Z")
    assert accept.promotion_ready(future, now=NOW) is False
    assert "observation_pending" in accept.promotion_blockers(future, now=NOW)

    no_reachable = candidate(evidence=[{"status": "unknown"}])
    assert accept.promotion_ready(no_reachable, now=NOW) is False
    assert "evidence_unreachable" in accept.promotion_blockers(no_reachable, now=NOW)

    missing = candidate(structure={**STRUCTURE, "version": False})
    assert accept.promotion_ready(missing, now=NOW) is False
    assert "structure_incomplete" in accept.promotion_blockers(missing, now=NOW)

    negative = candidate(negative_reports_count=1)
    assert accept.promotion_ready(negative, now=NOW) is False
    assert "negative_feedback" in accept.promotion_blockers(negative, now=NOW)


def test_immediate_path_skips_wait_but_not_structure_or_evidence():
    immediate = candidate(promotion_path="immediate", confirmation_points=0,
                          observation_until="2026-12-03T12:00:00Z")
    assert accept.promotion_ready(immediate, now=NOW) is True
    assert accept.promotion_ready(candidate(promotion_path="immediate",
                                            evidence=[{"status": "unknown"}]), now=NOW) is False


def test_three_distinct_negative_reports_demote_but_unknown_evidence_does_not():
    three = candidate(negative_reports_count=3)
    assert accept.recheck_demotion_reason(
        three, current_body_sha256="abc123", comment_exists=True) == "negative_reports"
    two = candidate(negative_reports_count=2)
    assert accept.recheck_demotion_reason(
        two, current_body_sha256="abc123", comment_exists=True) is None

    unknown = candidate(evidence=[{"status": "unknown"}])
    assert accept.recheck_demotion_reason(
        unknown, current_body_sha256="abc123", comment_exists=True) is None
    dead = candidate(evidence=[{"status": "dead"}])
    assert accept.recheck_demotion_reason(
        dead, current_body_sha256="abc123", comment_exists=True) == "evidence_dead"


def test_hash_change_and_missing_comment_are_demotions():
    value = candidate()
    assert accept.recheck_demotion_reason(
        value, current_body_sha256="different", comment_exists=True,
        stored_body_sha256="abc123") == "body_changed"
    assert accept.recheck_demotion_reason(
        value, current_body_sha256="abc123", comment_exists=False) == "comment_deleted"


def test_private_peer_is_dead_even_when_dns_says_public():
    class Response:
        status = 200
        peer_ip = "10.0.0.7"

        def geturl(self):
            return "https://example.com/log"

        def read(self, limit):
            return b"ok"

        def close(self):
            pass

    class Opener:
        def open(self, request, timeout=None):
            return Response()

    result = accept.probe_evidence_url(
        "https://example.com/log", resolver=lambda *args, **kwargs: [
            (0, 0, 0, "", ("8.8.8.8", 443))], opener=Opener())
    assert result["status"] == "dead"
    assert "non-public peer" in result["reason"]


def test_unknown_peer_is_not_promotable_but_is_not_dead():
    class Response:
        status = 200

        def geturl(self):
            return "https://example.com/log"

        def read(self, limit):
            return b"ok"

        def close(self):
            pass

    class Opener:
        def open(self, request, timeout=None):
            return Response()

    result = accept.probe_evidence_url(
        "https://example.com/log", resolver=lambda *args, **kwargs: [
            (0, 0, 0, "", ("8.8.8.8", 443))], opener=Opener())
    assert result["status"] == "unknown"


def test_a_missing_questions_row_is_left_quarantined():
    calls = []

    def fake(sql, params=None):
        calls.append((sql, params))
        if "FROM questions" in sql:
            return d1([])
        raise AssertionError("must not write when the questions row is missing")

    row = {"id": 1, "question_key": "123", "comment_id": 100}
    result = accept.promote_candidate(candidate(), row, apply=True, query=fake)
    assert result["status"] == "skipped"
    assert result["reason"] == "missing_questions_row"
    assert not any("UPDATE questions" in sql for sql, _ in calls)


def test_a_manual_answer_is_not_overwritten():
    calls = []

    def fake(sql, params=None):
        calls.append((sql, params))
        if "FROM questions" in sql:
            return d1([{"issue_number": 123, "status": "answered", "answer": "manual answer",
                        "answer_comment_id": 999}])
        return d1([])

    row = {"id": 1, "question_key": "123", "comment_id": 100}
    result = accept.promote_candidate(candidate(), row, apply=True, query=fake)
    assert result["status"] == "skipped"
    assert result["reason"] == "already_answered"
    assert not any("UPDATE questions" in sql for sql, _ in calls)
    assert any("UPDATE answer_acceptances" in sql and "lost_race_to_manual_answer" in params
               for sql, params in calls)


def test_promotion_updates_the_existing_question_and_acceptance():
    calls = []

    def fake(sql, params=None):
        calls.append((sql, params))
        if "FROM questions" in sql:
            return d1([{"issue_number": 123, "status": "pending", "answer": None,
                        "answer_comment_id": None}])
        return d1([])

    row = {"id": 1, "question_key": "123", "comment_id": 100}
    result = accept.promote_candidate(candidate(), row, apply=True, query=fake)
    assert result["status"] == "promoted"
    acceptance_at = next(i for i, (sql, _) in enumerate(calls)
                          if "UPDATE answer_acceptances SET status='promoted'" in sql)
    questions_at = next(i for i, (sql, _) in enumerate(calls)
                        if "UPDATE questions SET status='answered'" in sql)
    assert acceptance_at < questions_at


def test_revoke_is_status_guarded_and_reverts_only_the_matching_pin():
    calls = []

    def fake(sql, params=None):
        calls.append((sql, params))
        return d1([])

    row = {"id": 7, "question_key": "123", "comment_id": 100}
    accept.revoke_acceptance(row, "evidence_dead", apply=True, query=fake,
                             expected_status="promoted", revert_question=True)
    acceptance_sql, acceptance_params = calls[0]
    assert "status='revoked'" in acceptance_sql
    assert "WHERE id=?2 AND status=?3" in acceptance_sql
    assert acceptance_params == ["evidence_dead", 7, "promoted"]
    question_sql, question_params = calls[1]
    assert "answer_comment_id=?2" in question_sql
    assert question_params == [123, 100]


def test_digest_is_not_part_of_the_promotion_queries():
    calls = []

    def fake(sql, params=None):
        calls.append(sql)
        return d1([])

    accept.promote_quarantined(apply=False, query=fake)
    assert calls
    assert all("surface='questions'" in sql for sql in calls)


def test_a_dead_link_plus_a_reachable_one_does_not_demote():
    mixed = candidate(evidence=[{"status": "dead"}, {"status": "reachable"}])
    assert accept.recheck_demotion_reason(
        mixed, current_body_sha256="abc123", comment_exists=True) is None


def test_all_dead_or_empty_evidence_demotes_and_unknown_does_not():
    all_dead = candidate(evidence=[{"status": "dead"}, {"status": "dead"}])
    assert accept.recheck_demotion_reason(
        all_dead, current_body_sha256="abc123", comment_exists=True) == "evidence_dead"
    assert accept.recheck_demotion_reason(
        candidate(evidence=[]), current_body_sha256="abc123",
        comment_exists=True) == "evidence_dead"
    assert accept.recheck_demotion_reason(
        candidate(evidence=[{"status": "unknown"}]), current_body_sha256="abc123",
        comment_exists=True) is None


def test_acceptance_update_missed_never_writes_the_question():
    calls = []

    def fake(sql, params=None):
        calls.append((sql, params))
        if "FROM questions" in sql:
            return d1([{"issue_number": 123, "status": "pending", "answer": None,
                        "answer_comment_id": None}])
        if "UPDATE answer_acceptances" in sql:
            return {"result": [{"results": [], "meta": {"changes": 0}}]}
        return d1([])

    result = accept.promote_candidate(candidate(), {"id": 1, "question_key": "123",
                                                    "comment_id": 100},
                                      apply=True, query=fake)
    assert result["status"] == "skipped"
    assert result["reason"] == "acceptance_update_missed"
    assert not any("UPDATE questions" in sql for sql, _ in calls)


def test_cluster_authors_exclude_the_target_issue():
    bounties = [{
        "body": ("<!-- misakanet-question-bounty:anchor-1 -->\n"
                 "- #1 — target\n- #2 — second\n- #3 — third\n"),
    }]
    authors = accept.cluster_authors_for_issue(
        1, bounties=bounties,
        issue_reader=lambda number: {
            "user": {"id": number, "login": f"user{number}"},
            "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/{number}",
        })
    assert [row["user"]["login"] for row in authors] == ["user2", "user3"]


def test_redirect_to_private_ip_is_dead_and_logged_without_query(capsys):
    class Opener:
        def open(self, request, timeout=None):
            handler = accept._SafeRedirectHandler(
                lambda host, port, **kwargs: [(0, 0, 0, "", ("8.8.8.8", port))])
            return handler.redirect_request(
                request, None, 302, "Found", {},
                "http://127.0.0.1/secret?token=supersecret")

    result = accept.probe_evidence_url(
        "https://public.example/log",
        resolver=lambda host, port, **kwargs: [(0, 0, 0, "", ("8.8.8.8", port))],
        opener=Opener())
    assert result["status"] == "dead"
    err = capsys.readouterr().err
    assert "redirect denied" in err
    assert "127.0.0.1" in err
    assert "supersecret" not in err
