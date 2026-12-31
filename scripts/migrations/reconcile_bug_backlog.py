#!/usr/bin/env python3
"""Offline, strictly read-only bug backlog reconciliation for MisakaNet (D7-Gap2).

The open backlog carries both `type:bug` and legacy `bug` issues. Deciding whether an open bug
was already fixed on `origin/main` used to mean reading `git log` by hand. This script produces
a deterministic, reviewable candidate list and never changes GitHub state on its own:

* **likely_fixed** - a commit subject/body contains an explicit closing reference to this repo:
  `Fixes #N`, `Closes Ikalus1988/MisakaNet#N`, `Resolves: #N, #M`, ... .
* **mentioned_only** - a commit only mentions `#N` (or an own-repo issue URL) without a closing
  keyword. This is a lead for human review, never proof that the issue is fixed.
* **unmatched** - no commit reference at all.

False-positive guards built in:

* Cross-repository references (`other/repo#N`, non-own issue URLs) are ignored completely.
* Squash-merge PR tails at the end of a subject, `(#N)`, are stripped before scanning so a PR
  number is never confused with an issue number.
* Reference boundaries reject fragments inside words (`abc#12`, `#12abc`, `owner/repo#12`).
* Protected labels (`keep`, `decision`, `needs-human-review`, `do-not-merge`) and the question
  family (`question`, `type:question`, `needs-answer`) mark an issue `guarded=True`; even with
  `likely_fixed` evidence the suggested action forbids automatic closing.

Inputs and offline guarantee
---------------------------
* `--issues PATH` reads a JSON array (or JSONL) exported from
  `gh issue list ... --json number,title,labels,url,createdAt,state`, or REST-shaped objects
  (`html_url`, `created_at`). `--git-log PATH` reads commit records as a JSON array of
  `{"sha","subject","body","date"}` or as delimited `git log` text with the format
  `%H%x1f%aI%x1f%s%x1f%b%x1e`.
* When both `--issues` and `--git-log` are supplied, the script makes **zero** `gh`/`git`
  subprocess calls and zero network calls. Otherwise it falls back to read-only
  `gh issue list --state open` and/or local read-only `git log` in `--repo-dir` at `--ref`.
* Output is Markdown by default or JSON with `--json`, to stdout unless `--out PATH` is given.
  The default writes no files. `--dry-run` is accepted as an explicit no-op.

Exit codes: 0 = report produced (including empty input or zero matches); 2 = an input file was
unreadable or malformed (bad JSON, wrong top-level shape, bad delimited log, failed live read).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path ...
    from console_utf8 import force_utf8_streams, utf8_env
except ImportError:  # ... `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams, utf8_env  # type: ignore[no-redef]

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
REPO_SLUG = "Ikalus1988/MisakaNet"

BUG_LABELS = frozenset({"type:bug", "bug"})
GUARD_LABELS = frozenset({"keep", "decision", "needs-human-review", "do-not-merge"})
QUESTION_FAMILY_LABELS = frozenset({"question", "type:question", "needs-answer"})

GUARDED_ACTION = "DO NOT auto-close (guarded/question-protected); manual review required"
ACTION_LIKELY_FIXED = "review commit/PR evidence, then close with link after manual verification"
ACTION_MENTIONED_ONLY = "manual review: mentioned only (not closing evidence); do not treat as fixed"
ACTION_UNMATCHED = "keep open / queue for manual triage"

DELIMITED_LOG_FORMAT = "%H%x1f%aI%x1f%s%x1f%b%x1e"


class InputError(Exception):
    """An input could not be read or was structurally invalid (maps to exit code 2)."""


def _labels_of(issue: dict) -> list[str]:
    """Label names from `gh` (`{"name": ...}`) or string-list shapes; never raises."""
    raw = issue.get("labels")
    if not isinstance(raw, list):
        return []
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
    return sorted(out)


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


def _is_pull_request(raw: dict) -> bool:
    if raw.get("pull_request"):
        return True
    if raw.get("isPullRequest"):
        return True
    url = _url_of(raw)
    return "/pull/" in url


def _read_json_or_jsonl(path: Path, label: str) -> list:
    """Read a JSON array or JSONL file. Top-level non-list JSON is an input error."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"{label}: cannot read {path}: {exc}") from exc
    if not text.strip():
        raise InputError(f"{label}: input is empty (an unreadable file is not an empty list)")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        rows: list = []
        for lineno, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                rows.append(json.loads(stripped))
            except json.JSONDecodeError as exc:
                raise InputError(f"{label}: invalid JSON on line {lineno}: {exc.msg}") from exc
        return rows
    if not isinstance(data, list):
        raise InputError(f"{label}: top-level JSON must be a list (or JSONL records)")
    return data


