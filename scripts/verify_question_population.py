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

Exit codes, chosen so that "could not check" never reads as "consistent":

* `0` — PASS; one line carrying the aggregate count, the `GROUP BY` count and `--expected`
* `1` — the numbers disagree; both/all are printed
* `2` — `CLOUDFLARE_API_TOKEN` is missing: nothing was checked
* `3` — the D1 call itself failed (HTTP/network/`errors[0]`); the Cloudflare code and message are
  printed, so a quota refusal (HTTP 400 + `code: 7500`) is not mistaken for a malformed request
"""
from __future__ import annotations

import argparse
import json
import os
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


class D1Error(RuntimeError):
    """The D1 call did not produce a trustworthy answer (as opposed to a different number)."""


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
        return 0

    print(f"MISMATCH aggregate={aggregate} grouped={grouped} job_reported={args.expected}",
          file=sys.stderr)
    print("::error::the digest total and the independent D1 count disagree — the queue size is not "
          "trustworthy until this is explained.", file=sys.stderr)
    return 1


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
