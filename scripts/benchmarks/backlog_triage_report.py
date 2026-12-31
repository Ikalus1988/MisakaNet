#!/usr/bin/env python3
"""Offline, read-only backlog triage / dry-run report for MisakaNet open issues.

Why this exists (2026-12-18)
----------------------------
The open backlog is not one queue. The 2026-12-18 cleanup plan splits it into four batches and
treats a hard capacity limit as a first-class constraint:

* **Batch 1** - `auto-rejected` intakes (settled decisions; rescue a few, close the rest).
* **Batch 2** - `ready` + `needs-ac` items (convert to a lesson PR, or finish acceptance criteria).
* **Batch 3** - `bounty` + `type:bug` items (dedupe/cluster bounties, reconcile bugs with main).
* **Batch 4** - `question` / `needs-answer` items, **only after** the D1 question status sync.

The capacity limit: `workers/register-proxy-sw.js` reads closed `question` issues through
`QUESTION_BOARD_CLOSED_QUESTION_PAGES = 8` pages (100 per page = **800** issues). Hitting that cap
makes `/question-board` mark itself truncated/degraded and fail closed for unverified rows. The
plan's safety threshold is **strictly below 750** closed `question` issues. Therefore a triage
report must:

1. count the `question` label explicitly, and keep question-family issues (`question`,
   `type:question`, `needs-answer`) **out of the directly-closable cleanup lists**;
2. report the closed-question count and remaining headroom against 750 / 800 when that count is
   supplied (or fetched read-only in live mode);
3. be **dry-run by default and in fact**: this script has no `--apply`, never comments, closes,
   labels, or calls a GitHub write endpoint.

It is deliberately a separate script from `scripts/close_settled_intakes.py`: that script owns
the closure rules and its own budgets, while this one only classifies and reports. Keeping them
apart means a report change can never widen what a closer is allowed to touch.

Input / output
--------------
* Offline input: a JSON (or JSONL) file exported by
  `gh issue list --repo Ikalus1988/MisakaNet --state open --limit 1000 --json ...`.
  Both `gh`'s camelCase fields (`createdAt`) and REST snake_case fields are accepted; only
  `number`, `title`, `labels`, and optionally `url` are used. Non-dict rows, rows without a usable
  `number`, and pull requests are counted and skipped rather than crashing the report.
* Live input: with no `--input`, the script runs the same `gh issue list` **read-only**, and
  fetches the closed `question` count with another read-only `gh issue list`. Offline `--input`
  mode makes **zero** `gh` calls (including zero for the closed count unless a count/file is given).
* Output: Markdown (default) or JSON (`--json`), to stdout or `--out PATH`. The default writes no
  files. `--dry-run` is accepted as an explicit no-op because dry-run is the only mode.

Exit codes: **0** = a report was produced (including an empty input list); **2** = the input could
not be read or was not a valid issue list. An unknown closed-question count is reported as a warning
in the report, not as "zero" and not as a successful headroom check.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path ...
    from console_utf8 import force_utf8_streams
except ImportError:  # ... `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

REPO = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

#: The five cleanup dimensions the 2026-12-18 plan prioritizes. Order is the primary-lane
#: precedence (first matching label wins one suggested action per issue) and the report order.
#: This 5-key contract is stable: alias labels below fold into an existing dimension instead of
#: adding a sixth key.
CATEGORY_LABELS = ("auto-rejected", "ready", "needs-ac", "bounty", "type:bug")

#: Legacy/plain `bug` issues (7 open issues as of 2026-12-18) carry `bug` without `type:bug`.
#: They belong to the `type:bug` cleanup dimension. An issue carrying both labels is counted once.
CATEGORY_LABEL_ALIASES = {
    "type:bug": frozenset({"type:bug", "bug"}),
}
BUG_LABELS = CATEGORY_LABEL_ALIASES["type:bug"]

#: Sub-bucket marker for `auto-rejected` intakes: those carrying it are still inside the 7-day
#: `salvage_expired` rescue window and must not use the direct close rule.
SALVAGE_LABEL = "needs-salvage"

#: `question` is the exact label the Worker's closed-question lookup asks for. The alias labels are
#: kept as a family for protection: closing a `type:question` / `needs-answer` issue directly is
#: still closing a question, even when it would not show up in the `question`-label pagination
#: count.
QUESTION_LABEL = "question"
QUESTION_FAMILY_LABELS = frozenset({"question", "type:question", "needs-answer"})

#: Worker constant `QUESTION_BOARD_CLOSED_QUESTION_PAGES = 8`, 100 issues per page.
QUESTION_BOARD_CLOSED_QUESTION_PAGES = 8
CLOSED_QUESTION_HARD_LIMIT = QUESTION_BOARD_CLOSED_QUESTION_PAGES * 100
#: The cleanup plan's safety threshold: after each batch, closed `question` must stay strictly
#: below 750.
CLOSED_QUESTION_SAFE_THRESHOLD = 750

#: Labels that mean a human/decision owns the issue, so a batch action must not auto-close it.
#: (`ready` / `needs-ac` / `bounty` are actionable batch categories here, not guards.)
GUARD_LABELS = frozenset({"keep", "decision", "needs-human-review", "do-not-merge"})

ACTION_TEXT = {
    "auto-rejected": (
        "batch1: verify the needs-salvage/needs-info window, then close with a reason or rescue "
        "to ready"
    ),
    "ready": (
        "batch2: convert to a lesson PR (intake_lesson_to_file + lesson_gate) or implement, "
        "then close"
    ),
    "needs-ac": (
        "batch2: add runnable acceptance criteria, then retag type:bug/enhancement or close if "
        "stale/duplicate"
    ),
    "bounty": (
        "batch3: dedupe/cluster against existing lessons or bounties; close merged/covered ones"
    ),
    "type:bug": (
        "batch3: reconcile with origin/main; close if fixed/duplicate with a commit/PR link, "
        "else queue"
    ),
    "question": (
        "batch4/question-protected: do not close directly; only after D1 status sync and "
        "closed-question headroom check"
    ),
    "other": "no batch 1-3 rule matched; manual triage / leave open",
}


def labels_of(issue: dict) -> set[str]:
    """Label names from either `gh` (`{"name": ...}`) or string-list shapes; never raises."""
    raw = issue.get("labels")
    if not isinstance(raw, list):
        return set()
    out: set[str] = set()
    for item in raw:
        if isinstance(item, dict):
            name = item.get("name")
        elif isinstance(item, str):
            name = item
        else:
            continue
        if isinstance(name, str):
            name = name.strip()
            if name:
                out.add(name)
    return out


def _number_of(issue: dict) -> int | None:
    raw = issue.get("number")
    if isinstance(raw, bool) or raw is None:
        return None
    try:
        number = int(raw)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _url_of(issue: dict) -> str:
    for key in ("url", "html_url"):
        value = issue.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _headroom_status(closed_count: int | None) -> str:
    if closed_count is None:
        return "unknown"
    if closed_count >= CLOSED_QUESTION_HARD_LIMIT:
        return "blocked"
    if closed_count >= CLOSED_QUESTION_SAFE_THRESHOLD:
        return "warning"
    return "ok"


def category_label_names(category: str) -> frozenset[str]:
    """All raw label names that feed a category dimension (the label itself plus aliases)."""
    return CATEGORY_LABEL_ALIASES.get(category, frozenset({category}))


def matches_category(category: str, labels) -> bool:
    """True when the issue carries any label (or alias) belonging to `category`."""
    return bool(category_label_names(category) & set(labels))


def classify_labels(labels: set[str]) -> dict:
    """Pure classification for one issue's label set.

    Question-family issues are protected first: a mislabelled `auto-rejected + type:question` row
    stays out of the directly-closable list. Among the remaining issues, the first dimension in
    `CATEGORY_LABELS` is the primary lane; aliases (plain `bug` -> `type:bug`) fold into their
    dimension and never double-count. `categories` still records every matched dimension so label
    counts remain non-exclusive and transparent.
    """
    matched = [name for name in CATEGORY_LABELS if matches_category(name, labels)]
    protected = bool(labels & QUESTION_FAMILY_LABELS)
    if protected:
        primary = "question"
    elif matched:
        primary = matched[0]
    else:
        primary = "other"
    guards = sorted(labels & GUARD_LABELS)
    action = ACTION_TEXT[primary]
    if guards:
        action = f"{action} [GUARDED by {', '.join(guards)}: do not auto-close]"
    return {
        "categories": matched,
        "primary_category": primary,
        "protected": protected,
        "protected_reason": "question" if protected else None,
        "guards": guards,
        "suggested_action": action,
    }


def question_protection(records: list[dict], *, closed_question_count: int | None) -> dict:
    """Question label counts and the closed-question pagination-redline status."""
    if closed_question_count is not None:
        if isinstance(closed_question_count, bool) or not isinstance(closed_question_count, int) \
                or closed_question_count < 0:
            raise ValueError("closed_question_count must be a non-negative integer or None")
    question_label_count = sum(1 for r in records if QUESTION_LABEL in r["labels"])
    type_question_count = sum(1 for r in records if "type:question" in r["labels"])
    needs_answer_count = sum(1 for r in records if "needs-answer" in r["labels"])
    family_count = sum(1 for r in records if r["protected"])
    without_question_label = sum(
        1 for r in records if r["protected"] and QUESTION_LABEL not in r["labels"]
    )
    if closed_question_count is None:
        hard_headroom = None
        safe_headroom = None
        projected = None
    else:
        hard_headroom = CLOSED_QUESTION_HARD_LIMIT - closed_question_count
        safe_headroom = CLOSED_QUESTION_SAFE_THRESHOLD - closed_question_count
        projected = closed_question_count + question_label_count
    return {
        "question_label_count": question_label_count,
        "type_question_label_count": type_question_count,
        "needs_answer_label_count": needs_answer_count,
        "question_family_count": family_count,
        "protected_open_count": family_count,
        "protected_without_question_label_count": without_question_label,
        "closed_question_count": closed_question_count,
        "hard_limit": CLOSED_QUESTION_HARD_LIMIT,
        "safe_threshold": CLOSED_QUESTION_SAFE_THRESHOLD,
        "hard_headroom": hard_headroom,
        "safe_headroom": safe_headroom,
        "status": _headroom_status(closed_question_count),
        "projected_closed_question_count": projected,
        "projected_status": _headroom_status(projected),
    }


def analyze(issues: list, *, closed_question_count: int | None = None) -> dict:
    """Classify an open-issue list. Pure and deterministic: no API, no writes, no clock."""
    if not isinstance(issues, list):
        raise ValueError("issues must be a list")
    skipped = {"pull_requests": 0, "non_dict": 0, "invalid": 0}
    records: list[dict] = []
    for raw in issues:
        if not isinstance(raw, dict):
            skipped["non_dict"] += 1
            continue
        if raw.get("pull_request"):
            skipped["pull_requests"] += 1
            continue
        number = _number_of(raw)
        if number is None:
            skipped["invalid"] += 1
            continue
        labels = sorted(labels_of(raw))
        classification = classify_labels(set(labels))
        record = {
            "number": number,
            "title": str(raw.get("title") or ""),
            "url": _url_of(raw),
            "labels": labels,
            **classification,
        }
        records.append(record)
    records.sort(key=lambda r: (r["number"], r["title"], tuple(r["labels"])))

    label_counts = {
        name: sum(1 for r in records if matches_category(name, r["labels"]))
        for name in CATEGORY_LABELS
    }
    primary_counts = {
        name: sum(1 for r in records if r["primary_category"] == name)
        for name in (*CATEGORY_LABELS, "question", "other")
    }
    # Non-exclusive cleanup lists: every non-question issue carrying that label, matching the plan's
    # label dimensions. A multi-label issue appears in each matching list, but `cleanup_total`
    # counts unique issues and each record still has one `primary_category` / suggested action.
    cleanup = {
        name: [r for r in records if not r["protected"] and matches_category(name, r["labels"])]
        for name in CATEGORY_LABELS
    }
    cleanup_by_primary = {
        name: [r for r in records if r["primary_category"] == name and not r["protected"]]
        for name in CATEGORY_LABELS
    }
    category_protected_counts = {
        name: sum(1 for r in records if r["protected"] and matches_category(name, r["labels"]))
        for name in CATEGORY_LABELS
    }
    cleanup_total = sum(
        1 for r in records if not r["protected"] and r["categories"]
    )
    question_protected = [r for r in records if r["protected"]]
    other = [r for r in records if r["primary_category"] == "other"]
    protection = question_protection(records, closed_question_count=closed_question_count)

    # Plain `bug` vs `type:bug` composition over ALL examined issues (including question-protected).
    # Union count (`total`) counts an issue with both labels once; the three buckets are disjoint.
    type_bug_only = sum(
        1 for r in records if "type:bug" in r["labels"] and "bug" not in r["labels"]
    )
    bug_only = sum(
        1 for r in records if "bug" in r["labels"] and "type:bug" not in r["labels"]
    )
    both_bug_labels = sum(
        1 for r in records if "bug" in r["labels"] and "type:bug" in r["labels"]
    )
    bug_label_breakdown = {
        "type_bug_only": type_bug_only,
        "bug_only": bug_only,
        "both": both_bug_labels,
        "total": type_bug_only + bug_only + both_bug_labels,
    }

    # `auto-rejected` needs-salvage sub-buckets. The two lists are restricted to the non-question
    # cleanup list (disjoint union == cleanup["auto-rejected"]); question-protected rows only feed
    # the protected_* counts and must never leak into a closable sub-bucket.
    cleanup_auto_rejected = cleanup["auto-rejected"]
    with_salvage = [r for r in cleanup_auto_rejected if SALVAGE_LABEL in r["labels"]]
    without_salvage = [r for r in cleanup_auto_rejected if SALVAGE_LABEL not in r["labels"]]
    protected_auto_rejected = [
        r for r in records if r["protected"] and matches_category("auto-rejected", r["labels"])
    ]
    auto_rejected_subbuckets = {
        "with_needs_salvage": with_salvage,
        "without_needs_salvage": without_salvage,
        "counts": {
            "cleanup_with_needs_salvage": len(with_salvage),
            "cleanup_without_needs_salvage": len(without_salvage),
            "protected_with_needs_salvage": sum(
                1 for r in protected_auto_rejected if SALVAGE_LABEL in r["labels"]
            ),
            "protected_without_needs_salvage": sum(
                1 for r in protected_auto_rejected if SALVAGE_LABEL not in r["labels"]
            ),
        },
    }
    warnings: list[str] = []

    if closed_question_count is None:
        warnings.append(
            "未提供已关闭 question 计数：无法核验 800 条分页红线余量"
            "（传 --closed-question-count 或 --closed-questions-file）"
        )
    if protection["status"] == "blocked":
        warnings.append(
            f"已关闭 question {closed_question_count} >= 硬上限 {CLOSED_QUESTION_HARD_LIMIT}："
            "/question-board 分页可能截断，禁止任何关单，先做 D1 状态同步"
        )
    elif protection["status"] == "warning":
        warnings.append(
            f"已关闭 question {closed_question_count} >= "
            f"安全阈值 {CLOSED_QUESTION_SAFE_THRESHOLD}：余量不足，先做 D1 状态同步"
        )
    if protection["projected_status"] == "blocked":
        warnings.append(
            f"若关闭全部 {protection['question_label_count']} 条 open question，"
            f"预计已关闭 {protection['projected_closed_question_count']} >= "
            f"{CLOSED_QUESTION_HARD_LIMIT}：严禁把 question 混入批次 1-3"
        )
    elif protection["projected_status"] == "warning":
        warnings.append(
            f"若关闭全部 open question，预计已关闭 "
            f"{protection['projected_closed_question_count']} >= {CLOSED_QUESTION_SAFE_THRESHOLD}："
            "question 只能走批次 4 且先做 D1 状态同步"
        )
    if protection["protected_without_question_label_count"]:
        warnings.append(
            f"{protection['protected_without_question_label_count']} 条 issue 带 "
            "type:question/needs-answer 但不带 question 标签，已按 question 家族保护"
        )
    guarded = sum(1 for rows in cleanup_by_primary.values() for r in rows if r["guards"])
    if guarded:
        warnings.append(
            f"{guarded} 条清理候选带硬保护标签（{', '.join(sorted(GUARD_LABELS))}），"
            "已标注不得自动关单"
        )
    if skipped["non_dict"] or skipped["invalid"]:
        warnings.append(
            f"跳过 {skipped['non_dict']} 条非 dict 记录、{skipped['invalid']} 条缺/非法 number 记录"
        )

    return {
        "schema_version": 1,
        "mode": "dry-run",
        "read_only": True,
        "examined": len(records),
        "skipped": skipped,
        "category_label_counts": label_counts,
        "category_protected_counts": category_protected_counts,
        "cleanup_label_totals": {name: len(rows) for name, rows in cleanup.items()},
        "primary_category_counts": primary_counts,
        "cleanup": cleanup,
        "cleanup_by_primary": cleanup_by_primary,
        "cleanup_total": cleanup_total,
        "bug_label_breakdown": bug_label_breakdown,
        "auto_rejected_subbuckets": auto_rejected_subbuckets,
        "question_protected": question_protected,
        "other": other,
        "question_protection": protection,
        "warnings": warnings,
        "issues": records,
    }


def format_markdown(result: dict) -> str:
    """Human-readable Markdown summary. No emoji/exotic glyphs: survives a GBK console."""
    skipped = result["skipped"]
    prot = result["question_protection"]
    lines: list[str] = []
    lines.append("# MisakaNet backlog triage report (dry-run)")
    lines.append("")
    lines.append(
        "- mode: **dry-run / read-only** (no GitHub writes, no issue closed, no label changed)"
    )
    lines.append(f"- repo: `{result.get('repo', REPO)}`")
    lines.append(f"- input: {result.get('input', '(in-memory)')}")
    lines.append(
        f"- open issues examined: **{result['examined']}** "
        f"(pull requests skipped: {skipped['pull_requests']}; "
        f"non-dict skipped: {skipped['non_dict']}; invalid skipped: {skipped['invalid']})"
    )
    lines.append("")
    lines.append("## Category counts (label dimensions, non-exclusive)")
    lines.append("")
    lines.append(
        "| label | label count | question-protected | cleanup list count | primary lane count "
        "| suggested batch |"
    )
    lines.append("|---|---:|---:|---:|---:|---|")
    for name in CATEGORY_LABELS:
        lines.append(
            f"| `{name}` | {result['category_label_counts'][name]} | "
            f"{result['category_protected_counts'][name]} | "
            f"{result['cleanup_label_totals'][name]} | "
            f"{result['primary_category_counts'][name]} | {ACTION_TEXT[name]} |"
        )
    lines.append("")
    lines.append(
        "Note: one issue can carry several labels; `label count` counts each label independently, "
        "and each cleanup list below is that label dimension after excluding question-protected "
        "issues (so a multi-label issue appears in more than one list, while `cleanup_total` "
        "counts unique issues). `primary lane count` gives each non-question issue exactly one "
        "suggested "
        f"action using precedence `{' > '.join(CATEGORY_LABELS)}`."
    )
    lines.append("")
    bug = result["bug_label_breakdown"]
    lines.append("### `type:bug` / plain `bug` label breakdown (all examined issues)")
    lines.append("")
    lines.append(f"- `type:bug` only: **{bug['type_bug_only']}**")
    lines.append(f"- plain `bug` only: **{bug['bug_only']}**")
    lines.append(f"- both `type:bug` and `bug`: **{bug['both']}**")
    lines.append(
        f"- bug-family union (no double count): **{bug['total']}** "
        f"(non-question cleanup list: {result['cleanup_label_totals']['type:bug']})"
    )
    lines.append(
        "- note: plain `bug` folds into the `type:bug` dimension; an issue with both labels is "
        "counted once in every count/list above."
    )
    lines.append("")
    lines.append("## Question protection (closed-question 800 pagination redline)")
    lines.append("")
    lines.append(f"- open `question` label: **{prot['question_label_count']}**")
    lines.append(f"- open `type:question` label: {prot['type_question_label_count']}")
    lines.append(f"- open `needs-answer` label: {prot['needs_answer_label_count']}")
    lines.append(
        f"- open question-family union (protected from direct close): "
        f"**{prot['question_family_count']}**"
    )
    lines.append(
        f"- protected without the exact `question` label: "
        f"{prot['protected_without_question_label_count']}"
    )
    closed = prot["closed_question_count"]
    lines.append(f"- closed `question` count: **{closed if closed is not None else 'UNKNOWN'}**")
    lines.append(
        f"- hard limit: {prot['hard_limit']} "
        f"(`QUESTION_BOARD_CLOSED_QUESTION_PAGES={QUESTION_BOARD_CLOSED_QUESTION_PAGES}` x 100)"
    )
    lines.append(
        f"- safe threshold: < {prot['safe_threshold']} (closed `question` must stay strictly below)"
    )
    lines.append(
        f"- headroom to hard limit (800 - closed): "
        f"{prot['hard_headroom'] if prot['hard_headroom'] is not None else 'UNKNOWN'}"
    )
    lines.append(
        f"- headroom to safe threshold (750 - closed): "
        f"{prot['safe_headroom'] if prot['safe_headroom'] is not None else 'UNKNOWN'}"
    )
    lines.append(f"- status: **{prot['status']}**")
    if prot["projected_closed_question_count"] is not None:
        lines.append(
            f"- projection if all open `question`-labelled issues were closed: "
            f"{prot['projected_closed_question_count']} "
            f"(status: {prot['projected_status']})"
        )
    lines.append(
        "- rule: question-family issues are excluded from the direct-close cleanup lists below; "
        "do not mix them into batch 1-3. Batch 4 only after D1 status sync and headroom check."
    )
    lines.append("")
    lines.append("## Non-question cleanup list (priority batches)")
    lines.append("")
    lines.append(
        f"- unique non-question target issues: **{result['cleanup_total']}**"
    )
    lines.append("")
    for name in CATEGORY_LABELS:
        rows = result["cleanup"][name]
        lines.append(
            f"### `{name}` (cleanup list: {len(rows)}; label count: "
            f"{result['category_label_counts'][name]}; protected: "
            f"{result['category_protected_counts'][name]})"
        )
        lines.append(f"Suggested action: {ACTION_TEXT[name]}")
        if name == "auto-rejected":
            sub = result["auto_rejected_subbuckets"]
            counts = sub["counts"]
            lines.append(
                f"Sub-buckets (cleanup only): with `{SALVAGE_LABEL}` = "
                f"**{counts['cleanup_with_needs_salvage']}**, without `{SALVAGE_LABEL}` = "
                f"**{counts['cleanup_without_needs_salvage']}**; question-protected counts: "
                f"with `{SALVAGE_LABEL}` = {counts['protected_with_needs_salvage']}, "
                f"without = {counts['protected_without_needs_salvage']}"
            )
            lines.append(
                f"Rule: `with_needs_salvage` entries are still inside the 7-day `salvage_expired` "
                f"rescue window before close; `without_needs_salvage` entries carry no salvage hold "
                f"and follow the direct `auto-rejected` rule. Question-protected rows are never "
                f"placed in the cleanup sub-buckets."
            )
        lines.append("")
        if not rows:
            lines.append("(none)")
        for row in rows:
            labels = ", ".join(row["labels"]) or "(none)"
            lines.append(f"- #{row['number']} [{labels}] {row['title']}")
            lines.append(f"  - suggested: {row['suggested_action']}")
        lines.append("")
    lines.append("## Question-protected list (do not close directly)")
    lines.append("")
    lines.append(f"- count: **{len(result['question_protected'])}**")
    lines.append(f"- suggested action: {ACTION_TEXT['question']}")
    lines.append("")
    if not result["question_protected"]:
        lines.append("(none)")
    for row in result["question_protected"]:
        labels = ", ".join(row["labels"]) or "(none)"
        lines.append(f"- #{row['number']} [{labels}] {row['title']}")
        lines.append(f"  - suggested: {row['suggested_action']}")
    lines.append("")
    lines.append("## Other open issues (no batch 1-3 rule matched)")
    lines.append("")
    lines.append(f"- count: **{len(result['other'])}**")
    lines.append(f"- suggested action: {ACTION_TEXT['other']}")
    lines.append("")
    if not result["other"]:
        lines.append("(none)")
    for row in result["other"]:
        labels = ", ".join(row["labels"]) or "(none)"
        lines.append(f"- #{row['number']} [{labels}] {row['title']}")
        lines.append(f"  - suggested: {row['suggested_action']}")
    if result["warnings"]:
        lines.append("")
        lines.append("## Warnings")
        lines.append("")
        for warning in result["warnings"]:
            lines.append(f"- {warning}")
    lines.append("")
    return "\n".join(lines)


def _gh(*args: str) -> subprocess.CompletedProcess:
    """Read-only `gh` invocation. No caller in this script passes a write method/field."""
    return subprocess.run(
        ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )


def fetch_open_issues(repo: str = REPO) -> list:
    """Read open issues via `gh issue list` (read-only)."""
    proc = _gh(
        "issue", "list", "--repo", repo, "--state", "open", "--limit", "1000",
        "--json", "number,title,labels,state,createdAt,updatedAt,url",
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[:300] or "gh issue list failed")
    if not proc.stdout.strip():
        raise RuntimeError("gh issue list returned empty output (not an empty backlog)")
    data = json.loads(proc.stdout)
    if not isinstance(data, list):
        raise RuntimeError("gh issue list did not return a JSON list")
    return data


def fetch_closed_question_count(repo: str = REPO) -> int | None:
    """Read-only count of closed `question` issues, or None when the read fails."""
    proc = _gh(
        "issue", "list", "--repo", repo, "--state", "closed", "--label", QUESTION_LABEL,
        "--limit", "1000", "--json", "number",
    )
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, list):
        return None
    return len(data)


def _read_text(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _parse_json_or_jsonl(text: str):
    stripped = text.strip()
    if not stripped:
        raise ValueError("input is empty (an unreadable file is not an empty backlog)")
    if stripped.startswith("["):
        data = json.loads(stripped)
        if not isinstance(data, list):
            raise ValueError("expected a JSON list of issues")
        return data
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        rows = []
        for line_no, line in enumerate(stripped.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSON on line {line_no}: {exc}") from exc
        return rows
    return data


def load_issues(path: str) -> list:
    data = _parse_json_or_jsonl(_read_text(path))
    if isinstance(data, dict):
        if isinstance(data.get("issues"), list):
            return data["issues"]
        if "number" in data:
            return [data]
        raise ValueError("JSON object input must contain an 'issues' list")
    if isinstance(data, list):
        return data
    raise ValueError("expected a JSON list of issues")


def load_closed_question_count(path: str) -> int:
    data = _parse_json_or_jsonl(_read_text(path))
    if isinstance(data, list):
        return len(data)
    if isinstance(data, dict):
        for key in ("closed_question_count", "count", "total"):
            value = data.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        if isinstance(data.get("issues"), list):
            return len(data["issues"])
    raise ValueError("closed-questions file must be a list or carry a non-negative count")


def _non_negative(value: str) -> int:
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, got {number}")
    return number


def build_report(issues: list, *, repo: str = REPO, input_label: str = "(in-memory)",
                 closed_question_count: int | None = None) -> dict:
    result = analyze(issues, closed_question_count=closed_question_count)
    result["repo"] = repo
    result["input"] = input_label
    return result


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(
        description="Offline read-only backlog triage report "
                    "(dry-run only; never writes to GitHub)",
    )
    parser.add_argument(
        "--input", "--jsonl", "--from-file", dest="input", metavar="PATH",
        help="read open issues from a local JSON/JSONL export instead of calling gh",
    )
    parser.add_argument(
        "--repo", default=REPO, metavar="OWNER/REPO",
        help=f"repository for read-only live gh calls (default {REPO})",
    )
    parser.add_argument(
        "--closed-question-count", type=_non_negative, default=None, metavar="N",
        help="known count of closed issues carrying the `question` label (for headroom)",
    )
    parser.add_argument(
        "--closed-questions-file", default=None, metavar="PATH",
        help="JSON list (or object with a count/issues list) of closed `question` issues",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of Markdown")
    parser.add_argument(
        "--out", default=None, metavar="PATH", help="write output to PATH instead of stdout"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="explicit dry-run (default and only mode; this script never writes to GitHub)",
    )
    args = parser.parse_args(argv)
    if args.closed_question_count is not None and args.closed_questions_file:
        parser.error("--closed-question-count and --closed-questions-file are mutually exclusive")

    try:
        if args.input:
            issues = load_issues(args.input)
            input_label = args.input
        else:
            issues = fetch_open_issues(args.repo)
            input_label = (
                f"gh issue list --repo {args.repo} --state open --limit 1000 --json "
                "number,title,labels,state,createdAt,updatedAt,url (read-only)"
            )
        closed_count = args.closed_question_count
        if args.closed_questions_file:
            closed_count = load_closed_question_count(args.closed_questions_file)
        if closed_count is None and not args.input:
            closed_count = fetch_closed_question_count(args.repo)
        result = build_report(
            issues, repo=args.repo, input_label=input_label, closed_question_count=closed_count
        )
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"无法读取 issue 列表：{exc}", file=sys.stderr)
        print("没有拿到可用的输入，因此这次不能当成「空积压 / 没有可清理项」。", file=sys.stderr)
        return 2

    text = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) \
        if args.json else format_markdown(result)
    if args.out:
        out_path = Path(args.out)
        if out_path.parent and not out_path.parent.exists():
            out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    else:
        print(text if text.endswith("\n") else text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
