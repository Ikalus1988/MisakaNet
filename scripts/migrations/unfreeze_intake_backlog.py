#!/usr/bin/env python3
"""Unfreeze backlog hygiene for intake issues left in the corpus `pending-review` queue.

Owner ruling (2026-12-29, ``docs/maintainer/decision-2026-12-27-d1-sole-source.md``):
during ``CORPUS_FREEZE=1`` intake keeps filing issues and its response contract keeps
``status: pending_review``; after unfreezing, the backlog is cleared first and an intake that has
been waiting in ``pending-review`` for **more than 7 days** moves to ``needs-human-review`` so it
is visible to a maintainer instead of sitting silently in the machine queue.

This script is the small deterministic helper for that ruling:

* **dry-run by default** — it only reads issues and prints the plan;
* ``--apply`` refuses while ``CORPUS_FREEZE == "1"`` (the freeze is still active);
* the transition is one issue edit: add ``needs-human-review`` and remove ``pending-review``;
* questions (``question`` / ``type:question`` / ``needs-answer``) are never swept into
  ``needs-human-review`` — the owner policy moved questions out of the human queue on
  2026-10-17, and re-absorbing them is the exact defect this guard avoids;
* an issue already carrying ``needs-human-review`` is left alone (idempotent);
* the clock is the issue's own ``createdAt`` in offline mode (and any explicit
  ``_pending_review_label_age_days`` injected by a caller when it has the label timeline);
* the plan is capped (``--limit``, default 50), oldest first, and rows over the cap are listed as
  ``deferred_over_limit`` — a cap is a budget, not a silent filter.

Usage:
    python3 scripts/migrations/unfreeze_intake_backlog.py                  # read-only live plan
    python3 scripts/migrations/unfreeze_intake_backlog.py --json           # machine-readable plan
    python3 scripts/migrations/unfreeze_intake_backlog.py --input rows.json  # offline fixture mode (zero gh calls)
    CORPUS_FREEZE=1 python3 scripts/migrations/unfreeze_intake_backlog.py --apply   # refused (exit 2)
    python3 scripts/migrations/unfreeze_intake_backlog.py --apply          # apply the bounded plan

Exit codes: 0 = plan produced (including empty); 2 = input unreadable or apply refused.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path ...
    from console_utf8 import force_utf8_streams
except ImportError:  # ... `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

REPO_DEFAULT = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

PENDING_LABEL = "pending-review"
ESCALATE_LABEL = "needs-human-review"
INTAKE_LABELS = frozenset({"intake", "mcp-intake", "lesson-submission"})
QUESTION_FAMILY_LABELS = frozenset({"question", "type:question", "needs-answer"})
DEFAULT_MAX_AGE_DAYS = 7
DEFAULT_LIMIT = 50


class ReadError(RuntimeError):
    """The issue list could not be read; never render that as an empty backlog."""


def labels_of(issue: dict) -> set[str]:
    raw = issue.get("labels")
    if not isinstance(raw, list):
        return set()
    out: set[str] = set()
    for item in raw:
        if isinstance(item, dict) and item.get("name"):
            out.add(str(item["name"]))
        elif isinstance(item, str):
            out.add(item)
    return out


def parse_time(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def plan_backlog(
    issues: list[dict],
    *,
    now: datetime | None = None,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    limit: int = DEFAULT_LIMIT,
) -> dict:
    """Pure plan: which ``pending-review`` issues are older than ``max_age_days``.

    Only open, non-PR issues carrying ``pending-review`` are considered. The rule is strictly
    ``age > max_age_days`` (a 7-day-old issue is still inside its window). Candidates are ordered
    oldest first and capped at ``limit``; anything over the cap is reported, never dropped.
    """
    if max_age_days < 0:
        raise ValueError("max_age_days must be non-negative")
    if limit < 0:
        raise ValueError("limit must be non-negative")
    now = now or datetime.now(UTC)
    skipped = {
        "closed": 0,
        "pull_request": 0,
        "already_human_review": 0,
        "question_family": 0,
        "unknown_age": 0,
        "not_pending_review": 0,
        "not_intake": 0,
    }
    pending: list[dict] = []
    for issue in issues:
        if not isinstance(issue, dict):
            continue
        if issue.get("pull_request"):
            skipped["pull_request"] += 1
            continue
        if str(issue.get("state") or "open").lower() == "closed":
            skipped["closed"] += 1
            continue
        labels = labels_of(issue)
        if PENDING_LABEL not in labels:
            skipped["not_pending_review"] += 1
            continue
        if ESCALATE_LABEL in labels:
            skipped["already_human_review"] += 1
            continue
        if labels & QUESTION_FAMILY_LABELS:
            skipped["question_family"] += 1
            continue
        title = str(issue.get("title") or "")
        if not (labels & INTAKE_LABELS or title.startswith(("[Intake]", "[Lesson]"))):
            skipped["not_intake"] += 1
            continue
        created = parse_time(issue.get("createdAt") or issue.get("created_at"))
        age_days = None
        if created is not None:
            age_days = (now - created).total_seconds() / 86400.0
        injected_age = issue.get("_pending_review_label_age_days")
        if isinstance(injected_age, (int, float)):
            age_days = float(injected_age)
        if age_days is None:
            skipped["unknown_age"] += 1
            continue
        number = int(issue["number"])
        pending.append({
            "number": number,
            "title": title,
            "created_at": created.strftime("%Y-%m-%dT%H:%M:%SZ") if created else None,
            "age_days": age_days,
            "labels": sorted(labels),
            "action": f"add {ESCALATE_LABEL}; remove {PENDING_LABEL}",
        })
    # Oldest first: the cap spends one edit per oldest issue, never on the freshest ones.
    due_all = sorted(
        [row for row in pending if row["age_days"] > max_age_days],
        key=lambda row: (-row["age_days"], row["number"]),
    )
    due = due_all[:limit]
    return {
        "examined": sum(1 for issue in issues if isinstance(issue, dict)),
        "pending_review_total": len(pending),
        "due": due,
        "due_count": len(due_all),
        "applied_count": len(due),
        "deferred_over_limit": due_all[limit:],
        "within_window": sum(1 for row in pending if row["age_days"] <= max_age_days),
        "max_age_days": max_age_days,
        "limit": limit,
        "skipped": skipped,
    }


def _gh_json(args: list[str]) -> str:
    try:
        proc = subprocess.run(
            ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60,
        )
    except Exception as exc:  # noqa: BLE001
        raise ReadError(f"gh invocation failed: {exc}") from exc
    if proc.returncode != 0:
        raise ReadError((proc.stderr or proc.stdout or "").strip()[:500])
    return proc.stdout


def load_live_issues(repo: str) -> list[dict]:
    raw = _gh_json([
        "issue", "list", "--repo", repo, "--state", "open",
        "--label", PENDING_LABEL, "--limit", "500",
        "--json", "number,title,state,createdAt,labels,url",
    ])
    try:
        data = json.loads(raw or "[]")
    except ValueError as exc:
        raise ReadError(f"gh issue list returned unparseable JSON: {exc}") from exc
    if not isinstance(data, list):
        raise ReadError("gh issue list returned a non-list payload")
    return data


def load_offline_issues(path: str) -> list[dict]:
    text = open(path, encoding="utf-8").read().strip()
    if not text:
        raise ReadError("input file is empty")
    try:
        if text.lstrip().startswith("["):
            data = json.loads(text)
            if not isinstance(data, list):
                raise ReadError("input JSON must be a list of issues")
            return data
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    except ValueError as exc:
        raise ReadError(f"input is not valid JSON/JSONL: {exc}") from exc


def apply_plan(plan: dict, *, freeze_value: str | None,
               write_freeze_value: str | None = None,
               editor=None) -> list[dict]:
    """Apply the bounded plan; refuses while either writeback freeze is active."""
    if str(freeze_value or "") == "1" or str(write_freeze_value or "") == "1":
        raise ReadError(
            "CORPUS_FREEZE=1 / CORPUS_WRITE_FREEZE=1 — the freeze is still active; refusing to move "
            "the intake backlog. Delete the repository variable first, then re-run.")
    editor = editor or _gh_edit
    applied = []
    for row in plan.get("due") or []:
        editor(row["number"], ESCALATE_LABEL, PENDING_LABEL)
        applied.append({"number": row["number"], "action": row["action"]})
    return applied


def _gh_edit(issue_number: int, add_label: str, remove_label: str, *,
             repo: str | None = None) -> None:
    args = ["issue", "edit", str(issue_number), "--repo", repo or REPO_DEFAULT,
            "--add-label", add_label, "--remove-label", remove_label]
    proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=60)
    if proc.returncode != 0:
        raise ReadError(
            f"gh issue edit #{issue_number} failed: {(proc.stderr or proc.stdout or '').strip()[:300]}")


def render_markdown(plan: dict) -> str:
    lines = [
        "# Unfreeze intake backlog plan (dry-run by default)",
        "",
        f"- examined: **{plan['examined']}** open issue row(s)",
        f"- waiting in `{PENDING_LABEL}`: **{plan['pending_review_total']}**",
        f"- due (age > {plan['max_age_days']}d): **{plan['due_count']}** · "
        f"planned this run: **{plan['applied_count']}** (cap {plan['limit']})",
        f"- within window (age <= {plan['max_age_days']}d): **{plan['within_window']}**",
    ]
    skipped = ", ".join(f"{k}={v}" for k, v in sorted(plan["skipped"].items()) if v)
    if skipped:
        lines.append(f"- skipped: {skipped}")
    if plan["due"]:
        lines += ["", "## Planned transitions (oldest first)", "",
                  "| Issue | Age (days) | Title |", "|---|---:|---|"]
        for row in plan["due"]:
            title = str(row["title"]).replace("|", "\\|")[:70]
            lines.append(f"| #{row['number']} | {row['age_days']:.1f} | {title} |")
    else:
        lines += ["", "No `pending-review` issue is older than the window — nothing to move."]
    if plan["deferred_over_limit"]:
        lines += ["", f"## Deferred over cap ({len(plan['deferred_over_limit'])})", ""]
        lines += [f"- #{row['number']} ({row['age_days']:.1f}d)"
                  for row in plan["deferred_over_limit"]]
    lines += ["", "Apply only after the writeback freeze is removed (`CORPUS_FREEZE` / "
              "`CORPUS_WRITE_FREEZE` unset/delete) and with an explicit `--apply`. This script never "
              "closes issues or edits lesson corpus rows."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--repo", default=REPO_DEFAULT)
    ap.add_argument("--input", help="offline JSON/JSONL issue list (zero gh calls)")
    ap.add_argument("--json", action="store_true", help="machine-readable plan")
    ap.add_argument("--apply", action="store_true", help="apply label transitions (requires unfrozen)")
    ap.add_argument("--max-age-days", type=int, default=DEFAULT_MAX_AGE_DAYS)
    ap.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    ap.add_argument("--now", help="ISO timestamp for reproducible plans (default: now UTC)")
    args = ap.parse_args(argv)
    try:
        issues = load_offline_issues(args.input) if args.input else load_live_issues(args.repo)
        now = parse_time(args.now) or datetime.now(UTC)
        plan = plan_backlog(issues, now=now, max_age_days=args.max_age_days, limit=args.limit)
        if args.apply:
            applied = apply_plan(
                plan, freeze_value=os.environ.get("CORPUS_FREEZE"),
                write_freeze_value=os.environ.get("CORPUS_WRITE_FREEZE"),
                editor=lambda number, add, remove: _gh_edit(
                    number, add, remove, repo=args.repo))
            plan["applied"] = applied
        if args.json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            print(render_markdown(plan))
            if args.apply:
                print(f"\nApplied {len(plan['applied'])} transition(s).")
        return 0
    except ReadError as exc:
        print(f"unfreeze_intake_backlog: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
