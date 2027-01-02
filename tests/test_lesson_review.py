#!/usr/bin/env python3
"""Stage 2 review wiring: production D1 adapter + review workflow script.

Everything here runs against a temporary SQLite database standing in for production D1 (the same
schema ``sync-d1`` applies) and uses synthetic fixture issue text. No network, no wrangler, no
production credentials.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
import yaml

from scripts import d1_revisions as rev
from scripts import d1_revisions_remote as remote
from scripts import lesson_review as review
from scripts import sync_lessons_to_d1 as sync

REPO = Path(__file__).resolve().parent.parent
SCHEMA = REPO / "workers" / "d1" / "schema.sql"
WORKFLOW = REPO / ".github" / "workflows" / "lesson-review.yml"


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.executescript(SCHEMA.read_text(encoding="utf-8"))
    con.commit()
    return con


def _fake_db(con: sqlite3.Connection):
    calls = {"writes": 0}

    def fetch_rows(sql: str) -> list[dict]:
        cur = con.execute(sql)
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]

    def execute_sql(sql_script: str) -> None:
        calls["writes"] += 1
        con.executescript(sql_script)

    return fetch_rows, execute_sql, calls


LESSON_PATH = "lessons/contrib/stage2-review-fixture.md"


def _lesson_text(start: str = "Stage 2 review fixture lesson") -> str:
    return (
        "---\n"
        "title: \"" + start + "\"\n"
        "domain: \"devops\"\n"
        "tags:\n  - \"stage2\"\n  - \"review\"\n"
        "status: \"published\"\n"
        "evidence_level: \"E1\"\n"
        "created: \"2026-12-29\"\n"
        "updated: \"2026-12-29\"\n"
        "summary_plain: \"A fixture lesson for stage 2 production review wiring.\"\n"
        "trigger: \"stage2 review fixture\"\n"
        "verify: \"pytest fixture passes\"\n"
        "provenance:\n  issue: \"#99001\"\n"
        "---\n\n"
        "## Problem\n\n"
        "A review candidate was approved without binding to its exact content.\n\n"
        "## Root Cause\n\n"
        "The approval path compared only a revision id, not the full content digest.\n\n"
        "## Fix\n\n"
        "Replay the revision guards and publish only the digest-bound approval.\n\n"
        "## Verification\n\n"
        "Run the fixture review flow and confirm prod revision rows and audit events match.\n"
    )


def _issue(number: int = 99001, *, title: str = "Stage 2 review fixture issue",
           body: str | None = None) -> dict:
    if body is None:
        body = (
            "**Kind:** lesson_submission\n"
            "**Source:** test\n"
            f"**Node:** MisakaFixture\n"
            "**Domain:** devops\n"
            f"**Title:** {title}\n"
            "**Tags:** stage2, fixture\n\n"
            "## Problem\n\n"
            "A review candidate was approved without binding to its exact content.\n\n"
            "## Root Cause\n\n"
            "The approval path compared only a revision id, not the full content digest.\n\n"
            "## Fix\n\n"
            "Replay the revision guards and publish only the digest-bound approval.\n\n"
            "## Verification\n\n"
            "Run the fixture review flow and confirm prod revision rows and audit events match.\n"
        )
    return {
        "number": number,
        "title": f"[Lesson] {title}",
        "body": body,
        "user": {"login": "submitter-alias"},
        "created_at": "2026-12-29T00:00:00Z",
        "labels": [{"name": "lesson-submission"}],
    }


def _comment_event(body: str, *, association: str = "OWNER", login: str = "owner-login",
                   issue_number: int = 99001) -> dict:
    return {
        "event_name": "issue_comment",
        "issue": {"number": issue_number},
        "comment": {
            "id": 12345,
            "body": body,
            "author_association": association,
            "user": {"login": login},
        },
    }


# ── production D1 adapter ─────────────────────────────────────────────────────────────────────

def test_submit_revision_replays_guards_and_writes_to_production_db():
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    result = remote.submit_revision(
        LESSON_PATH, _lesson_text(), "submitter-alias", now="2026-12-29T01:00:00Z",
        fetch_rows=fetch, execute_sql=execute)
    assert result["deduplicated"] is False
    assert calls["writes"] == 1
    assert con.execute("SELECT COUNT(*) FROM lesson_revisions").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM lesson_audit_log").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM lessons").fetchone()[0] == 0


def test_approve_revision_publishes_projection_and_is_idempotent_on_replay():
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    submitted = remote.submit_revision(
        LESSON_PATH, _lesson_text(), "submitter-alias", now="2026-12-29T01:00:00Z",
        fetch_rows=fetch, execute_sql=execute)
    approval = remote.decide_revision(
        submitted["revision_id"], "owner-login", submitted["digest"],
        "lesson-review:99001:comment:1:approve", "approve",
        reason="reviewed in issue #99001", now="2026-12-29T01:05:00Z",
        fetch_rows=fetch, execute_sql=execute)
    assert approval["decision"] == "approve" and approval["published"] is True
    assert calls["writes"] == 2
    lessons = con.execute("SELECT COUNT(*) FROM lessons").fetchone()[0]
    sources = con.execute("SELECT COUNT(*) FROM lesson_source").fetchone()[0]
    assert lessons == 1 and sources == 1
    assert con.execute("SELECT COUNT(*) FROM lesson_revision_decisions").fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM lesson_audit_log").fetchone()[0] == 3
    published = sync.project_lesson(LESSON_PATH, _lesson_text())
    row = con.execute("SELECT title, checksum, synced_at FROM lessons WHERE id = ?",
                      (published["id"],)).fetchone()
    assert row == (published["title"], published["checksum"], "2026-12-29T01:05:00Z")

    replay = remote.decide_revision(
        submitted["revision_id"], "owner-login", submitted["digest"],
        "lesson-review:99001:comment:1:approve", "approve",
        reason="reviewed in issue #99001", now="2026-12-29T01:06:00Z",
        fetch_rows=fetch, execute_sql=execute)
    assert replay["idempotent"] is True
    assert calls["writes"] == 2, "an idempotent replay must not send another SQL batch"
    assert con.execute("SELECT COUNT(*) FROM lesson_revision_decisions").fetchone()[0] == 1


def test_wrong_digest_refuses_before_any_remote_write():
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    submitted = remote.submit_revision(
        LESSON_PATH, _lesson_text(), "submitter-alias", now="2026-12-29T01:00:00Z",
        fetch_rows=fetch, execute_sql=execute)
    with pytest.raises(rev.RevisionError) as exc:
        remote.decide_revision(
            submitted["revision_id"], "owner-login", "0" * 64,
            "lesson-review:99001:comment:2:approve", "approve",
            fetch_rows=fetch, execute_sql=execute)
    assert exc.value.code == rev.DIGEST_MISMATCH
    assert calls["writes"] == 1


def test_reject_records_decision_without_publishing():
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    submitted = remote.submit_revision(
        LESSON_PATH, _lesson_text(), "submitter-alias", now="2026-12-29T01:00:00Z",
        fetch_rows=fetch, execute_sql=execute)
    rejected = remote.decide_revision(
        submitted["revision_id"], "owner-login", submitted["digest"],
        "lesson-review:99001:comment:3:reject", "reject", reason="needs a clearer verification",
        now="2026-12-29T01:05:00Z", fetch_rows=fetch, execute_sql=execute)
    assert rejected["decision"] == "reject" and rejected["published"] is False
    assert con.execute("SELECT COUNT(*) FROM lessons").fetchone()[0] == 0
    assert con.execute("SELECT decision, reviewer, reason FROM lesson_revision_decisions").fetchone() == (
        "reject", "owner-login", "needs a clearer verification")


def test_a_failed_production_read_fails_closed():
    with pytest.raises(remote.RemoteD1Error):
        remote._fetch_revision_rows(lambda _sql: None, "rev_missing")


# ── command gate + review orchestration ──────────────────────────────────────────────────────

def test_command_parser_is_closed_and_extracts_override_reason():
    assert review.parse_command("/lesson-review evaluate") == {
        "decision": "evaluate", "reason": "", "override_reason": ""}
    assert review.parse_command("/lesson-review approve override: typo in title") == {
        "decision": "approve", "reason": "", "override_reason": "typo in title"}
    assert review.parse_command("/lesson-review reject not reproducible") == {
        "decision": "reject", "reason": "not reproducible", "override_reason": ""}
    with pytest.raises(review.ReviewError):
        review.parse_command("/approve")


def test_only_privileged_commenters_can_invoke_review():
    issue = _issue()
    with pytest.raises(review.ReviewError) as exc:
        review.run_review(_comment_event("/lesson-review evaluate", association="NONE"),
                          issue)
    assert exc.value.code == "not_privileged"


def test_non_overridable_failure_refuses_even_with_override_reason(monkeypatch):
    issue = _issue()
    verdict = {
        "verdict": "fail", "blocking": True, "non_overridable": True, "overrideable": False,
        "non_overridable_gates": ["structure"], "overrideable_gates": [],
        "gates": {"structure": {"category": "non_overridable",
                                 "non_overridable": ["missing required field: tags"],
                                 "overrideable": []}},
    }
    monkeypatch.setattr(review, "evaluate_candidate_issue",
                        lambda issue, repo=REPO, existing=False: {
                            "path": LESSON_PATH, "text": _lesson_text(),
                            "revision_id": "rev_x", "digest": "d" * 64, "verdict": verdict})
    result = review.run_review(
        _comment_event("/lesson-review approve override: please"), issue,
        fetch_rows=lambda sql: (_ for _ in ()).throw(AssertionError("must not read D1")),
        execute_sql=lambda sql: (_ for _ in ()).throw(AssertionError("must not write D1")))
    assert result["status"] == "refused"
    assert "non-overridable" in result["refusal"]


def test_overrideable_failure_requires_and_records_owner_override(monkeypatch):
    issue = _issue()
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    verdict = {
        "verdict": "fail", "blocking": True, "non_overridable": False, "overrideable": True,
        "non_overridable_gates": [], "overrideable_gates": ["structure"],
        "gates": {"structure": {"category": "overrideable", "non_overridable": [],
                                 "overrideable": ["content too short (< 400 chars)"]}},
    }
    evaluated = {"path": LESSON_PATH, "text": _lesson_text(),
                 "revision_id": rev.build_candidate(LESSON_PATH, _lesson_text())["revision_id"],
                 "digest": rev.build_candidate(LESSON_PATH, _lesson_text())["digest"],
                 "verdict": verdict}
    monkeypatch.setattr(review, "evaluate_candidate_issue",
                        lambda issue, repo=REPO, existing=False: evaluated)

    refused = review.run_review(
        _comment_event("/lesson-review approve"), issue,
        fetch_rows=fetch, execute_sql=execute)
    assert refused["status"] == "refused"
    assert "override: <reason>" in refused["refusal"]
    assert calls["writes"] == 0

    approved = review.run_review(
        _comment_event("/lesson-review approve override: short but complete"), issue,
        fetch_rows=fetch, execute_sql=execute, now="2026-12-29T02:00:00Z")
    assert approved["status"] == "approved"
    assert approved["queue_exit"] == "pending-review"
    assert approved["d1_recorded"] is True
    decision = con.execute(
        "SELECT reviewer, decision, reason FROM lesson_revision_decisions").fetchone()
    assert decision[0] == "owner-login" and decision[1] == "approve"
    assert "owner override: short but complete" in decision[2]
    audit = con.execute(
        "SELECT action, actor, detail FROM lesson_audit_log WHERE action='revision_approved'"
    ).fetchone()
    assert audit[0] == "revision_approved" and audit[1] == "owner-login"
    assert "owner override: short but complete" in audit[2]


def test_reject_unconvertible_issue_exits_queue_without_writing_d1(monkeypatch):
    """Non-convertible review-band issues have no revision to reject; reject still exits cleanly."""
    issue = _issue(
        99020, title="incomplete report",
        body="**Kind:** missing_lesson\n**Domain:** devops\n\n## Problem\n\njust a symptom\n")
    issue["title"] = "[Intake] incomplete report"
    result = review.run_review(
        _comment_event("/lesson-review reject missing root cause and fix", issue_number=99020),
        issue,
        fetch_rows=lambda sql: (_ for _ in ()).throw(AssertionError("must not read D1")),
        execute_sql=lambda sql: (_ for _ in ()).throw(AssertionError("must not write D1")))
    assert result["status"] == "rejected"
    assert result["d1_recorded"] is False
    assert result["queue_exit"] == "pending-review"
    assert result["reason"] == "missing root cause and fix"
    assert "candidate_not_convertible" in result["note"]


def test_workflow_removes_pending_review_on_queue_exit():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = spec["jobs"]["review"]
    run = next(s for s in job["steps"] if "scripts/lesson_review.py" in (s.get("run") or ""))["run"]
    assert "queue_exit" in run and "remove-label" in run and "pending-review" in run


def test_workflow_is_reviewed_environment_and_guards_comment_author_association():
    spec = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = spec["jobs"]["review"]
    assert job["environment"] == "release"
    condition = job["if"]
    assert "github.event.comment.author_association" in condition
    assert "MEMBER" in condition and "OWNER" in condition and "COLLABORATOR" in condition
    assert "startsWith(github.event.comment.body, '/lesson-review ')" in condition
    triggers = spec.get("on") or spec.get(True)
    assert "issue_comment" in triggers and "workflow_dispatch" in triggers
    assert spec["permissions"] == {"contents": "read", "issues": "write"}


def test_candidate_domain_falls_back_to_inference_when_header_is_missing():
    """Robot-forum harvests omit **Domain:** (#7706/#7705); review must not fail on that.

    Explicit canonical Domain still wins; an un-inferable body fails with a readable reason.
    """
    body = (
        "**Kind:** missing_lesson\n**Source:** mimo\n"
        "**Title:** KUKA KR20 KRC4 limit error\n\n"
        "## Problem\n\nKUKA KR 20 R1810-2 on KRC4 hit a software limit A4.\n\n"
        "## Root Cause\n\nTool orientation wound A4 past its soft limit.\n\n"
        "## Fix\n\nChange TOOL_DATA[2].A and BASE_DATA[1].B.\n\n"
        "## Verification\n\nRun the full multi-circle program in iiQWorks.Sim.\n"
    )
    issue = _issue(99002, title="KUKA KR20 KRC4 limit error", body=body)
    issue["title"] = "[Intake] KUKA KR20 KRC4 limit error"
    candidate = review.candidate_from_issue(issue)
    assert candidate["lesson"]["domain"] == "automation"

    explicit = _issue(99003)
    assert review.candidate_from_issue(explicit)["lesson"]["domain"] == "devops"

    no_domain = _issue(
        99004,
        title="it broke",
        body=(
            "**Kind:** missing_lesson\n**Source:** test\n\n"
            "## Problem\n\nIt broke.\n\n## Root Cause\n\nSomething.\n\n## Fix\n\nElse.\n"
        ),
    )
    no_domain["title"] = "[Intake] it broke"
    with pytest.raises(review.ReviewError) as exc:
        review.candidate_from_issue(no_domain)
    assert exc.value.code == "candidate_not_convertible"
    assert "no canonical **Domain:**" in str(exc.value)


def test_evaluate_candidate_uses_verified_d1_snapshot_not_deleted_repo_lessons(tmp_path):
    """Stage 5 deleted Git lessons/; the D1 review gate must use the verified snapshot instead.

    Before the fix, evaluate_candidate_issue passed corpus_root=repo and every review failed closed
    with "context.corpus_root was not provided (or has no lessons/ tree)".
    """
    snapshot = tmp_path / "snapshot"
    # build_session_full_snapshot verifies the manifest/source digest and writes lessons/**
    from tests.d1_snapshot_fixture import build_session_full_snapshot

    build_session_full_snapshot(snapshot)
    issue = _issue(99010)
    evaluated = review.evaluate_candidate_issue(issue, corpus_dir=snapshot)
    reasons = evaluated["verdict"]["gates"]["structure"]["reasons"]
    assert not any("corpus_root" in reason for reason in reasons), reasons
    assert evaluated["verdict"]["gates"]["structure"]["status"] in ("pass", "fail")


def test_evaluate_candidate_fails_closed_on_candidate_id_conflict(tmp_path, monkeypatch):
    """A contrib slug sharing a stem with an existing core lesson must not overwrite it."""
    from tests.d1_snapshot_fixture import build_session_full_snapshot

    snapshot = tmp_path / "snapshot"
    build_session_full_snapshot(snapshot)
    candidate = {
        "path": "lessons/contrib/alpha.md",
        "lesson_id": "alpha",
        "text": _lesson_text("A different lesson colliding with alpha"),
        "verdict": None,
    }
    monkeypatch.setattr(review, "candidate_from_issue", lambda issue: candidate)
    with pytest.raises(review.ReviewError) as exc:
        review.evaluate_candidate_issue(_issue(99012), corpus_dir=snapshot)
    assert exc.value.code == "candidate_conflict"
    assert "alpha" in str(exc.value)


def test_evaluate_candidate_fails_closed_on_same_path_different_content(tmp_path, monkeypatch):
    from tests.d1_snapshot_fixture import build_session_full_snapshot

    snapshot = tmp_path / "snapshot"
    build_session_full_snapshot(snapshot)
    candidate = {
        "path": "lessons/core/alpha.md",
        "lesson_id": "alpha",
        "text": _lesson_text("A different lesson colliding with alpha path"),
        "verdict": None,
    }
    monkeypatch.setattr(review, "candidate_from_issue", lambda issue: candidate)
    with pytest.raises(review.ReviewError) as exc:
        review.evaluate_candidate_issue(_issue(99013), corpus_dir=snapshot)
    assert exc.value.code == "candidate_conflict"
    assert "already exists" in str(exc.value)


def test_evaluate_candidate_fails_closed_when_no_snapshot_and_no_env(monkeypatch):
    module = review.d1_snapshot

    def _boom(*args, **kwargs):
        raise module.SnapshotExportError("snapshot unreadable")

    monkeypatch.delenv("MISAKANET_D1_CORPUS_DIR", raising=False)
    monkeypatch.setattr(module, "open_corpus_snapshot", _boom)
    with pytest.raises(review.ReviewError) as exc:
        review.evaluate_candidate_issue(_issue(99011))
    assert exc.value.code == "corpus_snapshot_unavailable"


def test_normal_approve_and_reject_both_return_queue_exit(monkeypatch):
    """Terminal review decisions must exit pending-review, not only unconvertible rejects."""
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    verdict = {
        "verdict": "pass", "blocking": False, "non_overridable": False, "overrideable": False,
        "non_overridable_gates": [], "overrideable_gates": [], "gates": {},
    }
    made = {}

    def fake_evaluate(issue, repo=REPO, existing=False):
        number = int(issue["number"])
        path = f"lessons/contrib/queue-exit-{number}.md"
        text = _lesson_text(f"Queue exit fixture {number}")
        candidate = rev.build_candidate(path, text)
        made[number] = {"path": path, "text": text, **candidate, "verdict": verdict}
        return made[number]

    monkeypatch.setattr(review, "evaluate_candidate_issue", fake_evaluate)
    approved = review.run_review(
        _comment_event("/lesson-review approve", issue_number=99030), _issue(99030),
        fetch_rows=fetch, execute_sql=execute, now="2026-12-29T03:00:00Z")
    rejected = review.run_review(
        _comment_event("/lesson-review reject duplicate passage", issue_number=99031),
        _issue(99031), fetch_rows=fetch, execute_sql=execute, now="2026-12-29T03:05:00Z")
    assert approved["status"] == "approved" and approved["queue_exit"] == "pending-review"
    assert approved["d1_recorded"] is True
    assert rejected["status"] == "rejected" and rejected["queue_exit"] == "pending-review"
    assert rejected["d1_recorded"] is True
    assert calls["writes"] == 4


# ── gate-pass automatic publication (owner ruling 2027-01-02) ────────────────────────────────────

def _auto_evaluated(issue, verdict):
    number = int(issue["number"])
    path = f"lessons/contrib/auto-publish-{number}.md"
    text = _lesson_text(f"Auto publish fixture {number}")
    candidate = rev.build_candidate(path, text)
    return {"number": number, "path": path, "text": text, "lesson": {"number": number},
            "notes": [], "lesson_id": candidate["lesson_id"],
            "revision_id": candidate["revision_id"], "digest": candidate["digest"],
            "verdict": verdict}


def _pass_verdict():
    return {"verdict": "pass", "blocking": False, "non_overridable": False,
            "overrideable": False, "non_overridable_gates": [], "overrideable_gates": [],
            "gates": {}}


def test_auto_publish_gate_pass_approves_and_publishes_to_d1(monkeypatch):
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    monkeypatch.setattr(review, "evaluate_candidate_issue",
                        lambda issue, repo=REPO: _auto_evaluated(issue, _pass_verdict()))
    issue = _issue(99040)
    first = review.auto_publish_issue(
        issue, fetch_rows=fetch, execute_sql=execute, now="2027-01-02T03:30:00Z")
    assert first["status"] == "published", first
    assert first["d1_recorded"] is True and first["auto"] is True
    assert first["reviewer"] == review.AUTO_REVIEWER
    assert first["queue_exit"] == "pending-review"
    assert calls["writes"] == 2
    decision = con.execute(
        "SELECT decision, reviewer, idempotency_key, reason FROM lesson_revision_decisions"
    ).fetchone()
    assert decision[0] == "approve"
    assert decision[1] == review.AUTO_REVIEWER
    assert decision[2].startswith("lesson-review:auto:99040:")
    assert "no blocking or overrideable" in decision[3]
    assert con.execute("SELECT COUNT(*) FROM lessons").fetchone()[0] == 1

    # A retried event resolves to the same decision without another write.
    again = review.auto_publish_issue(
        issue, fetch_rows=fetch, execute_sql=execute, now="2027-01-02T03:31:00Z")
    assert again["status"] == "published"
    assert again["decided"]["idempotent"] is True
    assert calls["writes"] == 2, "idempotent auto-publish replay must not resend SQL"


@pytest.mark.parametrize("field", ["overrideable", "non_overridable"])
def test_auto_publish_leaves_flagged_candidates_for_human_review(monkeypatch, field):
    con = _connect()
    fetch, execute, calls = _fake_db(con)
    verdict = dict(_pass_verdict())
    verdict[field] = True
    gate = {"status": "fail", "category": field, "blocking": True,
            field: ["a finding only a person may judge"]}
    verdict["gates"] = {"structure": gate}
    verdict[f"{field}_gates"] = ["structure"]
    monkeypatch.setattr(review, "evaluate_candidate_issue",
                        lambda issue, repo=REPO: _auto_evaluated(issue, verdict))
    result = review.auto_publish_issue(
        _issue(99041), fetch_rows=fetch, execute_sql=execute, now="2027-01-02T03:30:00Z")
    assert result["status"] == "needs_human_review", result
    assert result["human_required"] is True and result["d1_recorded"] is False
    assert result["queue_exit"] == ""
    assert calls["writes"] == 0, "flagged candidates must not write D1"
    assert con.execute("SELECT COUNT(*) FROM lesson_revision_decisions").fetchone()[0] == 0


def test_auto_publish_refuses_conflict_and_leaves_it_in_queue(monkeypatch):
    def conflict(issue, repo=REPO):
        raise review.ReviewError("candidate_conflict", "candidate path already exists")
    monkeypatch.setattr(review, "evaluate_candidate_issue", conflict)
    result = review.auto_publish_issue(
        _issue(99042),
        fetch_rows=lambda sql: (_ for _ in ()).throw(AssertionError("must not read D1")),
        execute_sql=lambda sql: (_ for _ in ()).throw(AssertionError("must not write D1")))
    assert result["status"] == "refused" and result["human_required"] is True
    assert result["d1_recorded"] is False


def test_auto_publish_fails_loudly_when_snapshot_is_unavailable(monkeypatch):
    def unavailable(issue, repo=REPO):
        raise review.ReviewError("corpus_snapshot_unavailable", "snapshot unreadable")
    monkeypatch.setattr(review, "evaluate_candidate_issue", unavailable)
    with pytest.raises(review.ReviewError) as exc:
        review.auto_publish_issue(_issue(99043))
    assert exc.value.code == "corpus_snapshot_unavailable"


def test_auto_publish_refuses_batch_path_collision_without_writing_d1(monkeypatch):
    monkeypatch.setattr(review, "evaluate_candidate_issue",
                        lambda issue, repo=REPO: _auto_evaluated(issue, _pass_verdict()))
    result = review.auto_publish_issue(
        _issue(99045),
        fetch_rows=lambda sql: (_ for _ in ()).throw(AssertionError("must not read D1")),
        execute_sql=lambda sql: (_ for _ in ()).throw(AssertionError("must not write D1")),
        reserve=lambda path, lesson_id: False)
    assert result["status"] == "refused" and result["d1_recorded"] is False
    assert "already claimed" in result["refusal"]


def test_reject_conflict_issue_still_exits_pending_review(monkeypatch):
    def conflict(issue, repo=REPO):
        raise review.ReviewError("candidate_conflict", "candidate path already exists")
    monkeypatch.setattr(review, "evaluate_candidate_issue", conflict)
    result = review.run_review(
        _comment_event("/lesson-review reject duplicate slug", issue_number=99044),
        _issue(99044),
        fetch_rows=lambda sql: (_ for _ in ()).throw(AssertionError("must not read D1")),
        execute_sql=lambda sql: (_ for _ in ()).throw(AssertionError("must not write D1")))
    assert result["status"] == "rejected" and result["queue_exit"] == "pending-review"
    assert result["d1_recorded"] is False
