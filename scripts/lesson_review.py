#!/usr/bin/env python3
"""Human-review workflow + production review/publish entrypoints for stage 2.

Flow wired by ``.github/workflows/lesson-review.yml`` (and available to a maintainer locally):

    GitHub issue candidate -> conversion -> lesson_gate_server.evaluate_candidate
      -> non_overridable?  refuse (owner cannot override)
      -> overrideable?     require an explicit ``override: <reason>`` recorded in decision + audit
      -> d1_revisions_remote.submit_revision -> approve_revision / reject_revision (production D1)

Auth/identity (Planner-on-owner ruling 1, 2026-12-29):
* primary surface = GitHub issue comment by OWNER/MEMBER/COLLABORATOR in an Actions workflow behind
  the ``release`` environment approval;
* reviewer is the GitHub login of that commenter (or of the actor for a workflow_dispatch), never
  a self-registered MCP token;
* 30-day alias tokens only appear as ``submitted_by``.

The production operations use ``scripts.d1_revisions_remote`` (real ``d1_revisions`` guards replayed
locally, then one remote SQL batch). Static-token HTTP emergency access is deliberately not required
by this workflow; the same module functions are the reusable entrypoints.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

try:  # `python3 scripts/lesson_review.py` puts scripts/ first on sys.path
    from console_utf8 import force_utf8_streams
    from d1_revisions_remote import (  # type: ignore
        RemoteD1Error, decide_revision, production_execute_sql, production_fetch_rows,
        submit_revision,
    )
    import d1_revisions as rev  # type: ignore
    import export_d1_snapshots as d1_snapshot  # type: ignore
    import intake_lesson_to_file as conv  # type: ignore
    import lesson_gate_server  # type: ignore
except ImportError:  # `import scripts.lesson_review` puts the repo root on sys.path
    from scripts.console_utf8 import force_utf8_streams  # type: ignore
    from scripts.d1_revisions_remote import (  # type: ignore
        RemoteD1Error, decide_revision, production_execute_sql, production_fetch_rows,
        submit_revision,
    )
    from scripts import d1_revisions as rev  # type: ignore
    from scripts import export_d1_snapshots as d1_snapshot  # type: ignore
    from scripts import intake_lesson_to_file as conv  # type: ignore
    from scripts import lesson_gate_server  # type: ignore

REPO = Path(__file__).resolve().parent.parent
DOMAINS = REPO / "data" / "domains.json"
PRIVILEGED = {"OWNER", "MEMBER", "COLLABORATOR"}
COMMAND_RE = re.compile(r"^/lesson-review\s+(evaluate|approve|reject)\b(.*)$", re.IGNORECASE | re.S)
#: Audit identity for a candidate published by the automated gate (owner ruling 2027-01-02).
#: Human reviewers are still GitHub logins; this string is what `lesson_revision_decisions.reviewer`
#: and audit events carry for automatic publications, so they are distinguishable in the audit log.
AUTO_REVIEWER = "lesson-gate-auto"
AUTO_APPROVE_REASON = "auto-published: lesson_gate_server passed with no blocking or overrideable findings"


class ReviewError(RuntimeError):
    def __init__(self, code: str, detail: str):
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


def parse_command(body: str) -> dict:
    """Parse the first line of a comment into a closed review command."""
    first = next((line.strip() for line in str(body or "").splitlines() if line.strip()), "")
    match = COMMAND_RE.match(first)
    if not match:
        raise ReviewError(
            "unknown_command",
            "Use `/lesson-review evaluate`, `/lesson-review approve [override: <reason>]`, or "
            "`/lesson-review reject <reason>` on the first line.")
    verb = match.group(1).lower()
    rest = (match.group(2) or "").strip()
    override_reason = ""
    reason = ""
    if verb == "reject":
        reason = rest
    elif rest:
        override_match = re.match(r"^override:\s*(.+)$", rest, re.IGNORECASE | re.S)
        if verb == "approve" and override_match:
            override_reason = override_match.group(1).strip()
        elif verb == "evaluate":
            # Evaluate is read-only; ignore trailing prose rather than accepting a write flag.
            reason = rest
        else:
            raise ReviewError(
                "bad_approve_syntax",
                "Use `/lesson-review approve` or `/lesson-review approve override: <reason>`.")
    return {"decision": verb, "reason": reason, "override_reason": override_reason}


def candidate_from_issue(issue: dict, *, created: str | None = None) -> dict:
    """Convert one candidate issue into the exact path + text the gate will judge.

    An explicit canonical ``**Domain:**`` field still wins. When the field is missing (as in the
    robot-forum harvest intakes, #7103/#7706) or unusable, fall back to the same content-based
    inference ``convert_intake_batch`` uses; otherwise the D1 review path could not evaluate a
    complete report without a manual domain edit.
    """
    canonical = set(json.loads(DOMAINS.read_text(encoding="utf-8"))["canonical"])
    lesson, notes = conv.convert_issue(issue, canonical)
    if lesson is None:
        detail = "; ".join(notes) or "candidate could not be converted"
        if any("has no canonical form" in note for note in notes):
            detail += " (no canonical **Domain:** field and no inferable domain)"
        raise ReviewError("candidate_not_convertible", detail)
    number = int(lesson["number"])
    created = created or dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    stem = conv.slugify(lesson["title"], number)
    path = f"lessons/contrib/{stem}.md"
    text = conv.render(lesson, created)
    candidate = rev.build_candidate(path, text)
    return {
        "number": number,
        "path": path,
        "text": text,
        "lesson": lesson,
        "notes": notes,
        "lesson_id": candidate["lesson_id"],
        "revision_id": candidate["revision_id"],
        "digest": candidate["digest"],
    }


def evaluate_candidate_issue(issue: dict, *, repo: Path = REPO, existing: bool = False,
                             corpus_dir: Path | str | None = None,
                             verified_corpus_root: Path | str | None = None) -> dict:
    """Evaluate a candidate against the verified D1 snapshot, never the deleted Git lessons tree.

    Stage 5 removed `lessons/` from main; before 2027-01-01 this passed ``corpus_root=repo`` and
    every review therefore failed closed with "context.corpus_root ... has no lessons/ tree".
    ``open_corpus_snapshot`` resolves ``corpus_dir`` -> ``MISAKANET_D1_CORPUS_DIR`` -> live D1
    ``lesson_source`` (read-only) and verifies the manifest/digests before the gate sees it.

    Batch callers that already opened and verified the snapshot once pass ``verified_corpus_root``
    so 1,000 candidates do not re-hash the whole corpus 1,000 times.
    """
    candidate = candidate_from_issue(issue)
    try:
        if verified_corpus_root is not None:
            conflict = _candidate_snapshot_conflict(Path(verified_corpus_root), candidate)
            if conflict:
                raise ReviewError("candidate_conflict", conflict)
            verdict = lesson_gate_server.evaluate_candidate(
                candidate["path"], candidate["text"],
                context={"repo": repo, "existing": existing,
                         "corpus_root": Path(verified_corpus_root), "offline": True},
            )
        else:
            with d1_snapshot.open_corpus_snapshot(corpus_dir) as corpus_root:
                conflict = _candidate_snapshot_conflict(Path(corpus_root), candidate)
                if conflict:
                    raise ReviewError("candidate_conflict", conflict)
                verdict = lesson_gate_server.evaluate_candidate(
                    candidate["path"], candidate["text"],
                    context={"repo": repo, "existing": existing, "corpus_root": corpus_root,
                             "offline": True},
                )
    except d1_snapshot.SnapshotExportError as exc:
        raise ReviewError("corpus_snapshot_unavailable", str(exc)) from exc
    return {**candidate, "verdict": verdict}


def _candidate_snapshot_conflict(corpus_root: Path, candidate: dict) -> str:
    """Fail closed when the candidate's path or id already exists as a *different* lesson.

    Slugs are derived from the title (punctuation folding / truncation), so two unrelated titles
    can produce the same path, and a contrib slug can share a stem with an existing core lesson.
    Approving either would upsert over the existing D1 projection. An identical text at the same
    path is the same lesson and is allowed (re-evaluation is idempotent).
    """
    lessons_dir = corpus_root / "lessons"
    if not lessons_dir.is_dir():
        return ""
    path = candidate["path"]
    lesson_id = candidate["lesson_id"]
    target = corpus_root / path
    for md in sorted(lessons_dir.rglob("*.md")):
        rel = md.relative_to(corpus_root).as_posix()
        if rel == path:
            try:
                existing_text = md.read_text(encoding="utf-8")
            except OSError:
                existing_text = ""
            if existing_text != candidate["text"]:
                return (
                    f"candidate path {path!r} already exists in the corpus with different content; "
                    "refusing to overwrite — change the issue title so the slug is unique")
            continue
        if md.stem == lesson_id:
            return (
                f"candidate id {lesson_id!r} already belongs to {rel!r}; a new candidate at "
                f"{path!r} would upsert over that lesson — change the issue title so the slug is "
                "unique")
    if target.exists():
        try:
            existing_text = target.read_text(encoding="utf-8")
        except OSError:
            existing_text = ""
        if existing_text != candidate["text"]:
            return (
                f"candidate path {path!r} already exists in the corpus with different content; "
                "refusing to overwrite")
    return ""


def approval_policy(verdict: dict, decision: str, override_reason: str = "") -> tuple[bool, list[str]]:
    """Decide whether a gate verdict allows the requested decision; never lets hard failures pass."""
    if decision in ("evaluate", "reject"):
        return True, []
    if decision != "approve":
        return False, [f"unknown decision: {decision!r}"]
    reasons: list[str] = []
    if verdict.get("non_overridable"):
        for gate in verdict.get("non_overridable_gates", []):
            reasons.extend(f"{gate}: {r}" for r in verdict["gates"][gate].get("non_overridable", []))
        return False, ["non-overridable gate finding(s): " + "; ".join(reasons)]
    if verdict.get("overrideable"):
        if not str(override_reason or "").strip():
            for gate in verdict.get("overrideable_gates", []):
                reasons.extend(f"{gate}: {r}" for r in verdict["gates"][gate].get("overrideable", []))
            return False, [
                "overrideable gate finding(s) require `/lesson-review approve override: <reason>`: "
                + "; ".join(reasons)
            ]
    return True, []


def _issue_submitter(issue: dict) -> str:
    user = issue.get("user") if isinstance(issue.get("user"), dict) else {}
    return str(user.get("login") or f"issue-{issue.get('number', 'unknown')}")


def _comment_markdown(result: dict) -> str:
    status = result.get("status", "error")
    if result.get("auto"):
        marker = f"<!-- lesson-review-auto:{result.get('revision_id') or 'none'}:{status} -->"
    else:
        marker = "<!-- lesson-review -->"
    lines = [marker, f"### lesson-review: **{status}**", ""]
    if result.get("auto"):
        lines.append("- mode: `auto-gate` (gate-pass automatic publication; owner ruling 2027-01-02)")
    if result.get("issue"):
        lines.append(f"- issue: #{result['issue']}")
    if result.get("reviewer"):
        lines.append(f"- reviewer: `{result['reviewer']}`")
    if result.get("decision"):
        lines.append(f"- decision: `{result['decision']}`")
    if result.get("path"):
        lines.append(f"- candidate: `{result['path']}`")
    if result.get("revision_id"):
        lines.append(f"- revision: `{result['revision_id']}`")
    if result.get("digest"):
        lines.append(f"- digest: `{result['digest']}`")
    if result.get("override_reason"):
        lines.append(f"- owner override reason: {result['override_reason']}")
    if result.get("reason"):
        lines.append(f"- reason: {result['reason']}")
    bound = result.get("d1_recorded")
    if bound is not None:
        lines.append(f"- D1 revision recorded: `{str(bound).lower()}`")
    verdict = result.get("verdict")
    if isinstance(verdict, dict):
        lines += ["", f"Gate verdict: `{verdict.get('verdict', 'unknown')}`", ""]
        for name, gate in (verdict.get("gates") or {}).items():
            lines.append(f"- `{name}`: {gate.get('status')} ({gate.get('category')})")
    for key in ("note", "refusal", "error"):
        if result.get(key):
            lines += ["", str(result[key])]
    lines += ["", "Decision table: `docs/maintainer/decision-2026-12-27-d1-sole-source.md`"]
    return "\n".join(lines) + "\n"


def _event_authorization(event: dict, issue_number: int) -> tuple[str, str, str, str, str]:
    """Return (decision, reason, override_reason, reviewer, idempotency_scope)."""
    event_name = event.get("event_name") or ""
    if event_name == "issue_comment" or (event.get("comment") and not event.get("inputs")):
        comment = event.get("comment") or {}
        association = str(comment.get("author_association") or "")
        if association not in PRIVILEGED:
            raise ReviewError(
                "not_privileged",
                f"author_association={association!r}; only OWNER/MEMBER/COLLABORATOR can review")
        event_issue = event.get("issue") or {}
        if event_issue.get("number") and int(event_issue["number"]) != int(issue_number):
            raise ReviewError("issue_mismatch", "comment belongs to a different issue")
        parsed = parse_command(comment.get("body") or "")
        reviewer = str((comment.get("user") or {}).get("login") or "")
        if not reviewer:
            raise ReviewError("missing_reviewer", "comment has no user login")
        scope = f"comment:{comment.get('id')}"
        return parsed["decision"], parsed["reason"], parsed["override_reason"], reviewer, scope
    if event_name == "workflow_dispatch" or event.get("inputs") is not None:
        inputs = event.get("inputs") or {}
        decision = str(inputs.get("decision") or "").strip().lower()
        if decision not in ("evaluate", "approve", "reject"):
            raise ReviewError("bad_dispatch", f"unknown decision input: {decision!r}")
        reviewer = str((event.get("sender") or {}).get("login") or "")
        if not reviewer:
            raise ReviewError("missing_reviewer", "dispatch has no sender login")
        scope = f"run:{event.get('run_id') or 'dispatch'}"
        return (decision, str(inputs.get("reason") or ""),
                str(inputs.get("override_reason") or ""), reviewer, scope)
    raise ReviewError("unsupported_event", f"event_name={event_name!r}")


def run_review(event: dict, issue: dict, *, repo: Path = REPO, now: str | None = None,
               fetch_rows=production_fetch_rows, execute_sql=production_execute_sql) -> dict:
    issue_number = int(issue.get("number") or 0)
    if not issue_number:
        raise ReviewError("missing_issue_number", "issue payload has no number")
    decision, reason, override_reason, reviewer, scope = _event_authorization(event, issue_number)
    try:
        evaluated = evaluate_candidate_issue(issue, repo=repo)
    except ReviewError as exc:
        if decision == "reject" and exc.code in ("candidate_not_convertible", "candidate_conflict"):
            # There is no candidate/revision to record in D1, but a moderator rejecting an
            # unconvertible/conflicting issue must still be able to take it out of
            # `pending-review`. The workflow removes the label when it sees queue_exit; nothing
            # is written to D1.
            return {"status": "rejected", "issue": issue_number, "decision": decision,
                    "reviewer": reviewer, "reason": reason, "d1_recorded": False,
                    "queue_exit": "pending-review",
                    "note": (f"{exc.code}: {str(exc).split(': ', 1)[-1]}; "
                             "no D1 revision was recorded. The pending-review label will be removed.")}
        return {"status": "refused", "issue": issue_number, "decision": decision,
                "reviewer": reviewer, "refusal": str(exc)}
    verdict = evaluated["verdict"]
    base = {
        "issue": issue_number,
        "decision": decision,
        "reviewer": reviewer,
        "path": evaluated["path"],
        "revision_id": evaluated["revision_id"],
        "digest": evaluated["digest"],
        "verdict": verdict,
        "override_reason": override_reason,
    }
    if decision == "evaluate":
        return {**base, "status": "evaluated",
                "allowed": approval_policy(verdict, "approve", override_reason)[0]}
    if decision == "reject":
        submitted = submit_revision(
            evaluated["path"], evaluated["text"], _issue_submitter(issue), now=now,
            fetch_rows=fetch_rows, execute_sql=execute_sql)
        decided = decide_revision(
            submitted["revision_id"], reviewer, submitted["digest"],
            f"lesson-review:{issue_number}:{scope}:reject", "reject", reason, now=now,
            fetch_rows=fetch_rows, execute_sql=execute_sql)
        return {**base, "status": "rejected", "submitted": submitted, "decided": decided,
                "d1_recorded": True, "queue_exit": "pending-review"}

    allowed, refusal = approval_policy(verdict, "approve", override_reason)
    if not allowed:
        return {**base, "status": "refused", "refusal": "; ".join(refusal)}
    submitted = submit_revision(
        evaluated["path"], evaluated["text"], _issue_submitter(issue), now=now,
        fetch_rows=fetch_rows, execute_sql=execute_sql)
    decision_reason = reason.strip()
    if override_reason.strip():
        override_note = f"owner override: {override_reason.strip()}"
        decision_reason = f"{decision_reason} | {override_note}" if decision_reason else override_note
    decided = decide_revision(
        submitted["revision_id"], reviewer, submitted["digest"],
        f"lesson-review:{issue_number}:{scope}:approve", "approve", decision_reason, now=now,
        fetch_rows=fetch_rows, execute_sql=execute_sql)
    return {**base, "status": "approved", "submitted": submitted, "decided": decided,
            "d1_recorded": True, "queue_exit": "pending-review"}


def auto_publish_issue(issue: dict, *, repo: Path = REPO, now: str | None = None,
                       fetch_rows=production_fetch_rows, execute_sql=production_execute_sql,
                       verified_corpus_root: Path | str | None = None,
                       reserve: "callable | None" = None) -> dict:
    """Automatically approve + publish a gate-pass candidate to D1.

    Owner ruling 2027-01-02: the 2026-12-29 manual-review gate remains only for candidates the
    service-side gate cannot approve cleanly. A candidate whose verdict has no non-overridable and
    no overrideable findings is submitted and approved here under the audit identity
    ``AUTO_REVIEWER``, bound to the exact revision + digest. Anything the gate flags — or a
    candidate path/id conflict — is left in ``pending-review`` for a human reviewer (who can use
    ``/lesson-review approve override: <reason>`` when the finding is overrideable).
    """
    issue_number = int(issue.get("number") or 0)
    if not issue_number:
        raise ReviewError("missing_issue_number", "issue payload has no number")
    try:
        if verified_corpus_root is not None:
            evaluated = evaluate_candidate_issue(
                issue, repo=repo, verified_corpus_root=verified_corpus_root)
        else:
            evaluated = evaluate_candidate_issue(issue, repo=repo)
    except ReviewError as exc:
        if exc.code == "corpus_snapshot_unavailable":
            # An infrastructure read failure must fail the job red and be retried, never be
            # mistaken for a gate refusal.
            raise
        # Converter/conflict refusals have no revision to approve; leave the issue in
        # pending-review for a human decision (reject is available without a revision).
        return {"status": "refused", "issue": issue_number, "decision": "approve",
                "reviewer": AUTO_REVIEWER, "refusal": str(exc), "auto": True,
                "human_required": True, "d1_recorded": False,
                "note": "Auto-publish refused; left in pending-review for human review."}
    verdict = evaluated["verdict"]
    base = {
        "issue": issue_number,
        "decision": "approve",
        "reviewer": AUTO_REVIEWER,
        "path": evaluated["path"],
        "revision_id": evaluated["revision_id"],
        "digest": evaluated["digest"],
        "verdict": verdict,
        "auto": True,
    }
    allowed, refusal = approval_policy(verdict, "approve", "")
    if not allowed:
        return {**base, "status": "needs_human_review", "d1_recorded": False,
                "human_required": True, "refusal": "; ".join(refusal),
                "queue_exit": "", "note": (
                    "Gate reported risk/overrideable findings; left in pending-review for human "
                    "review.")}
    if reserve is not None and not reserve(evaluated["path"], evaluated["lesson_id"]):
        return {**base, "status": "refused", "d1_recorded": False, "human_required": True,
                "refusal": "candidate path/id was already claimed by another candidate in this "
                           "batch; refusing to overwrite it",
                "note": "Batch path/id collision; left in pending-review for human review."}
    submitted = submit_revision(
        evaluated["path"], evaluated["text"], _issue_submitter(issue), now=now,
        fetch_rows=fetch_rows, execute_sql=execute_sql)
    idempotency_key = f"lesson-review:auto:{issue_number}:{submitted['revision_id']}:approve"
    decided = decide_revision(
        submitted["revision_id"], AUTO_REVIEWER, submitted["digest"], idempotency_key,
        "approve", AUTO_APPROVE_REASON, now=now,
        fetch_rows=fetch_rows, execute_sql=execute_sql)
    return {**base, "status": "published", "submitted": submitted, "decided": decided,
            "d1_recorded": True, "queue_exit": "pending-review"}


def _fetch_issue(repo_slug: str, issue_number: int) -> dict:
    import os
    import subprocess
    env = dict(os.environ)
    r = subprocess.run(
        ["gh", "api", f"repos/{repo_slug}/issues/{issue_number}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=60,
    )
    if r.returncode != 0:
        raise ReviewError("issue_fetch_failed", (r.stderr or r.stdout or "").strip()[:500])
    try:
        return json.loads(r.stdout)
    except ValueError as exc:
        raise ReviewError("issue_fetch_unparseable", str(exc)) from exc


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--event", help="GITHUB_EVENT_PATH JSON file")
    ap.add_argument("--event-name", default="")
    ap.add_argument("--issue-json", help="saved issue payload file")
    ap.add_argument("--issue-number", type=int, default=0)
    ap.add_argument("--repo", default="Ikalus1988/MisakaNet")
    ap.add_argument("--run-id", default="")
    ap.add_argument("--comment-out", help="write the issue comment markdown here")
    ap.add_argument("--auto-publish", action="store_true",
                    help="gate-pass automatic publish (no event/comment authorization; owner ruling 2027-01-02)")
    args = ap.parse_args(argv)
    result: dict
    try:
        if args.auto_publish:
            issue = None
            if args.issue_json:
                issue = json.loads(Path(args.issue_json).read_text(encoding="utf-8"))
            number = args.issue_number or int(issue.get("number") if issue else 0)
            if issue is None:
                if not number:
                    raise ReviewError("missing_issue_number",
                                      "pass --issue-number or --issue-json with --auto-publish")
                issue = _fetch_issue(args.repo, number)
            result = auto_publish_issue(issue)
            if args.comment_out:
                Path(args.comment_out).write_text(_comment_markdown(result), encoding="utf-8")
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result.get("status") != "error" else 1
        event = json.loads(Path(args.event).read_text(encoding="utf-8")) if args.event else {}
        if args.event_name:
            event["event_name"] = args.event_name
        elif args.event and not event.get("event_name"):
            event["event_name"] = "issue_comment" if event.get("comment") else "workflow_dispatch"
        if args.run_id:
            event["run_id"] = args.run_id
        issue = None
        if args.issue_json:
            issue = json.loads(Path(args.issue_json).read_text(encoding="utf-8"))
        number = args.issue_number or int(issue.get("number") if issue else
                                           ((event.get("issue") or {}).get("number") or 0))
        if issue is None:
            if not number:
                raise ReviewError("missing_issue_number", "pass --issue-number or --issue-json")
            issue = _fetch_issue(args.repo, number)
        result = run_review(event, issue)
    except (ReviewError, RemoteD1Error, rev.RevisionError) as exc:
        code = getattr(exc, "code", "error")
        result = {"status": "error", "error_code": code, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001
        result = {"status": "error", "error_code": type(exc).__name__, "error": str(exc)}
    if args.comment_out:
        Path(args.comment_out).write_text(_comment_markdown(result), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status") != "error" else 1


if __name__ == "__main__":
    raise SystemExit(main())