def normalize_issues(raw_rows: list) -> tuple[list[dict], dict]:
    """Filter to open bug-family issues and count everything skipped."""
    skipped = {
        "non_dict": 0,
        "pull_requests": 0,
        "invalid_number": 0,
        "closed": 0,
        "non_bug": 0,
    }
    records: list[dict] = []
    for raw in raw_rows:
        if not isinstance(raw, dict):
            skipped["non_dict"] += 1
            continue
        if _is_pull_request(raw):
            skipped["pull_requests"] += 1
            continue
        number = _number_of(raw)
        if number is None:
            skipped["invalid_number"] += 1
            continue
        state = raw.get("state")
        if isinstance(state, str) and state.strip().lower() == "closed":
            skipped["closed"] += 1
            continue
        labels = _labels_of(raw)
        if not (set(labels) & BUG_LABELS):
            skipped["non_bug"] += 1
            continue
        records.append({
            "number": number,
            "title": str(raw.get("title") or ""),
            "url": _url_of(raw),
            "labels": labels,
        })
    records.sort(key=lambda r: (r["number"], r["title"], tuple(r["labels"])))
    return records, skipped


def _normalize_commit_rows(raw_rows: list, label: str) -> list[dict]:
    commits: list[dict] = []
    for index, row in enumerate(raw_rows, 1):
        if not isinstance(row, dict):
            raise InputError(f"{label}: commit record #{index} must be an object")
        commits.append({
            "sha": str(row.get("sha") or ""),
            "subject": str(row.get("subject") or ""),
            "body": str(row.get("body") or ""),
            "date": str(row.get("date") or ""),
        })
    return commits


def _parse_delimited_log(text: str, label: str) -> list[dict]:
    commits: list[dict] = []
    chunks = [chunk for chunk in text.split("\x1e") if chunk.strip()]
    for index, chunk in enumerate(chunks, 1):
        record = chunk.lstrip("\r\n")
        parts = record.split("\x1f", 3)
        if len(parts) < 4:
            raise InputError(
                f"{label}: commit record #{index} is not in the delimited log format "
                f"({DELIMITED_LOG_FORMAT})"
            )
        commits.append({
            "sha": parts[0].strip(),
            "date": parts[1].strip(),
            "subject": parts[2],
            "body": parts[3].strip("\r\n"),
        })
    return commits


