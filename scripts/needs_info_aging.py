#!/usr/bin/env python3
"""How long `needs-info` has been waiting on its author — a **monitoring surface, not a work queue**.

Why this exists
---------------
On 2026-12-09 an intake policy ruling
(`memory/neon-rulings/2026-12-09-needs-info-timeout-dsh.md`, cited the way the handoffs cite these)
settled two things:

1. **No automatic timeout — superseded later the same day.** The original ruling was that
   `needs-info` waits for its author indefinitely: the report is complete as a report and impossible
   as a lesson until the author adds `## Root Cause`, and this repository does not close an issue for
   being quiet (`.github/workflows/stale.yml`: `days-before-issue-close: -1`).
   **On 2026-12-09 the owner reversed that half**: an issue that only its reporter can unblock is not
   "waiting", it is *parked*, and parked issues are what a visitor reads as a backlog nobody works.
   `close_settled_intakes.needs_info_expired` now closes it 14 days after the **label** was applied,
   with a comment that says what was asked and how to reopen. This script keeps its old job — it is
   still read-only, and it is now the surface that shows the window filling up.
2. **But the wait must be visible.** At the time of the ruling, 132 open issues carried `needs-info`
   and appeared on **no surface at all**: `scripts/close_settled_intakes.py` matches none of its
   three rules for them and `needs-info` is not in its `NEVER_CLOSE` list either, so `plan()` skips
   them with a bare `continue` — they were not closed, and they were not even counted as kept.
   "Waiting for the author" and "nobody knows this exists" rendered identically.

So this script produces the number the ruling asked for: the open `needs-info` count bucketed by
**time since the label was applied** (14 / 30 / 60+ days), plus how many of those have had a
non-bot reply since the label went on. The clock is the label's own timestamp, never `created_at` —
`close_settled_intakes.py` records why (a label applied last week to an issue opened in October
would otherwise look months old).

It only reads. It never comments, labels, closes, or routes anything into `needs-human-review`: the
ruling's explicit boundary is that this answers "is the wait-for-the-author mechanism alive?", and
that it must not become a queue that re-absorbs the issues the policy deliberately moved out of
one. It reports; a person decides.

Honesty rules
-------------
* **The cap is stated, not silent.** There are more than 100 of these, and one timeline read per
  issue is the expensive part, so at most `--cap` (default 100) are analysed. The digest line then
  says `capped at 100 of 132` — a silent truncation would read as a complete measurement.
* **"Could not look" is never rendered as `0`.** An HTTP/`gh` failure, or a timeline that will not
  page to the end, exits **2** after printing what failed on stderr. A zero-exit here means the
  number was read, not that there was nothing to read.
* A successful read that finds no `labeled` event is a distinct, visible count
  (`no readable label timestamp`) rather than being bucketed as 0 days.

What "a reply" means, and what it does not
------------------------------------------
The second number has to answer "did the author come back", so three things are excluded: bot
comments, comments from the maintainer side (`author_association` OWNER/MEMBER/COLLABORATOR), and
comments carrying the band's own ask markers (`<!-- needs-root-cause -->`,
`<!-- misakanet-intake-triage -->`). The first version of this counted every non-bot human comment
and reported 11 of 100 as answered; a spot check showed all 11 were the owner's template question
posted minutes after the label (#1662, #4196), i.e. the ask masquerading as the answer.

Usage
-----
    python3 scripts/needs_info_aging.py                # markdown for the daily digest
    python3 scripts/needs_info_aging.py --cap 20       # cheaper run, still says "capped at 20 of N"
    python3 scripts/needs_info_aging.py --now 2026-12-09T00:00:00+00:00   # reproducible reads

On a Windows console the emoji heading needs `PYTHONIOENCODING=utf-8`; the target is a GitHub
comment body, which is UTF-8, so the script does not degrade its output for one console.

Exit codes: **0** = the buckets were measured; **2** = the measurement could not be taken.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime

REPO = os.environ.get("GITHUB_REPOSITORY") or "Ikalus1988/MisakaNet"

#: The label whose age is the whole point. Its meaning is defined in `docs/maintainer/intake-triage.md` §2.
LABEL = "needs-info"

#: The buckets the ruling asked for, in days. Cumulative: an issue at 70 days is in all three.
BUCKETS = (14, 30, 60)

#: One timeline read per issue, so the run is bounded. 100 is two pages of the issue list and the
#: number the ruling quotes; the remainder is reported as `capped at … of N`, never dropped quietly.
CAP = 100

#: How far a timeline may be paged before we call it unreadable. An issue with 1000 events is not a
#: backlog item whose label time we can stand behind, and a stop at the page limit would silently
#: read as "label never applied", so it is an error instead.
MAX_TIMELINE_PAGES = 10

#: Logins that are machinery, not a person answering. `[bot]` is GitHub's own marker; the bare names
#: appear in this repository's history, where an App comment can arrive without the suffix.
BOT_LOGINS = {
    "github-actions",
    "github-actions[bot]",
    "dependabot",
    "dependabot[bot]",
    "renovate",
    "renovate[bot]",
    "copilot",
    "copilot[bot]",
    "misakanet-bot",
}

#: `author_association` values that mean "this person can merge here". Their comments are the ask and
#: the triage, not the answer the wait is waiting for — measured 2026-12-09, the `needs-root-cause`
#: question is posted by the owner minutes after the label, so counting it would report a 100% reply
#: rate on the day the question went out.
MAINTAINER_ASSOCIATIONS = {"OWNER", "MEMBER", "COLLABORATOR"}

#: Bodies that are the intake band talking to itself rather than an answer. The markers are the ones
#: `docs/maintainer/intake-triage.md` §2 and `scripts/emit_intake_receipt.py` already key on.
ASK_MARKERS = ("<!-- needs-root-cause -->", "<!-- misakanet-intake-triage -->")


class ReadError(RuntimeError):
    """The measurement could not be taken. Never downgrade this to a zero."""


@dataclass(frozen=True)
class Aged:
    """One open `needs-info` issue, reduced to the two facts the statistic needs."""

    number: int
    labeled_days: int | None          # None = the label is on the issue, but the timeline has no event
    replied_after: bool = False       # a human other than the asker came back after the label


@dataclass(frozen=True)
class Summary:
    total_open: int                   # every open `needs-info` issue the API returned
    analysed: int                     # how many had their timeline read
    at_least: dict                    # {30: n, 45: n, 60: n}, cumulative
    replied: int                      # among `analysed`
    unlabeled: int                    # among `analysed`: no `labeled` event found
    oldest_days: int | None = None    # the oldest applied label among `analysed`


def is_bot(login: str | None) -> bool:
    """Whether a timeline actor is automation. Case-insensitive: GitHub logins are."""
    name = str(login or "").strip().lower()
    return bool(name) and (name.endswith("[bot]") or name in BOT_LOGINS)


def label_applied_at(events: list[dict], label: str = LABEL) -> datetime | None:
    """When `label` was last applied, from an issue timeline.

    "Last", not first: the band applies the label, and a re-applied label (removed and put back, or
    backfilled twice) must be measured from the moment that is actually in force.
    """
    latest: datetime | None = None
    for event in events:
        if event.get("event") != "labeled":
            continue
        if ((event.get("label") or {}).get("name") or "") != label:
            continue
        when = _parse_time(event.get("created_at"))
        if when is not None and (latest is None or when > latest):
            latest = when
    return latest


def replied_after(events: list[dict], since: datetime) -> bool:
    """Whether a human came back after `since`, where "came back" excludes the ask itself.

    Three things do not count, and each would otherwise make the band look answered:

    * the triage bot's own comment — it fires minutes after the label;
    * the maintainer side (`author_association` OWNER/MEMBER/COLLABORATOR) — that is the person
      asking, and the `needs-root-cause` question lands minutes after the label, so counting it
      reports a 100% reply rate on the day the question went out. This was the first version of
      this function and the 2026-12-09 spot check caught it: #1662 and #4196 both "replied" with
      `Ikalus1988`'s template question;
    * a comment carrying an ask marker (`ASK_MARKERS`), whoever posts it.

    The reporter replying **does** count — that is the exact behaviour the wait is waiting for.
    """
    for event in events:
        if event.get("event") != "commented":
            continue
        when = _parse_time(event.get("created_at"))
        if when is None or when <= since:
            continue
        login = ((event.get("user") or {}).get("login")
                 or (event.get("actor") or {}).get("login"))
        if is_bot(login):
            continue
        if str(event.get("author_association") or "").upper() in MAINTAINER_ASSOCIATIONS:
            continue
        body = str(event.get("body") or "")
        if any(marker in body for marker in ASK_MARKERS):
            continue
        return True
    return False


def summarize(rows: list[Aged], total_open: int) -> Summary:
    """The counts. Pure, so the red cases are testable without a network."""
    at_least = {days: 0 for days in BUCKETS}
    replied = 0
    unlabeled = 0
    ages = []
    for row in rows:
        if row.labeled_days is None:
            unlabeled += 1
            continue
        ages.append(row.labeled_days)
        for days in BUCKETS:
            if row.labeled_days >= days:
                at_least[days] += 1
        if row.replied_after:
            replied += 1
    return Summary(total_open=total_open, analysed=len(rows), at_least=at_least,
                   replied=replied, unlabeled=unlabeled,
                   oldest_days=max(ages) if ages else None)


def render(summary: Summary) -> str:
    """The digest section. Always present, so an empty day cannot look like a failed step."""
    s = summary
    lines = [
        "## ⏳ Waiting on the reporter — `needs-info` "
        "(read-only; nothing here closes an issue)",
        "",
        f"- {s.total_open} open · by time since the label was applied: "
        + " · ".join(f"{days}d+ **{s.at_least.get(days, 0)}**" for days in BUCKETS),
        f"- of those, **{s.replied}** have had a non-bot reply since the label went on "
        "(the band's own ask does not count)",
    ]
    if s.oldest_days is not None:
        # A wall of zeros is indistinguishable from a step that never ran, so the clock is stated:
        # the window is measured from the label, and the first bucket starts at 14 days.
        lines.append(f"- the oldest applied label in that set is {s.oldest_days}d old")
    if s.analysed < s.total_open:
        # Never silent: a partial measurement that reads as a total is the defect this whole
        # section exists to stop.
        lines.append(
            f"- capped at {s.analysed} of {s.total_open} — the buckets and the reply count cover "
            "those issues only (oldest first), not the whole backlog")
    if s.unlabeled:
        lines.append(
            f"- {s.unlabeled} of the {s.analysed} analysed carry `{LABEL}` but had no readable "
            "`labeled` event, so their age is unknown and they are in no bucket")
    lines += [
        "",
        "This is a monitoring surface, not a work queue: it answers whether the "
        "\"wait for the author\" mechanism is alive, and it neither comments, labels, nor closes. "
        "Being quiet never closes an issue here (`.github/workflows/stale.yml`), but an issue that "
        "**only its reporter can unblock** is closed 14 days after the ask "
        "(`close_settled_intakes.needs_info_expired`) — which is why the buckets above are the "
        "countdown, not just a reading.",
    ]
    return "\n".join(lines)


def _parse_time(value) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


#: Substrings that mean "the transport gave up", as opposed to "GitHub answered and said no".
_TRANSIENT_GH_ERRORS = (
    "eof", "connection reset", "connection refused", "timed out", "timeout",
    "tls handshake", "bad gateway", "service unavailable", "internal server error",
)


def _gh(*args: str, attempts: int = 3) -> subprocess.CompletedProcess:
    """`gh api`, retried only on transport failures.

    A dropped connection is not an answer: measured on a proxied host 2026-12-09, a run of this
    script hit `EOF` on two different requests while the identical call succeeded on the next
    attempt. Retrying is bounded and transport-only — a 404/403/422 is returned at once, because
    asking again would produce the same answer and only delay the honest failure. One daily blip
    should not turn the digest red, and three blips in a row should.
    """
    last = None
    for attempt in range(1, attempts + 1):
        proc = subprocess.run(["gh", *args], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            return proc
        last = proc
        stderr = (proc.stderr or "").lower()
        if not any(marker in stderr for marker in _TRANSIENT_GH_ERRORS):
            return proc
        if attempt < attempts:
            time.sleep(2 * attempt)
    return last


def fetch_open(repo: str = REPO) -> list[dict]:
    """Every open issue carrying `needs-info`, oldest-created first.

    Oldest first, because only `--cap` of them get a timeline read and the oldest issues are the
    ones whose label has been on longest — the buckets that matter. The order is fixed here rather
    than left to the API's default so the number is reproducible between runs.
    """
    issues: list[dict] = []
    page = 1
    while True:
        proc = _gh("api",
                   f"repos/{repo}/issues?state=open&labels={LABEL}"
                   f"&sort=created&direction=asc&per_page=100&page={page}")
        if proc.returncode != 0:
            raise ReadError(f"could not list open `{LABEL}` issues (page {page}): "
                            f"{proc.stderr.strip() or f'gh exited {proc.returncode}'}")
        try:
            batch = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise ReadError(f"issue list page {page} was not JSON: {exc}") from exc
        if not isinstance(batch, list):
            raise ReadError(f"issue list page {page} was {type(batch).__name__}, expected a list")
        if not batch:
            return issues
        issues.extend(batch)
        page += 1


def fetch_timeline(repo: str, number: int) -> list[dict]:
    """The issue's timeline, all of it, or a `ReadError`.

    Paginated by hand because `gh api --paginate` concatenates JSON arrays into something that is
    not JSON; `scripts/close_settled_intakes.py` reads the comments endpoint the same way.
    """
    events: list[dict] = []
    for page in range(1, MAX_TIMELINE_PAGES + 1):
        proc = _gh("api", f"repos/{repo}/issues/{number}/timeline?per_page=100&page={page}")
        if proc.returncode != 0:
            raise ReadError(f"could not read the timeline of #{number} (page {page}): "
                            f"{proc.stderr.strip() or f'gh exited {proc.returncode}'}")
        try:
            batch = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError as exc:
            raise ReadError(f"timeline of #{number} page {page} was not JSON: {exc}") from exc
        if not isinstance(batch, list):
            raise ReadError(f"timeline of #{number} page {page} was {type(batch).__name__}")
        if not batch:
            return events
        events.extend(batch)
        if len(batch) < 100:
            return events
    raise ReadError(f"timeline of #{number} is longer than {MAX_TIMELINE_PAGES} pages; "
                    "its label time cannot be read to the end and will not be guessed")


def analyse(issue: dict, events: list[dict], now: datetime) -> Aged:
    applied = label_applied_at(events)
    if applied is None:
        return Aged(number=int(issue.get("number", 0)), labeled_days=None)
    return Aged(number=int(issue.get("number", 0)),
                labeled_days=max(0, (now - applied).days),
                replied_after=replied_after(events, applied))


def collect(repo: str = REPO, cap: int = CAP, now: datetime | None = None) -> Summary:
    """Read the backlog and bucket it. Raises `ReadError` if any part of the read fails."""
    now = now or datetime.now(UTC)
    issues = fetch_open(repo)
    rows = [analyse(issue, fetch_timeline(repo, int(issue.get("number", 0))), now)
            for issue in issues[:cap]]
    return summarize(rows, total_open=len(issues))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=REPO)
    parser.add_argument("--cap", type=int, default=CAP,
                        help=f"issues whose timeline is read (default {CAP}); the rest is reported "
                             "as `capped at N of M`")
    parser.add_argument("--now", default=None,
                        help="ISO timestamp to measure against (default: now)")
    args = parser.parse_args(argv)

    now = _parse_time(args.now) if args.now else datetime.now(UTC)
    if now is None:
        print(f"error: --now {args.now!r} is not an ISO timestamp", file=sys.stderr)
        return 2
    try:
        summary = collect(args.repo, cap=max(1, args.cap), now=now)
    except ReadError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print("error: the buckets were NOT measured — this is not a zero", file=sys.stderr)
        return 2
    print(render(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
