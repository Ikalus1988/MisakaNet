#!/usr/bin/env python3
"""Sync answered/pending question intakes into the D1 ``questions`` table.

PRD ⑤ §9 (pull-based answer delivery): the worker records ``pending`` rows
for new question intakes; this script closes the loop from GitHub:

- open ``kind=question`` issues  -> ensure a ``pending`` row exists
- closed issues carrying the ``answered`` label -> extract the maintainer's
  answer comment and upsert a ``status='answered'`` row (issue_number unique)

The dedup_hash mirrors the worker's FNV-1a ``hashString(dedupSource)`` where
``dedupSource = f"{kind}:{problem}:"`` — the error excerpt is deliberately
excluded, so a later same-question re-submission with a different excerpt still
finds the row and returns the answer.

Usage:
    python3 scripts/sync_answered_questions.py            # full sync
    python3 scripts/sync_answered_questions.py --issue 1362 --execute
    python3 scripts/sync_answered_questions.py --dry-run

Auth:
    GH_TOKEN / GITHUB_TOKEN (read issues+comments)
    CLOUDFLARE_API_TOKEN + account/db from scripts.intake_pipeline
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = "Ikalus1988/MisakaNet"
API = f"https://api.github.com/repos/{REPO}"

ANSWER_MARKERS = ("<!-- misakanet-answer -->", "## ✅ Answered", "## [ANSWER]")
AUTOMATED_MARKERS = ("<!-- misakanet-intake-triage -->", "<!-- misakanet-intake-question -->",
                     "<!-- misakanet-question-clarification -->", "<!-- misakanet-question-reclassification -->",
                     "<!-- misakanet-smoke-test -->", "<!-- misakanet-duplicate -->",
                     # The autopilot's triage receipt (scripts/question_autopilot.py). It is *not* an
                     # answer — it states the measured coverage and asks for the missing pieces — and
                     # `extract_answer`'s rule is "has an answer marker AND no automated marker", so
                     # registering it here is what keeps a receipt out of the FAQ.
                     "<!-- misakanet-question-autopilot -->",
                     # A closing receipt (`scripts/close_settled_intakes.py`). Measured 2026-12-06:
                     # closing an answered question with a comment made that comment the *last* long
                     # non-bot one, so `extract_answer`'s fallback stored the receipt as the answer and
                     # the reporter's `me_inbox` served it back as the maintainer's reply. A receipt
                     # describing the closure is never the answer to the question.
                     "<!-- close-settled-intakes -->",
                     "## MCP Intake Triage", "## [QUESTION]", "## [REJECTED]")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def fnv1a_hex(s: str) -> str:
    """Mirror workers/register-proxy-sw.js hashString (FNV-1a 32-bit, hex8).

    The loop walks **UTF-16 code units**, not code points, because that is what `hashString` does:
    `str.charCodeAt(i)` returns one 16-bit unit of the JS string. Python's `for ch in s` yields code
    points, so an astral character (anything above U+FFFF — an emoji, a CJK extension ideograph) is
    one step in Python and two in JS, and the two implementations silently produce different hashes.

    That is not hypothetical: `👇` (U+1F447) appears in the problem text of five real question
    intakes (#2818, #2833, #2834, #2844, and #2981), and for each of them the D1 row ended up with a
    `dedup_hash` the worker could never compute — so the reporter re-submitting their own words got
    "duplicate" instead of the maintainer's answer (#2983).
    """
    h = 0x811C9DC5
    units = str(s).encode("utf-16-le")
    for offset in range(0, len(units), 2):
        # Little-endian byte pair -> the same 16-bit value `charCodeAt` would return.
        unit = units[offset] | (units[offset + 1] << 8)
        h ^= unit
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def _token() -> str:
    for env in ("GH_TOKEN", "GITHUB_TOKEN"):
        t = os.environ.get(env, "").strip()
        if t:
            return t
    cred = Path.home() / ".git-credentials"
    if cred.exists():
        m = re.match(r"https://[^:]+:([^@]+)@", cred.read_text(errors="replace", encoding="utf-8").strip())
        if m:
            return m.group(1)
    return ""


def gh_api(path: str, retries: int = 4) -> dict | list:
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(API + path, headers={
            "Authorization": f"Bearer {_token()}",
            "Accept": "application/vnd.github+json",
            "User-Agent": "misakanet-question-sync",
        })
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            if e.code == 404 and "/search/" not in path:
                return []
            last = e
        except Exception as e:
            last = e
        time.sleep(2 * (attempt + 1))
    raise last


def parse_kind_and_problem(body: str) -> tuple[str, str, str]:
    """Return (kind, problem, error) as the worker would have stored them."""
    kind = ""
    m = re.search(r"\*\*Kind:\*\*\s*([^\n]+)", body, re.I)
    if m:
        kind = m.group(1).strip().lower()
    def section(name: str) -> str:
        m = re.search(rf"##\s+{name}\s*\n(.*?)(?=\n##|\n---|\Z)", body, re.S)
        return m.group(1).strip() if m else ""
    problem = section("Problem")
    error = section("Error")
    if not problem:
        cleaned = re.sub(r"<details>[\s\S]*?</details>", " ", body)
        cleaned = re.sub(r"^\*\*(Kind|Source|Dedup):\*\*.*$", "", cleaned, flags=re.M)
        problem = "\n".join(l for l in cleaned.splitlines() if l.strip())
    # No length cap here. This function's job is to reproduce the text the worker hashed, and the
    # worker hashed the whole thing (`String(safeProblem).trim()`). A `problem[:2000]` used to sit
    # on this return, which made every intake with a problem longer than 2,000 characters store a
    # hash that no re-submission could ever match — the answer existed in D1 and was unreachable.
    # `questions.problem` is a SQLite `TEXT` column with no length limit, so nothing downstream
    # wanted the cap either (#2983).
    return kind, problem, error


# (issue number, the kind the body actually declares) for issues carrying the `question` label
# whose body says otherwise. Reported by the sweep so the disagreement is visible without
# having to close an issue and notice a red workflow (#3012).
MISMATCHES: list[tuple[int | None, str]] = []


def fetch_question_issues(closed: bool) -> list[dict]:
    """Issues with the 'question' label whose body Kind == question."""
    results: list[dict] = []
    page = 1
    while page <= 10:
        state = "closed" if closed else "open"
        d = gh_api(f"/issues?state={state}&labels=question&per_page=100&page={page}")
        if not isinstance(d, list) or not d:
            break
        for issue in d:
            if "pull_request" in issue:
                continue
            kind, _, _ = parse_kind_and_problem(issue.get("body") or "")
            if kind == "question":
                results.append(issue)
            else:
                # The label says question, the body says something else, and until now the two
                # paths disagreed about what that means: this one skipped it in silence while
                # `--issue` returned 1 and turned the closing workflow red (#3012). Neither wrote
                # a row — which is the safe outcome — but the silence is what made it invisible.
                # Collect them and say so; do not guess which source is right.
                MISMATCHES.append((issue.get("number"), kind))
        if len(d) < 100:
            break
        page += 1
    return results


def fetch_issue_comments(issue_number: int) -> list[dict]:
    out: list[dict] = []
    page = 1
    while page <= 5:
        d = gh_api(f"/issues/{issue_number}/comments?per_page=100&page={page}")
        if not isinstance(d, list) or not d:
            break
        out.extend(d)
        if len(d) < 100:
            break
        page += 1
    return out


def _strip_routing_markers(body: str) -> str:
    """Remove the **invisible** markers from a stored answer.

    `ANSWER_MARKERS` mixes two different things and only one of them should be removed:

    * `<!-- misakanet-answer -->` is a signal *to this script* — an HTML comment nobody reads in the
      issue. It is not content.
    * `## ✅ Answered` and `## [ANSWER]` are headings a maintainer deliberately wrote. They are content,
      and stripping them would be editing the answer.

    Stored answers are served verbatim to agents: `misakanet_search` returns them as `type=faq`, and the
    re-submission pull path returns them as `answer`. Measured 2026-09-25 on issue #2099 — the first
    answer written with the HTML-comment marker — the stored text began with `<!-- misakanet-answer -->`,
    so every agent retrieving it got an HTML comment as the first line of the FAQ entry. The earlier
    answers used the `## ✅ Answered` heading and were unaffected, which is why nobody noticed.
    """
    for marker in ANSWER_MARKERS:
        if marker.startswith("<!--"):
            body = body.replace(marker, "")
    return body.strip()


def extract_answer(comments: list[dict]) -> tuple[str | None, str | None, int | None]:
    """Find the maintainer answer comment. Returns (answer, created_at, comment_id).

    The body returned here is what gets **stored and later served**, so the routing markers are stripped
    at this point rather than at a display site — the D1 row is the only copy that exists.
    """
    for c in comments:
        body = c.get("body") or ""
        if any(m in body for m in ANSWER_MARKERS) and not any(a in body for a in AUTOMATED_MARKERS):
            return _strip_routing_markers(body), c.get("created_at"), c.get("id")
    # Fallback: last non-automated, non-bot comment.
    for c in reversed(comments):
        body = c.get("body") or ""
        user = (c.get("user") or {}).get("login") or ""
        if user.endswith("[bot]"):
            continue
        if any(a in body for a in AUTOMATED_MARKERS):
            continue
        if len(body) > 100:
            return _strip_routing_markers(body), c.get("created_at"), c.get("id")
    return None, None, None


def d1_query(sql: str, params: list | None = None) -> dict:
    """Run a query against the misakanet-db D1 (same helper as intake_pipeline)."""
    from scripts.intake_pipeline import _d1_query  # local import
    return _d1_query(sql, params)


def row_exists(issue_number: int) -> bool:
    res = d1_query(
        "SELECT issue_number FROM questions WHERE issue_number = ?1 LIMIT 1", [issue_number])
    try:
        rows = (res.get("result") or [{}])[0].get("results") or []
    except Exception:
        rows = []
    return len(rows) > 0


def upsert_pending(issue: dict) -> bool:
    body = issue.get("body") or ""
    kind, problem, error = parse_kind_and_problem(body)
    dedup = fnv1a_hex(f"{kind}:{problem}:".strip())
    issue_url = issue.get("html_url") or ""
    if not row_exists(issue["number"]):
        d1_query(
            "INSERT INTO questions (issue_number, dedup_hash, problem, source, status, issue_url, created, updated) "
            "VALUES (?1, ?2, ?3, 'github', 'pending', ?4, datetime('now'), datetime('now'))",
            [issue["number"], dedup, problem, issue_url])
        return True
    # refresh dedup hash (schema older rows may lack it)
    d1_query(
        "UPDATE questions SET dedup_hash=?1, updated=datetime('now') WHERE issue_number=?2 AND (dedup_hash IS NULL OR dedup_hash='')",
        [dedup, issue["number"]])
    return False


def upsert_answered(issue: dict) -> bool:
    body = issue.get("body") or ""
    kind, problem, error = parse_kind_and_problem(body)
    dedup = fnv1a_hex(f"{kind}:{problem}:".strip())
    answer, answered_at, comment_id = extract_answer(fetch_issue_comments(issue["number"]))
    if not answer:
        return False
    issue_url = issue.get("html_url") or ""
    closed_at = issue.get("closed_at") or ""
    ts = answered_at or closed_at or datetime.now(timezone.utc).isoformat()
    if row_exists(issue["number"]):
        d1_query(
            "UPDATE questions SET status='answered', answer=?1, answer_comment_id=?2, issue_url=?3, "
            "dedup_hash=?4, answered_at=?5, updated=datetime('now') WHERE issue_number=?6",
            [answer[:20000], comment_id, issue_url, dedup, ts, issue["number"]])
    else:
        d1_query(
            "INSERT INTO questions (issue_number, dedup_hash, problem, source, status, answer, "
            "answer_comment_id, issue_url, answered_at, created, updated) "
            "VALUES (?1, ?2, ?3, 'github', 'answered', ?4, ?5, ?6, ?7, datetime('now'), datetime('now'))",
            [issue["number"], dedup, problem, answer[:20000], comment_id, issue_url, ts])
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--issue", type=int, help="sync a single issue number (any kind=question state)")
    ap.add_argument("--dry-run", action="store_true", help="report what would change without writing")
    args = ap.parse_args()

    if args.dry_run:
        print("dry-run mode: no D1 writes")
        # Verify table exists (schema applied) without writing.
        try:
            d1_query("SELECT COUNT(*) AS n FROM questions")
            print("questions table present")
        except Exception as e:
            print(f"questions table NOT present — apply workers/d1/schema.sql first ({e})")
            return 2

    if args.issue:
        issue = gh_api(f"/issues/{args.issue}")
        kind, _, _ = parse_kind_and_problem(issue.get("body") or "")
        labels = {l["name"] for l in issue.get("labels", [])}
        # Only a body that declares a known kind can be hashed the way the worker hashed it; an
        # empty kind (label/body mismatch) keeps the old "nothing to sync" message.
        _SYNCABLE_KINDS = {"missing_lesson", "stale_lesson", "new_lesson_candidate", "proposal"}
        if kind in _SYNCABLE_KINDS and "answered" in labels:
            # An answered intake of another kind. The worker's re-submission pull looks the dedup
            # hash up in this same table (`workers/register-proxy-sw.js`: "works for questions and
            # any intake"), so storing the answer makes it reachable through `misakanet_me_inbox`
            # instead of only on the GitHub thread. This is the salvage queue's receipt channel for
            # reports that were answered rather than converted (#4454).
            if args.dry_run:
                print(f"#{args.issue}: would store the answer (body declares kind={kind!r})")
            else:
                ok = upsert_answered(issue)
                print(
                    f"#{args.issue}: {'answered row upserted' if ok else 'no answer comment found (skipped)'} "
                    f"(body declares kind={kind!r})"
                )
            return 0
        if kind != "question":
            # Not a failure of the sync — there is nothing to sync. Returning 1 here made every
            # such close turn the workflow red for a reason that was never going to resolve itself
            # (#3012). If the issue really is a question its body needs the marker; if it is not,
            # the label needs removing. Say which, and skip cleanly.
            print(
                f"#{args.issue}: not a question intake "
                f"(body declares kind={kind!r}); nothing to sync. "
                "If this IS a question, add '**Kind:** question' to its body; "
                "if it is not, drop the 'question' label."
            )
            return 0
        labels = {l["name"] for l in issue.get("labels", [])}
        if issue["state"] == "open":
            if args.dry_run:
                print(f"#{args.issue}: would ensure pending row")
            else:
                upsert_pending(issue)
                print(f"#{args.issue}: pending row ensured")
        else:
            if "answered" in labels:
                if args.dry_run:
                    print(f"#{args.issue}: would mark answered")
                else:
                    ok = upsert_answered(issue)
                    print(f"#{args.issue}: {'answered row upserted' if ok else 'no answer comment found (skipped)'}")
            else:
                print(f"#{args.issue}: closed without 'answered' label — skipped")
        return 0

    open_issues = fetch_question_issues(closed=False)
    closed_issues = fetch_question_issues(closed=True)
    print(f"open question issues: {len(open_issues)}, closed: {len(closed_issues)}")

    pending_n = 0
    for issue in open_issues:
        if args.dry_run:
            pending_n += 1
        elif upsert_pending(issue):
            pending_n += 1
    answered_n = 0
    for issue in closed_issues:
        labels = {l["name"] for l in issue.get("labels", [])}
        if "answered" not in labels:
            continue
        if args.dry_run:
            answered_n += 1
        elif upsert_answered(issue):
            answered_n += 1
    print(f"{'would upsert' if args.dry_run else 'upserted'} pending={pending_n} answered={answered_n}")
    if MISMATCHES:
        # Say it out loud. A skipped issue is the right outcome, but a silent one is how this sat
        # unnoticed while a different code path turned the same data into a red workflow (#3012).
        print(
            f"\n{len(MISMATCHES)} issue(s) carry the 'question' label but their body declares "
            "another kind, so they were skipped in both directions:",
            file=sys.stderr,
        )
        for number, kind in MISMATCHES:
            print(f"  #{number}  body kind={kind!r}", file=sys.stderr)
        print(
            "  Add '**Kind:** question' to the body if these are questions; "
            "remove the 'question' label if they are not.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