def load_commits_file(path: Path, label: str = "--git-log") -> list[dict]:
    """Read commits from JSON (array/JSONL) or the documented delimited git-log text."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise InputError(f"{label}: cannot read {path}: {exc}") from exc
    if not text.strip():
        return []
    if text.lstrip()[0] in "[{":
        rows = _read_json_or_jsonl(path, label)
        return _normalize_commit_rows(rows, label)
    return _parse_delimited_log(text, label)


# ── evidence extraction ─────────────────────────────────────────────────────────────────────

_SQUASH_PR_TAIL_RE = re.compile(r"\s*\(#\d+\)\s*$")
_OWN_URL = rf"https?://github\.com/{re.escape(REPO_SLUG)}/issues/"
_OWN_SHORT = rf"{re.escape(REPO_SLUG)}\#"
_REF_TOKEN = rf"""(?:
        {_OWN_URL}(\d+)\b
      |
        (?<![A-Za-z0-9_/-]){_OWN_SHORT}(\d+)\b
      |
        (?<![A-Za-z0-9_/#])\#(\d+)\b
    )
"""
_REF_AT_RE = re.compile(_REF_TOKEN, re.IGNORECASE | re.VERBOSE)
_SEP_REF_RE = re.compile(
    rf"""(?ix)
    (?:\s*(?:,|&|\band\b)\s*|\s+)
    (?:{_REF_TOKEN})
    """
)
_CLOSING_HEAD_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_/-])\b(?:fix(?:e[sd])?|close[sd]?|resolve[sd]?)\b\s*:?\s*"
)
_WEAK_REF_RE = re.compile(_REF_TOKEN, re.IGNORECASE | re.VERBOSE)


def _first_number(match: re.Match) -> int | None:
    for group in match.groups():
        if group is not None:
            try:
                return int(group)
            except ValueError:
                return None
    return None


def _scan_subject_body(subject: str, body: str) -> tuple[str, str]:
    """Strip the squash-merge PR tail from the subject; keep the body untouched."""
    cleaned_subject = _SQUASH_PR_TAIL_RE.sub("", subject)
    return cleaned_subject, body


def extract_closing_refs(text: str) -> set[int]:
    """Issue numbers referenced by an explicit closing keyword in this repo."""
    refs: set[int] = set()
    for head in _CLOSING_HEAD_RE.finditer(text):
        pos = head.end()
        first = _REF_AT_RE.match(text, pos)
        if not first:
            continue
        number = _first_number(first)
        if number is not None:
            refs.add(number)
        pos = first.end()
        while True:
            more = _SEP_REF_RE.match(text, pos)
            if not more:
                break
            number = _first_number(more)
            if number is not None:
                refs.add(number)
            pos = more.end()
    return refs


def extract_weak_refs(text: str) -> set[int]:
    """Own-repo `#N` / repo-qualified / own-URL issue references, without closing semantics."""
    refs: set[int] = set()
    for match in _WEAK_REF_RE.finditer(text):
        number = _first_number(match)
        if number is not None:
            refs.add(number)
    return refs


def annotate_commits(commits: list[dict]) -> list[dict]:
    """Attach strong/weak reference sets; output is canonically sorted and deterministic."""
    annotated: list[dict] = []
    for commit in commits:
        subject, body = _scan_subject_body(commit["subject"], commit["body"])
        combined = f"{subject}\n{body}"
        strong = extract_closing_refs(combined)
        weak = extract_weak_refs(combined) - strong
        annotated.append({
            "sha": commit["sha"],
            "subject": commit["subject"],
            "date": commit["date"],
            "strong_refs": strong,
            "weak_refs": weak,
        })
    annotated.sort(key=lambda c: (c["sha"], c["date"], c["subject"]))
    return annotated


def _commit_evidence(commit: dict) -> dict:
    return {"sha": commit["sha"], "subject": commit["subject"], "date": commit["date"]}


def _classification(guarded: bool, closing: list[dict], mention: list[dict]) -> tuple[str, str]:
    if closing:
        evidence = "likely_fixed"
        action = ACTION_LIKELY_FIXED
    elif mention:
        evidence = "mentioned_only"
        action = ACTION_MENTIONED_ONLY
    else:
        evidence = "unmatched"
        action = ACTION_UNMATCHED
    if guarded:
        action = GUARDED_ACTION
    return evidence, action


def reconcile(issue_rows: list, commits: list, *, ref: str = "origin/main") -> dict:
    """Build the deterministic reconciliation report from raw issue rows and commit records."""
    bug_issues, skipped = normalize_issues(issue_rows)
    annotated = annotate_commits(commits)

    bug_numbers = {issue["number"] for issue in bug_issues}
    strong_by_number: dict[int, list[dict]] = {n: [] for n in bug_numbers}
    weak_by_number: dict[int, list[dict]] = {n: [] for n in bug_numbers}
    for commit in annotated:
        for number in sorted(commit["strong_refs"] & bug_numbers):
            entry = _commit_evidence(commit)
            if entry not in strong_by_number[number]:
                strong_by_number[number].append(entry)
        for number in sorted(commit["weak_refs"] & bug_numbers):
            entry = _commit_evidence(commit)
            if entry not in weak_by_number[number]:
                weak_by_number[number].append(entry)

    by_evidence: dict[str, list[dict]] = {
        "likely_fixed": [],
        "mentioned_only": [],
        "unmatched": [],
    }
    guarded_records: list[dict] = []
    for issue in bug_issues:
        labels = issue["labels"]
        label_set = set(labels)
        guard_hits = sorted(label_set & GUARD_LABELS)
        question_hits = sorted(label_set & QUESTION_FAMILY_LABELS)
        guarded = bool(guard_hits or question_hits)
        reasons: list[str] = []
        if guard_hits:
            reasons.append("guard_labels:" + ",".join(guard_hits))
        if question_hits:
            reasons.append("question_family:" + ",".join(question_hits))
        protected_reason = "; ".join(reasons) if reasons else None

        closing = sorted(strong_by_number[issue["number"]],
                         key=lambda c: (c["sha"], c["date"], c["subject"]))
        mention = sorted(weak_by_number[issue["number"]],
                         key=lambda c: (c["sha"], c["date"], c["subject"]))
        evidence, action = _classification(guarded, closing, mention)
        record = {
            "number": issue["number"],
            "title": issue["title"],
            "url": issue["url"],
            "labels": labels,
            "evidence": evidence,
            "guarded": guarded,
            "guarded_labels": guard_hits,
            "question_family_labels": question_hits,
            "protected_reason": protected_reason,
            "suggested_action": action,
            "closing_commits": closing,
            "mention_commits": mention,
        }
        by_evidence[evidence].append(record)
        if guarded:
            guarded_records.append(record)

    for rows in by_evidence.values():
        rows.sort(key=lambda r: (r["number"], r["title"]))

    guarded_likely_fixed = sum(
        1 for record in guarded_records if record["evidence"] == "likely_fixed"
    )
    warnings: list[str] = []
    if guarded_records:
        warnings.append(
            f"{len(guarded_records)} bug issue(s) carry guard/question labels; "
            "none may be auto-closed"
        )
    if guarded_likely_fixed:
        warnings.append(
            f"{guarded_likely_fixed} guarded issue(s) have likely_fixed evidence but require "
            "manual review"
        )

    summary = {
        "bug_open": len(bug_issues),
        "likely_fixed": len(by_evidence["likely_fixed"]),
        "mentioned_only": len(by_evidence["mentioned_only"]),
        "unmatched": len(by_evidence["unmatched"]),
        "guarded": len(guarded_records),
        "guarded_likely_fixed": guarded_likely_fixed,
    }
    return {
        "schema_version": 1,
        "mode": "dry-run",
        "read_only": True,
        "repo": REPO_SLUG,
        "ref": ref,
        "summary": summary,
        "skipped": skipped,
        "commits_examined": len(annotated),
        "guard_labels": sorted(GUARD_LABELS),
        "question_family_labels": sorted(QUESTION_FAMILY_LABELS),
        "warnings": warnings,
        "likely_fixed": by_evidence["likely_fixed"],
        "mentioned_only": by_evidence["mentioned_only"],
        "unmatched": by_evidence["unmatched"],
    }


# ── live (read-only) inputs ─────────────────────────────────────────────────────────────────

def fetch_issues_from_gh() -> list:
    """Read-only `gh issue list`; only called when `--issues` was not supplied."""
    cmd = [
        "gh", "issue", "list",
        "--repo", REPO_SLUG,
        "--state", "open",
        "--limit", "1000",
        "--json", "number,title,labels,url,createdAt,state",
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=utf8_env(), timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InputError(f"gh issue list failed: {exc}") from exc
    if proc.returncode != 0:
        raise InputError(f"gh issue list exited {proc.returncode}: {proc.stderr.strip()[:500]}")
    try:
        data = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError as exc:
        raise InputError(f"gh issue list returned invalid JSON: {exc.msg}") from exc
    if not isinstance(data, list):
        raise InputError("gh issue list returned a non-list JSON value")
    return data


def fetch_commits_from_git(repo_dir: Path, ref: str, max_commits: int) -> list[dict]:
    """Local read-only `git log`; only called when `--git-log` was not supplied."""
    cmd = [
        "git", "-C", str(repo_dir), "log", "--no-merges",
        "-n", str(max_commits), f"--format={DELIMITED_LOG_FORMAT}", ref, "--",
    ]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=utf8_env(), timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise InputError(f"git log failed: {exc}") from exc
    if proc.returncode != 0:
        raise InputError(f"git log exited {proc.returncode}: {proc.stderr.strip()[:500]}")
    return _parse_delimited_log(proc.stdout or "", "git log")


# ── rendering ───────────────────────────────────────────────────────────────────────────────

def _short_sha(sha: str) -> str:
    return sha[:12] if sha else "(no-sha)"


def format_markdown(result: dict) -> str:
    """Human-readable report. ASCII punctuation only so a GBK console cannot break it."""
    summary = result["summary"]
    skipped = result["skipped"]
    lines: list[str] = []
    lines.append("# MisakaNet bug backlog reconciliation (dry-run, read-only)")
    lines.append("")
    lines.append(f"- repo: {result['repo']}")
    lines.append(f"- ref: {result['ref']}")
    lines.append(f"- bug issues examined: {summary['bug_open']}")
    lines.append(f"- likely_fixed: {summary['likely_fixed']}")
    lines.append(f"- mentioned_only: {summary['mentioned_only']}")
    lines.append(f"- unmatched: {summary['unmatched']}")
    lines.append(f"- guarded (do not auto-close): {summary['guarded']}")
    lines.append(
        "- skipped: "
        + ", ".join(f"{key}={value}" for key, value in sorted(skipped.items()))
    )
    if result["warnings"]:
        lines.append("")
        lines.append("## Warnings")
        for warning in result["warnings"]:
            lines.append(f"- {warning}")

    for key, heading in (
        ("likely_fixed", "likely_fixed (strong evidence; manual verification before closing)"),
        ("mentioned_only", "mentioned_only (weak evidence; never treat as fixed)"),
        ("unmatched", "unmatched (keep open / queue)"),
    ):
        rows = result[key]
        lines.append("")
        lines.append(f"## {heading} [{len(rows)}]")
        if not rows:
            lines.append("- (none)")
            continue
        for record in rows:
            guarded_note = ""
            if record["guarded"]:
                guarded_note = f" [GUARDED: {record['protected_reason']}]"
            lines.append(
                f"- #{record['number']} {record['title']}{guarded_note}"
            )
            lines.append(f"  - labels: {', '.join(record['labels']) or '(none)'}")
            lines.append(f"  - suggested_action: {record['suggested_action']}")
            for commit in record["closing_commits"]:
                lines.append(
                    f"  - closing commit {_short_sha(commit['sha'])}: {commit['subject']}"
                )
            for commit in record["mention_commits"]:
                lines.append(
                    f"  - mention commit {_short_sha(commit['sha'])}: {commit['subject']}"
                )
    lines.append("")
    return "\n".join(lines)


# ── CLI ─────────────────────────────────────────────────────────────────────────────────────

def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Reconcile open MisakaNet bug issues against commit history. Offline and read-only; "
            "when --issues and --git-log are both given, no subprocess or network call is made."
        )
    )
    parser.add_argument("--issues", metavar="PATH",
                        help="offline issue export (JSON array or JSONL)")
    parser.add_argument("--git-log", metavar="PATH",
                        help="offline commit log (JSON array or delimited git log text)")
    parser.add_argument("--repo-dir", default=str(REPO_ROOT), metavar="DIR",
                        help="repository directory for the live read-only git log fallback")
    parser.add_argument("--ref", default="origin/main",
                        help="git ref for the live git log fallback (default: origin/main)")
    parser.add_argument("--max-commits", type=_positive_int, default=2000,
                        help="maximum commits for the live git log fallback (default: 2000)")
    parser.add_argument("--dry-run", action="store_true",
                        help="explicit no-op; dry-run is the only mode")
    parser.add_argument("--json", action="store_true",
                        help="emit machine-readable JSON instead of Markdown")
    parser.add_argument("--out", metavar="PATH",
                        help="write the report to PATH instead of stdout (default: no file writes)")
    return parser


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.issues:
            issue_rows = _read_json_or_jsonl(Path(args.issues), "--issues")
        else:
            issue_rows = fetch_issues_from_gh()
        if args.git_log:
            commits = load_commits_file(Path(args.git_log))
        else:
            commits = fetch_commits_from_git(
                Path(args.repo_dir), args.ref, args.max_commits
            )
        result = reconcile(issue_rows, commits, ref=args.ref)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        output = json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    else:
        output = format_markdown(result)

    if args.out:
        try:
            out_path = Path(args.out)
            if out_path.parent and not out_path.parent.exists():
                out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(output, encoding="utf-8")
        except OSError as exc:
            print(f"error: cannot write --out {args.out}: {exc}", file=sys.stderr)
            return 2
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
