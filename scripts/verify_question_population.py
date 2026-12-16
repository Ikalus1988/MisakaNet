#!/usr/bin/env python3
"""Second opinion on the digest's headline: independently count the D1 `pending` questions.

Why this exists
---------------
`question-autopilot` renders its headline from the D1 `pending` rows it read through
`sync_answered_questions.d1_query` (which re-exports `intake_pipeline._d1_query`). That number is
the work queue — 501 rows on 2026-12-09 — but nothing ever checked it against a second reading, so a
single wrong `WHERE`/aggregation in that one path would make the digest *self-consistently* wrong:
the job's own number, the digest body and any "re-read it ourselves" would all agree on the wrong
value. `docs/maintainer/handoff-2026-12-08-vol59.md` §5 判据 1 asks for exactly that check before
the batch-closing plan in §9 A案 starts removing rows.

What counts as "independent" (decided, do not re-litigate)
----------------------------------------------------------
`memory/neon-rulings/2026-12-09-queue-decisions-dsh.md` 题 1: **same D1, a different SQL
aggregation, a different code path** is enough. This script therefore

* speaks the D1 HTTP API itself (`urllib.request` POST to
  `/accounts/<acct>/d1/database/<db>/query`) instead of importing `sync_answered_questions.d1_query`
  or `intake_pipeline._d1_query`, and
* asks for **aggregates** (`COUNT(*)` and `GROUP BY status`) instead of listing the rows the digest
  lists. Row-listing bugs (a bad `intake_pipeline._d1_query` path, a client-side filter that drops
  rows) cannot reproduce themselves here, and the two aggregates cross-check each other.

`wrangler d1 execute` is **not** an upgrade: it reaches the same Cloudflare API, so it would only
add a dependency and a queue to the daily job to catch "the transport layer is lying", which the
ruling judged not worth it. That is also why this script does not try to be a third opinion.

Contract
--------
`--expected N` is the total the job just published (the autopilot writes it to a file in the same
run — never a second D1 read, which would make the comparison circular).

The second table (#6390 stage 3)
--------------------------------
A question filed on its week's digest is a *comment*, and its row is in `digest_questions` keyed by
`dedup_hash` — a store this script used to walk straight past while reporting PASS. It now counts that
table too, and, with `--digest-github`, compares it against the answer comments **visible in GitHub**:
an answer that exists in the thread with no `answered` row is the disagreement that matters, because
the reporter's `me_inbox` and the FAQ read would never see it. The GitHub half is opt-in (it is the
only part that talks to GitHub, and a check that silently becomes a network call starts failing for
reasons it does not own); the workflow passes the flag.

`--expected` keeps its meaning: the `questions` table's `pending` total, which is what
`question_autopilot.py` publishes. Digest questions are pending work that number does *not* include —
printed as its own line, and left as an owner decision rather than a number this script invents.

Exit codes, chosen so that "could not check" never reads as "consistent":

* `0` — PASS; one line carrying the aggregate count, the `GROUP BY` count and `--expected`
* `1` — the numbers disagree, or (`--digest-github`) an answer visible in GitHub has no `answered`
  row; both sides are printed
* `2` — `CLOUDFLARE_API_TOKEN` is missing (or `--digest-github` without `GH_TOKEN`): nothing was checked
* `3` — a read this check needed failed (D1 HTTP/network/`errors[0]`, or the GitHub read); the
  upstream code and message are printed, so a quota refusal (HTTP 400 + `code: 7500`) is not mistaken
  for a malformed request
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request

# Copied from `scripts/intake_pipeline.py` (CF_ACCOUNT / D1_ID) on purpose: importing that module is
# the shared code path this check exists to avoid.
CF_ACCOUNT = "6b92325b505f2b76aec49e9fe4195d31"
D1_ID = os.environ.get("MISAKANET_D1_ID", "b9adbe87-6bbf-4d2f-ae56-41c3487b2831")

QUERY_URL = (f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}"
             f"/d1/database/{D1_ID}/query")

PENDING_SQL = "SELECT COUNT(*) AS n FROM questions WHERE status='pending'"
BY_STATUS_SQL = "SELECT status, COUNT(*) AS n FROM questions GROUP BY status"

# ── The second table (#6390 stage 3) ──────────────────────────────────────────────────────────
# A question filed on its week's digest lives in `digest_questions`, keyed by `dedup_hash`; its answer
# is a GitHub comment carrying `<!-- answer-for: <dedup8> -->` from a human. Two stores now hold
# answers, so "how many questions are answered" is only meaningful if both are counted — and the
# interesting failure is not the count, it is the *disagreement*: an answer visible in GitHub with no
# `answered` row, which is what the reporter's `me_inbox` and the FAQ read would never see.
DIGEST_BY_STATUS_SQL = "SELECT status, COUNT(*) AS n FROM digest_questions GROUP BY status"
DIGEST_ANSWERED_HASHES_SQL = "SELECT dedup_hash FROM digest_questions WHERE status='answered'"

GH_API = "https://api.github.com/repos/Ikalus1988/MisakaNet"
DIGEST_LABEL = "question-digest"
ANSWER_FOR_RE = re.compile(r"<!--\s*answer-for:\s*([0-9a-f]{8})\s*-->", re.I)
# A digest question comment ends with the reply template `<!-- answer-for: <dedup8> -->`, so scanning
# every human comment for the answer marker counted the question itself as its answer (16/16 in
# #6668, 2026-12-15/16). The sync half already skips question comments; this check must too.
QUESTION_RE = re.compile(r"^\s*<!--\s*question:\s*([0-9a-f]{8})\s*-->", re.I)
HUMAN_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}
PAGE_CAP = 10


class D1Error(RuntimeError):
    """A read this check depends on did not produce a trustworthy answer (as opposed to a different
    number). Raised for the D1 call and for the GitHub read alike: both mean "not checked", and both
    must exit 3 rather than 0."""


def _first_error(payload: dict) -> str:
    first = ((payload.get("errors") or [{}])[0] or {})
    code = first.get("code")
    message = first.get("message") or "no detail"
    return f"{('code ' + str(code) + ': ') if code else ''}{message}"


def d1_query(sql: str, token: str, timeout: float = 60.0,
             urlopen=None) -> dict:
    """POST one statement to D1 and return the parsed envelope; raise `D1Error` on any failure.

    Deliberately narrow: no mcporter/OAuth fallback (that is the *other* read path), no retries — a
    check that silently picks a different transport is checking a different thing.
    """
    opener = urlopen or urllib.request.urlopen
    body = json.dumps({"sql": sql}).encode()
    req = urllib.request.Request(
        QUERY_URL,
        data=body,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "misakanet-verify-population"},
        method="POST",
    )
    try:
        with opener(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        # D1 answers a *quota* refusal with HTTP 400 and a body carrying `code: 7500`; a bare
        # "HTTP Error 400: Bad Request" is what an exhausted free tier looked like in CI on
        # 2026-10-17. Read the body before reporting the status line.
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace") or "{}")
        except Exception:  # noqa: BLE001 — an unreadable body is still an HTTP failure
            payload = {}
        detail = _first_error(payload) if payload else (exc.reason or "no detail")
        raise D1Error(f"HTTP {exc.code} — {detail}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise D1Error(f"no response: {exc}") from None

    try:
        payload = json.loads(raw or "{}")
    except json.JSONDecodeError:
        raise D1Error(f"unparseable response body: {raw[:200]!r}") from None
    if not isinstance(payload, dict):
        raise D1Error(f"unexpected response shape: {raw[:200]!r}")
    # A 200 can still carry `success: false` (and D1 reports some failures only in `errors`).
    if payload.get("errors") or payload.get("success") is False:
        raise D1Error(f"query not executed — {_first_error(payload)}")
    return payload


def _rows(payload: dict) -> list[dict]:
    """The rows of the single statement in `payload`; `D1Error` if the shape is not ours."""
    results = payload.get("result")
    if not isinstance(results, list) or not results:
        raise D1Error(f"no result set in the response: {str(payload)[:200]}")
    first = results[0] if isinstance(results[0], dict) else {}
    rows = first.get("results")
    if not isinstance(rows, list):
        raise D1Error(f"no `results` list in the response: {str(first)[:200]}")
    if first.get("success") is False:
        raise D1Error(f"statement not executed — {_first_error(first)}")
    return rows


def _count(row: dict, column: str = "n") -> int:
    try:
        return int(row[column])
    except (KeyError, TypeError, ValueError):
        raise D1Error(f"row without a numeric `{column}`: {str(row)[:200]}") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--expected", type=int, required=True,
                        help="the pending total the job itself just published")
    # Opt-in rather than default: this is the only part that reads GitHub, and a check that quietly
    # becomes a network call on every invocation is a check that starts failing for reasons it does
    # not own. The workflow passes it; `--help` says what it does.
    parser.add_argument("--digest-github", action="store_true",
                        help="also cross-check digest answers against the answer comments visible in "
                             "GitHub (needs GH_TOKEN/GITHUB_TOKEN)")
    args = parser.parse_args(argv)

    token = (os.environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    if not token:
        print("NOT CHECKED: CLOUDFLARE_API_TOKEN is not set, so the population was not read "
              "independently. This is not a pass.", file=sys.stderr)
        return 2

    try:
        aggregate = _load_pending_aggregate(token)
        grouped = _load_pending_grouped(token)
    except D1Error as exc:
        print(f"::error::the independent D1 read failed: {exc}", file=sys.stderr)
        print(f"NOT CHECKED: {exc}", file=sys.stderr)
        return 3

    if aggregate == grouped == args.expected:
        print(f"PASS pending (COUNT(*) WHERE status='pending')={aggregate} "
              f"== pending (GROUP BY status)={grouped} == job reported={args.expected}")
    else:
        print(f"MISMATCH aggregate={aggregate} grouped={grouped} job_reported={args.expected}",
              file=sys.stderr)
        print("::error::the digest total and the independent D1 count disagree — the queue size is not "
              "trustworthy until this is explained.", file=sys.stderr)
        return 1

    # The second table, and the disagreement between it and GitHub.
    try:
        digest = _load_digest_counts(token)
    except D1Error as exc:
        print(f"::error::the independent D1 read of `digest_questions` failed: {exc}", file=sys.stderr)
        print(f"NOT CHECKED: {exc}", file=sys.stderr)
        return 3
    print(f"digest_questions: pending={digest.get('pending', 0)} answered={digest.get('answered', 0)} "
          f"(other statuses: "
          f"{ {k: v for k, v in digest.items() if k not in ('pending', 'answered')} or 'none' })")
    print("note: `--expected` and the headline count are the `questions` table only — digest questions "
          "are pending work that number does not include (an owner decision, not a check this script "
          "can make)")

    if not args.digest_github:
        print("digest answers vs GitHub: NOT CHECKED (pass --digest-github to read the digests)")
        return 0
    return _check_digest_answers_against_github(token)


def _load_digest_counts(token: str, urlopen=None) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in _rows(d1_query(DIGEST_BY_STATUS_SQL, token, urlopen=urlopen)):
        counts[str(row.get("status") or "unknown")] = _count(row)
    return counts


def _load_digest_answered_hashes(token: str, urlopen=None) -> set[str]:
    return {str(row.get("dedup_hash") or "").lower()
            for row in _rows(d1_query(DIGEST_ANSWERED_HASHES_SQL, token, urlopen=urlopen))
            if row.get("dedup_hash")}


def _gh_token() -> str:
    """Env only. The sync script falls back to `~/.git-credentials`; a *check* that silently borrows
    whatever credential the machine happens to have is checking a different account's view."""
    return (os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()


def _gh_json(path: str, token: str, timeout: float = 60.0, urlopen=None) -> list | dict:
    opener = urlopen or urllib.request.urlopen
    req = urllib.request.Request(
        GH_API + path,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "misakanet-verify-population"},
    )
    try:
        with opener(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as exc:
        raise D1Error(f"GitHub HTTP {exc.code} on {path}") from None
    except (urllib.error.URLError, OSError) as exc:
        raise D1Error(f"GitHub unreachable: {exc}") from None


def github_digest_answers(token: str, urlopen=None) -> set[str]:
    """The dedup8s GitHub shows a **human** answer comment for, in every digest thread.

    Deliberately a second implementation of the pairing rule rather than an import of
    `sync_answered_questions`: this script exists to be a second opinion about the population, and a
    check that reuses the code it checks agrees with it by construction.
    """
    found: set[str] = set()
    page = 1
    issues: list[dict] = []
    while page <= PAGE_CAP:
        batch = _gh_json(f"/issues?state=all&labels={DIGEST_LABEL}&per_page=100&page={page}",
                         token, urlopen=urlopen)
        if not isinstance(batch, list) or not batch:
            break
        issues.extend(i for i in batch if isinstance(i, dict) and "pull_request" not in i)
        if len(batch) < 100:
            break
        page += 1
    for issue in issues:
        cpage = 1
        while cpage <= PAGE_CAP:
            comments = _gh_json(f"/issues/{issue.get('number')}/comments?per_page=100&page={cpage}",
                                token, urlopen=urlopen)
            if not isinstance(comments, list) or not comments:
                break
            for comment in comments:
                login = str((comment.get("user") or {}).get("login") or "")
                if login.endswith("[bot]"):
                    continue
                if str(comment.get("author_association") or "").upper() not in HUMAN_ASSOCIATIONS:
                    continue
                body = comment.get("body") or ""
                if QUESTION_RE.match(body):
                    # The question comment's footer shows the answer-markup example; it is not an
                    # answer (mirrors `sync_answered_questions.pair_digest_answers`).
                    continue
                for dedup8 in ANSWER_FOR_RE.findall(body):
                    found.add(dedup8.lower())
            if len(comments) < 100:
                break
            cpage += 1
    return found


def _check_digest_answers_against_github(token: str, urlopen=None) -> int:
    """An answer visible in GitHub with no `answered` row is the failure this check exists for."""
    gh_token = _gh_token()
    if not gh_token:
        print("NOT CHECKED: --digest-github was asked for but GH_TOKEN/GITHUB_TOKEN is not set, so "
              "the digest answers were not read from GitHub. This is not a pass.", file=sys.stderr)
        return 2
    try:
        in_github = github_digest_answers(gh_token, urlopen=urlopen)
        stored = _load_digest_answered_hashes(token, urlopen=urlopen)
    except D1Error as exc:
        print(f"::error::the digest answer cross-check failed: {exc}", file=sys.stderr)
        print(f"NOT CHECKED: {exc}", file=sys.stderr)
        return 3

    missing = sorted(in_github - stored)
    extra = sorted(stored - in_github)
    if extra:
        # A row can legitimately be answered with no comment to point at (a maintainer wrote it
        # directly, or the answer was given elsewhere). Reported, not failed.
        print(f"note: {len(extra)} `answered` digest row(s) have no answer comment in GitHub: {extra}")
    if missing:
        print(f"MISMATCH digest answers in GitHub={len(in_github)} answered_rows={len(stored)}",
              file=sys.stderr)
        print(f"::error::{len(missing)} digest question(s) are answered in GitHub with no `answered` "
              f"row: {missing}. The answer exists and the reporter's `me_inbox` and the FAQ read "
              "cannot see it — run `scripts/sync_answered_questions.py --digest`.", file=sys.stderr)
        return 1
    print(f"PASS digest answers: GitHub={len(in_github)} == answered rows={len(stored)}")
    return 0


def _load_pending_aggregate(token: str, urlopen=None) -> int:
    rows = _rows(d1_query(PENDING_SQL, token, urlopen=urlopen))
    if not rows:
        raise D1Error("COUNT(*) returned no row")
    return _count(rows[0])


def _load_pending_grouped(token: str, urlopen=None) -> int:
    grouped = 0
    for row in _rows(d1_query(BY_STATUS_SQL, token, urlopen=urlopen)):
        if str(row.get("status")) == "pending":
            grouped = _count(row)
    return grouped


if __name__ == "__main__":
    sys.exit(main())
