#!/usr/bin/env python3
"""The daily heartbeat: who is calling, what they asked, and whether it helped.

The project's purpose is to be the maintainer's own cross-agent failure memory, so the only
statistics that earn their keep are those three. This script composes them into one digest, and
`.github/workflows/heartbeat.yml` posts that digest as **one comment per UTC day** on the
`heartbeat` issue — the owner reads a notification and does nothing else.

Everything here that decides what a number *means* is a pure function over plain rows, so the
four honesty rules below are testable without a database, and the SQL/HTTP/`gh` plumbing is a thin
shell around them:

1. the client panel says its names are **self-declared** (`clientInfo.name`, or the User-Agent as
   a fallback) — it answers "what name was claimed", never "who this is";
2. our own probes, CI and monitors are a **reviewable list** here, labelled, excluded from the
   external count, and a day that is entirely ours says so in one sentence;
3. the "helped" panel prints **retrievals** and, beside them, the **panel votes vs other votes**
   the worker records per day (`helpful-source`), rates those votes **over retrievals** and not as
   "helpfulness", says out loud that "did this help" is not measured yet, and names failure
   recurrence as the intended next step;
4. a day with no rows says so — `None` (unreadable) and `[]` (genuinely empty) render as two
   different sentences and neither renders as `0`.

Failure recurrence — the KPI of line A — is measured in panel 3, by the same reader that defines
it everywhere else (`scripts/recurrence_report.py`, the single source of the number). It is a
**separate reading inside panel 3**, because it answers a different question from "did it help": it
counts the questions that came *back* after the corpus had already answered them. It carries the
same discipline as the rest of the digest — a failed read is one sentence, not a zero — and it
refuses to be called a help metric, because a repeat cannot distinguish one person coming back
from two people asking the same thing.

One more reading rides along, marked as *not* one of the three: the density of `E4`, the evidence
ladder's top rung, which the worker now confers on `COUNT(DISTINCT client_hint) >= 2`. It needs the
same D1 credential, and a real `0` there is a finding about the design rather than a quiet day.

Why D1 and not the public API for two of these: `/api/analytics` withholds `knowledge_gaps` and
`mcpClients` on purpose (a failed query can be a whole prompt; a client name is someone else's
tooling). This script reads them from `counters` with the same Cloudflare credential the counters
report already uses — it does not change the withhold policy, and it does not carry the
maintainer token (`env.MCP_TOKEN`) anywhere.

Which database matters: the worker writes `counters` and `search_signals` to `OPS_DB`
(`misakanet-ops`), and the same-named tables in the main database are frozen copies (#4696). Both
readers therefore hit `OPS_DB`, and both print the table's own age, because a read pointed at a
stopped copy does not fail — it reports an empty or zero panel, which reads as a quiet day.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Mirrors of the worker's constants (`workers/register-proxy-sw.js`). Duplicated rather than
# imported: this script reads the *table*, and a rename on the worker side should show up here as
# "no rows for this day" instead of as a confidently wrong number. `workers/mcp-client-dimension.test.mjs`
# pins the worker's own spelling, and `tests/test_heartbeat_report.py` asserts these copies still
# match it — the mirror may be independent at run time, it may not be allowed to drift at review time.
MCP_CLIENT_BUCKET_PREFIX = "mcpclient:"
TRAFFIC_SCOPE = "traffic"
GAP_SCOPE = "gap"
TRAFFIC_TYPES = ("mcp", "agent", "crawler", "pageview")

#: The worker's third scope this digest reads: one row per *source-tagged* helpful vote,
#: `scope='helpful-source'`, `bucket` = the vote's `source` label, `period` = the UTC day, `count`
#: = votes that day. Written since 2026-10-16 and, until this reading, read by nothing — which is
#: what issue #3510 is about: a measurement nothing reads cannot answer the question it was added
#: for, which is whether the panel raises the rate at which a human judgment gets recorded.
HELPFUL_SOURCE_SCOPE = "helpful-source"

#: The constant label the DSH panel posts with every vote (`lib/client.js`,
#: `var HELPFUL_SOURCE = "dsh-web";`). It is a **surface name, not an identity**: the same string
#: for every person, install and session. That is precisely why the digest may group by it, and
#: precisely why it must not group by anything finer — a per-person or per-session cut would
#: convert a privacy promise into a column.
PANEL_VOTE_SOURCE = "dsh-web"

#: The telemetry database. The worker writes `search_signals` **and** `counters` through
#: `opsD1(env)` (`MISAKANET_OPS_D1` → `misakanet-ops`), so that database holds the live copies. The
#: same-named tables in the main database are frozen copies — `search_signals` stopped on
#: 2026-10-26 16:27, `counters` during 2026-10-27 (#4696) — and reading them does not fail: it
#: returns an old or empty table, which the panels then describe as a quiet day. `lesson_usage`
#: and the lesson tables really do live in the main database and are still read from there.
OPS_DB = "misakanet-ops"
MAIN_DB = "misakanet-db"

# The intake funnel is a fourth panel (2026-10-30). It reads issue state and lesson provenance rather
# than the counters table, so it lives in its own module with its own tests, and a failure to import it
# must degrade to one reported line instead of taking the digest down.
try:
    # `python3 scripts/heartbeat_report.py` puts `scripts/` on sys.path, not the repository root, and
    # the import below is absolute (`scripts.pipeline_status`) — so the root has to be there first, or
    # the panel silently degrades to "not compiled into this checkout" under the scheduled run.
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from scripts import pipeline_status  # noqa: F401 — the module is optional for the other panels
except Exception:  # pragma: no cover — a checkout without scripts/ still has three panels
    pipeline_status = None  # type: ignore[assignment]

# The recurrence reading (2026-12-04). `scripts/recurrence_report.py` is the **single source** of
# the recurrence number: the window, the threshold, the normalization, the shape predicate and the
# probe exclusion all live there, and this composer only renders what it returns. A missing module
# degrades the reading to one reported line instead of taking the digest down — the same rule the
# pipeline panel follows.
try:
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    from scripts import recurrence_report  # noqa: F401 — the module is optional for the other panels
except Exception:  # pragma: no cover — a checkout without scripts/ still has the other panels
    recurrence_report = None  # type: ignore[assignment]

#: The vote reading covers this many UTC days, ending on the reported day. Seven, because that is
#: the window the retrieval counts beside it already use (`/api/analytics`), and a ratio whose
#: numerator and denominator cover different spans is not a ratio.
VOTE_WINDOW_DAYS = 7

#: What panel 3 already calls a retrieval: a `lesson_usage` row with this event. Duplicated rather
#: than imported for the same reason as the constants above — this script reads the *table*.
RETRIEVAL_EVENT = "get_lesson"

#: `boundText()` bounds an analytics *display* string to this; a `gap` bucket is a normalized
#: query with no bound at all, which is why the redaction below is not decoration.
ANALYTICS_TEXT_LIMIT = 120

#: How much of an unanswered query this public comment will repeat. The full row is available to
#: the maintainer token; the comment is world-readable, so the bound is deliberately short.
GAP_TEXT_DISPLAY_LIMIT = 60

#: How many recurring questions the digest repeats. The **rate** is the KPI; the list is the
#: reading aid, and the digest is a public comment — so the text goes through the same redaction as
#: every other query text here.
RECURRING_LIST_LIMIT = 5

# ── The self/bot/monitor parameter (honesty rule 2) ──────────────────────────────────────────
#
# A digest that lets our own probes stand in for adoption is an echo, not a pulse. Every name
# below is *ours*, and this list is the parameter: adding to it is a review act, because a wrong
# entry converts somebody else's usage into "self-produced", which is the one error this panel
# exists to prevent.
#
# The `misakanet-` prefix is the house convention — `grep -rn "User-Agent" scripts/ packages/
# integrations/` finds `misakanet-install-smoke`, `misakanet-doctor`, `misakanet-setup`,
# `misakanet-cli`, `misakanet-site-activity` and friends — so a new probe is labelled without an
# edit here. The bare names were read off the repository's own call sites
# (`scripts/install_smoke.py`, `scripts/doctor.py`, `scripts/check_wheel_starts.py`,
# `scripts/cf_mcp_auth.py`, `tests/test_mcp_first_call_journey.py`,
# `workers/mcp-anonymous-read.test.mjs`, `packages/misakanet-setup/scripts/e2e-packaged-install.mjs`).
SELF_PRODUCED_PREFIXES = ("misakanet-",)
SELF_PRODUCED_NAMES = frozenset({
    "probe", "test", "journey-test", "health", "wheel-smoke", "mcp", "github-actions",
})

#: Names that identify a *runtime or HTTP client*, not a caller. `curl-8.5.0`, `node`,
#: `python-requests-2.31`: the worker's sanitiser lowercases and turns `[^a-z0-9._-]+` into `-`,
#: so the version arrives glued on with a dash. These are external and unattributable in both
#: directions — they could be a stranger or our own CI — and saying so is the honest reading.
RUNTIME_NAME_SHAPE = re.compile(
    r"^(?:node|node-fetch|node\.js|undici|curl|wget|python|python-requests|httpx|aiohttp|axios"
    r"|okhttp|java|go-http-client|wrangler|libwww-perl|postmanruntime|unknown|-)(?:[-/].*)?$"
)

# ── Generic strings that are not failure topics (rule 2's neighbour) ─────────────────────────
#
# `top_searches` is a `GROUP BY` over whatever text the caller sent. Measured live 2026-10-16, the
# top ten carried `npm run build` (21 calls), `init` (12) and `start` (8) beside real topics —
# averaging those in inflates "demand" with strings that name no problem. They are marked and kept
# visible, not filtered out: a silent filter would be the same dishonesty in the other direction.
GENERIC_QUERIES = frozenset({
    "init", "start", "stop", "run", "build", "install", "test", "help", "hi", "hello",
    "npm run", "npm run build", "npm install", "npm test", "npm start", "pip install",
})

#: The evidence ladder's top rung, as the worker defines it: a lesson retrieved by this many
#: *distinct* observed clients is `E4`. The worker's own constant is `E4_MIN_DISTINCT_CLIENTS`
#: (`workers/register-proxy-sw.js`, next to `countDistinctRetrievingClients`), and
#: `tests/test_heartbeat_report.py` fails if the two disagree — this mirror exists so the digest can
#: print the threshold it measured against, not so it can drift.
E4_MIN_DISTINCT_CLIENTS = 2

#: One row, four numbers. Held as a module constant so the test suite can run **this exact text**
#: against `sqlite3` and the worker's own `CREATE TABLE`, which is the only way to check the query's
#: selection semantics without production D1.
#:
#: `client_hint` is written only for a caller that sends a `client_id` / `X-MisakaNet-Client`, so the
#: fourth number under-counts by construction — a property, not a defect, and the panel says so.
E4_SQL = """SELECT
  COALESCE(SUM(n), 0)        AS rows_total,
  COALESCE(SUM(solved_n), 0) AS rows_solved,
  COUNT(top_id)              AS lessons_seen,
  COALESCE(SUM(CASE WHEN clients >= {threshold} THEN 1 ELSE 0 END), 0) AS e4_lessons,
  MAX(newest)                AS newest
FROM (
  SELECT top_id,
         COUNT(*)  AS n,
         SUM(CASE WHEN solved = 1 THEN 1 ELSE 0 END) AS solved_n,
         COUNT(DISTINCT CASE
                 WHEN client_hint IS NOT NULL AND client_hint <> '' THEN client_hint
               END)   AS clients,
         MAX(created_at) AS newest
    FROM search_signals
   GROUP BY top_id
)""".replace("{threshold}", str(E4_MIN_DISTINCT_CLIENTS))

#: Substrings that make a failed query look like a prompt rather than a query. Together with the
#: length bound and a newline check this is what keeps a public comment from republishing the
#: text `/api/analytics` withholds. It is a heuristic and is described as one.
PROMPT_MARKERS = (
    "you are", "as an ai", "ignore previous", "ignore all previous", "system prompt",
    "assistant:", "please ", "i want you", "write me", "act as ", "your task",
)

DAY_MARKER = "<!-- heartbeat-day:{day} -->"
ISSUE_MARKER = "<!-- heartbeat-issue -->"

#: The reason strings are pasted into a **public** comment, so they are flattened to one short
#: line first: an unflattened `wrangler` error carries ANSI colour codes and newlines, which both
#: breaks the markdown table it lands in and buries the one sentence that matters.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
REASON_LIMIT = 200


def reason_text(error: object) -> str:
    """One line, no escape codes, bounded — safe to paste into a public markdown table cell."""
    flat = " ".join(_ANSI.sub("", str(error)).split())
    return flat[:REASON_LIMIT]


# ── Pure composers ──────────────────────────────────────────────────────────────────────────

def day_marker(day: str) -> str:
    """The per-day token that makes a re-run edit today's comment instead of posting a second."""
    return DAY_MARKER.format(day=day)


def load_comments(text: str) -> list[dict]:
    """Comment objects from either a JSON array or JSON Lines.

    `gh api --paginate` concatenates one array per page, which is not one JSON document; the
    workflow asks `--jq '.[]'` for JSON Lines instead, and this reads both so a hand-saved file
    works too.
    """
    text = text.strip()
    if not text:
        return []
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(document, dict):
        return [document]
    return list(document)


def find_comment_for_day(comments: list[dict], day: str) -> int | None:
    """The id of the comment already carrying `day`'s marker, or `None`.

    Idempotency lives here rather than in shell: the workflow pipes the issue's comments through
    this function, so "update instead of post twice" is the same rule the tests exercise.
    """
    marker = day_marker(day)
    for comment in comments:
        if marker in str(comment.get("body") or ""):
            return int(comment["id"])
    return None


def result_rows(payload: str) -> list[dict]:
    """Rows out of a `wrangler d1 execute --json` payload, or out of a bare row array.

    Wrangler answers with a list of result envelopes (`[{"results": [...], "success": true}]`); the
    fixtures in `tests/` and `--counters-json` pass the row array directly. An envelope that carries
    an `error` is skipped rather than turned into a row — a failed query must not become a row of
    zeroes at the call site that reads it.
    """
    document = json.loads(payload)
    if isinstance(document, dict):
        document = [document]
    rows: list[dict] = []
    for envelope in document:
        if not isinstance(envelope, dict):
            continue
        if isinstance(envelope.get("results"), list):
            rows.extend(envelope["results"])
        elif "error" not in envelope:
            rows.append(envelope)
    return rows


def _scope_rows(rows, scope: str, day: str) -> list[dict]:
    return [row for row in (rows or []) if row.get("scope") == scope and row.get("period") == day]


def traffic_class_counts(rows, day: str) -> dict[str, int] | None:
    """Today's counts for the four classes the worker classifies every request into.

    `None` means the rows could not be read; `{}` means they were read and held nothing. The two
    are different answers and the caller renders them differently (rule 4).
    """
    if rows is None:
        return None
    counts = {name: 0 for name in TRAFFIC_TYPES}
    seen = False
    for row in _scope_rows(rows, TRAFFIC_SCOPE, day):
        bucket = str(row.get("bucket") or "")
        if bucket in counts:
            counts[bucket] += int(row.get("count") or 0)
            seen = True
    return counts if seen else {}


def client_counts(rows, day: str) -> dict[str, int] | None:
    """Today's calls per self-declared client name, keys stripped of the `mcpclient:` prefix."""
    if rows is None:
        return None
    counts: dict[str, int] = {}
    for row in _scope_rows(rows, TRAFFIC_SCOPE, day):
        bucket = str(row.get("bucket") or "")
        if bucket.startswith(MCP_CLIENT_BUCKET_PREFIX):
            name = bucket[len(MCP_CLIENT_BUCKET_PREFIX):] or "unknown"
            counts[name] = counts.get(name, 0) + int(row.get("count") or 0)
    return counts if counts else {}


def gap_counts(rows, day: str) -> dict[str, int] | None:
    """Today's unanswered queries, keyed on the worker's normalized query text."""
    if rows is None:
        return None
    counts: dict[str, int] = {}
    for row in _scope_rows(rows, GAP_SCOPE, day):
        query = str(row.get("bucket") or "")
        counts[query] = counts.get(query, 0) + int(row.get("count") or 0)
    return counts if counts else {}


def window_days(day: str, span: int = VOTE_WINDOW_DAYS) -> list[str]:
    """The `span` UTC days ending on `day`, oldest first."""
    end = date.fromisoformat(day)
    return [(end - timedelta(days=offset)).isoformat() for offset in range(span - 1, -1, -1)]


def helpful_vote_rows(rows, days) -> list[tuple[str, int, int]] | None:
    """`(day, panel votes, other votes)` for each of `days`, oldest first.

    Both numbers are a sum of `count` over `helpful-source` rows for that `period` — panel is the
    `bucket` equal to `PANEL_VOTE_SOURCE`, other is every other `bucket` in the scope. **Every day
    gets a row**, including one with no rows at all: the worker writes one counter row per
    source-tagged vote, so a day with no `helpful-source` row is zero such votes, not a missing
    measurement. That is the one place in this digest where an empty read *is* a zero — `traffic`
    is bumped on every request so its emptiness means a broken store, while a vote happens rarely
    and its absence means nobody voted. `None` in is still `None` out: an unreadable counter is
    never a zero (rule 4).
    """
    if rows is None:
        return None
    by_day = {day: {} for day in days}
    for row in rows or []:
        if row.get("scope") != HELPFUL_SOURCE_SCOPE:
            continue
        period = str(row.get("period") or "")
        if period not in by_day:
            continue
        source = str(row.get("bucket") or "")
        by_day[period][source] = by_day[period].get(source, 0) + int(row.get("count") or 0)
    out: list[tuple[str, int, int]] = []
    for day in days:
        sources = by_day[day]
        panel = sources.get(PANEL_VOTE_SOURCE, 0)
        other = sum(count for name, count in sources.items() if name != PANEL_VOTE_SOURCE)
        out.append((day, panel, other))
    return out


def retrieval_counts(rows) -> dict[str, int] | None:
    """`{day: retrievals}` from per-day `lesson_usage` rows, or `None` when they could not be read.

    The denominator of the vote ratio. Every retrieval writes one `lesson_usage` row, so a day
    missing from this map is a day of zero retrievals — the same reasoning that makes a missing
    `helpful-source` row a zero — and is filled in as `0` by the caller. Accepts either the row
    list the SQL returns (`[{day, count}]`) or the map this function itself produces, so a saved
    payload round-trips.
    """
    if rows is None:
        return None
    if isinstance(rows, dict):
        return {str(day): int(count or 0) for day, count in rows.items()}
    counts: dict[str, int] = {}
    for row in rows or []:
        counts[str(row.get("day") or "")] = int(row.get("count") or 0)
    return counts


def vote_rate(votes: int, retrievals: int | None) -> str:
    """The ratio cell: `n/d = rate`, or `—` when the denominator cannot carry one.

    Printed as an explicit fraction so the two numbers and their quotient appear together: a rate
    with its numerator and denominator erased is a rate nobody can re-derive. `retrievals is None`
    means the denominator could not be read, and `0` means there was nothing to divide by — both
    render as `—`, never as `0`, because neither is a measured rate of zero.
    """
    if not retrievals:
        return "—"
    return f"{votes}/{retrievals} = {votes / retrievals:.2f}"


def e4_density(row: dict | None) -> dict | None:
    """The E4 count and its three denominators, from the single row `E4_SQL` returns.

    `None` in, `None` out: a failed read is not a density of zero, and the panel renders the two
    differently (rule 4) — which matters more here than anywhere else in the digest, because a real
    zero is a *finding* and a failed read is not.
    """
    if not row or "e4_lessons" not in row:
        return None
    return {
        "e4_lessons": int(row.get("e4_lessons") or 0),
        "lessons_seen": int(row.get("lessons_seen") or 0),
        "rows_total": int(row.get("rows_total") or 0),
        "rows_solved": int(row.get("rows_solved") or 0),
        "newest": row.get("newest"),
    }


def classify_client(name: str) -> str:
    """`self` (ours), `runtime` (a runtime name, not a caller), or `external`."""
    if name in SELF_PRODUCED_NAMES or name.startswith(SELF_PRODUCED_PREFIXES):
        return "self"
    if RUNTIME_NAME_SHAPE.match(name):
        return "runtime"
    return "external"


def client_label(name: str) -> str:
    """The sentence that stops a count from reading as an identity."""
    kind = classify_client(name)
    if kind == "self":
        return "self-produced (ours) — not adoption"
    if kind == "runtime":
        # `unknown` is the sanitiser's bucket for a client that named itself with nothing; a
        # runtime name is a client that named itself with its own runtime. Both are unattributable,
        # but only one of them is a name at all, and the label says which.
        if name in {"unknown", "-", ""}:
            return "external, unclaimed — the empty-name bucket"
        return "external, unclaimed — runtime name only, no identity claimed"
    return "external, unclaimed"


def split_clients(counts: dict[str, int]) -> tuple[list[tuple[str, int]], list[tuple[str, int]]]:
    """`(ours, external_and_unclaimed)`, each sorted by calls then name.

    The split is the point: only the second list can be evidence that somebody outside called.
    """
    ours, external = [], []
    for name, count in counts.items():
        (ours if classify_client(name) == "self" else external).append((name, count))
    order = lambda pair: (-pair[1], pair[0])  # noqa: E731 — a key, not a function anyone calls
    return sorted(ours, key=order), sorted(external, key=order)


def is_generic_query(query: str) -> bool:
    return query.strip().lower() in GENERIC_QUERIES


def looks_like_prompt(text: str) -> bool:
    """Is this failed *query* actually something else a caller sent?

    The `gap` bucket is `query.toLowerCase().trim()` with no length bound, and the public API
    withholds it for exactly this reason: a caller can send a whole prompt, and the counter keeps
    it. This comment is public too, so a prompt-shaped row is replaced rather than repeated.
    """
    lowered = text.lower()
    return (
        "\n" in text or "\r" in text
        or len(text) > GAP_TEXT_DISPLAY_LIMIT
        or any(marker in lowered for marker in PROMPT_MARKERS)
    )


def redact_public_query(query: str) -> str:
    """A query as it may appear in a public comment: short, or marked as withheld."""
    if looks_like_prompt(query):
        return "<withheld: prompt-like text, not a query>"
    cleaned = "".join(char for char in query if char.isprintable()).strip()
    if len(cleaned) > GAP_TEXT_DISPLAY_LIMIT:
        return "<withheld: prompt-like text, not a query>"
    return cleaned or "<empty query>"


def redact_gap_query(query: str) -> str:
    """A failed query as it may appear in a public comment: short, or marked as withheld."""
    return redact_public_query(query)


def _table(header: list[str], rows: list[list[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def _sorted_top(counts: dict[str, int], limit: int) -> list[tuple[str, int]]:
    return sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]


def _window_baseline(series: list[dict], day: str) -> tuple[int | None, float | None]:
    """Peak and median over the **complete** days of the window — the day itself is partial.

    #4640's finding was a display defect, not a data one: the line printed `229 rows` with nothing
    to compare it to, so a −74% move read as a number instead of as a finding. The denominator has
    to exclude today (a partial bucket would drag the median down every morning) and it has to be
    the median rather than the mean (one launch spike must not make every ordinary day look dead).
    """
    complete = [int(row.get("count") or 0) for row in series if row.get("day") != day]
    if not complete:
        return None, None
    ordered = sorted(complete)
    mid = len(ordered) // 2
    median = (ordered[mid] if len(ordered) % 2
              else (ordered[mid - 1] + ordered[mid]) / 2)
    return max(complete), float(median)


def _baseline_note(series: list[dict], day: str) -> str:
    """` · 窗口峰值 X · 中位 Y`, or nothing when the window has no complete day to measure."""
    peak, median = _window_baseline(series, day)
    if peak is None or median is None:
        return ""
    return f" Window peak **{peak}** · median **{median:g}** over the complete days."


def pulse_line(analytics: dict | None, day: str, errors: dict[str, str]) -> list[str]:
    """The one-line trajectory: `lesson_usage` rows per UTC day, plus today's own count."""
    if analytics is None:
        return [f"**pulse** — ⚠️ `/api/analytics` could not be read for {day} "
                f"({errors.get('analytics', 'no reason recorded')}). This line is not a zero."]
    series = analytics.get("daily_requests") or []
    if not series:
        return [f"**pulse** — `/api/analytics` recorded no `lesson_usage` rows in its day-aligned "
                f"7-day window, so there is no trajectory to draw for {day}."]
    today = next((row for row in series if row.get("day") == day), None)
    history = " · ".join(str(row.get("count")) for row in series)
    baseline = _baseline_note(series, day)
    if today is None:
        return [f"**pulse** — no `lesson_usage` row for {day} itself; the API's day-aligned window "
                f"(UTC, oldest day complete) reads {history} rows per day, oldest first (a day with "
                f"no row is not a day with zero rows).{baseline}"]
    # The marker #4640 asked for: more than half below the window median is a shape, not a number.
    peak, median = _window_baseline(series, day)
    count = int(today.get("count") or 0)
    marker = ""
    if median:
        if count < median / 2:
            marker = "▼ "
        share = round((count - median) / median * 100)
        vs = f" ({share:+d}% vs the window median)"
    else:
        vs = ""
    return [f"**pulse** — {marker}{count} `lesson_usage` rows on {day}{vs}; the API's day-aligned "
            f"window (UTC) reads {history} rows per day, oldest first — the oldest day is complete "
            f"and {day} itself is partial.{baseline}" ]


def panel_who(counters, day: str, errors: dict[str, str],
              intake_bot: dict[str, int] | None = None) -> list[str]:
    """Panel 1 — who is calling, with rule 1's sentence attached to the names."""
    lines = ["## 1 · Who is calling", ""]
    lines += [
        "> **These names are self-declared.** Each is `clientInfo.name` from the MCP `initialize`",
        "> handshake, or the `User-Agent` when a client sends none, lowercased and cut to 32",
        "> characters. It records **what a caller claimed**, never who it is: one agent with many",
        "> names and many agents sharing one name are identical here. It is not a user count.",
        "",
    ]

    classes = traffic_class_counts(counters, day)
    if classes is None:
        lines += [f"⚠️ **The traffic classes could not be read for {day}** "
                  f"({errors.get('counters', 'no reason recorded')}). This is not a zero — a "
                  f"counter that cannot be read and a counter that is genuinely empty are two "
                  f"different answers.", ""]
    elif not classes:
        lines += [f"The worker recorded no traffic-class rows for {day}. That is what an empty "
                  f"counter looks like, not a measurement of a quiet day.", ""]
    else:
        rendered = " · ".join(f"`{name} {classes.get(name, 0)}`" for name in TRAFFIC_TYPES)
        lines += [f"**calls on {day}** by traffic class: {rendered}", ""]

    # The marketplace action, counted by the only mark it leaves. GitHub exposes no install metric
    # for an action, so this line is the whole of what anyone can know: how many intake-bot runs
    # called MisakaNet at all. It is a run count, not a user count — one repository can run the
    # action on every push.
    if intake_bot is not None:
        total = sum(intake_bot.values())
        detail = ", ".join(f"`{ua}` {n}" for ua, n in list(intake_bot.items())[:3]) or "none"
        lines += ["", f"**marketplace action** (`misakanet-intake-bot`): {total} run(s) — {detail}",
                  "- counted from `lesson_usage.user_agent`. GitHub Marketplace reports no install "
                  "or usage metrics, so this is the only number that exists; a run is a row, not a "
                  "person.", ""]

    counts = client_counts(counters, day)
    if counts is None:
        lines += [f"⚠️ **The self-declared client rows could not be read for {day}** "
                  f"({errors.get('counters', 'no reason recorded')}). Not a zero.", ""]
        return lines
    if not counts:
        lines += [f"No self-declared client rows were recorded for {day}. That is an empty store, "
                  f"not a statement that nobody called: only the `initialize` handshake writes "
                  f"one, so a client that skips it never enters this panel.", ""]
        return lines

    ours, external = split_clients(counts)
    named = sum(counts.values())
    lines += [f"**self-declared client names, {day}**", ""]
    shown = (ours + external)[:12]
    lines += _table(
        ["name (self-declared)", "calls", "what it is"],
        [[name, str(count), client_label(name)] for name, count in shown],
    )
    if len(counts) > len(shown):
        # Truncation is stated rather than silent: a table that stops at twelve without saying so
        # reads as the complete list.
        lines += ["", f"… {len(counts) - len(shown)} more self-declared names with fewer calls"]
    lines += ["", f"- named calls on {day}: **{named}**; only `initialize` carries a name, so this "
                  f"counts handshakes, not calls."]
    lines += [f"- **self-produced (ours): {sum(count for _, count in ours)}** — our own CI, probes "
              f"and monitors. Labelled, and never counted as adoption."]
    if external:
        external_total = sum(count for _, count in external)
        lines += [f"- **external, unclaimed: {external_total}** — a name that is not ours, so it "
                  f"counts calls by claimed name, not callers."]
    else:
        lines += ["- **every named call on this day was self-produced**: "
                  f"{named} of {named}. This day says nothing about adoption — the pulse here is "
                  "our own."]
    lines += [""]
    return lines


def panel_what(counters, analytics: dict | None, day: str, errors: dict[str, str]) -> list[str]:
    """Panel 2 — what they asked, and what the worker could not answer."""
    lines = ["## 2 · What they asked", ""]

    if analytics is None:
        lines += [f"⚠️ **`/api/analytics` could not be read for {day}** "
                  f"({errors.get('analytics', 'no reason recorded')}). Top searches and intents "
                  f"are missing, not zero.", ""]
    else:
        searches = analytics.get("top_searches") or []
        if searches:
            lines += ["**top searches — rolling 7 days** (`lesson_usage`, `event='search'`):", ""]
            lines += _table(
                ["query", "calls", "note"],
                [[str(row.get("query", "")), str(row.get("count", 0)),
                  "generic string — not a failure topic" if is_generic_query(
                      str(row.get("query", ""))) else ""]
                 for row in searches],
            )
            if any(is_generic_query(str(row.get("query", ""))) for row in searches):
                lines += ["", "_Generic strings are marked rather than averaged in: they are the "
                              "string `npm run build`, not a problem anyone hit, and a count that "
                              "mixes them with failure topics measures the mix._"]
            lines += ["", "_Our own probes are not in this list: `/api/analytics` drops rows whose "
                          "`user_agent` starts with `misakanet-` (the TTFB bench and the body probe "
                          "search against production). Until 2026-12-04 those probes sent no "
                          "`User-Agent`, so their one fixed query — a real lesson title — took the "
                          "top of this ranking and made our own footsteps look like demand._"]
        else:
            lines += [f"`/api/analytics` returned no search rows in its 7-day window for {day}."]
        lines += [""]

        intents = analytics.get("intents") or []
        if intents:
            lines += ["**declared intents — rolling 7 days**: " + " · ".join(
                f"`{row.get('intent')}` {row.get('count')}" for row in intents), ""]
        else:
            lines += ["**declared intents — rolling 7 days**: none recorded in the window. "
                      "(No intent rows is a reading of the store, not evidence that nobody had an "
                      "intent.)", ""]

    gaps = gap_counts(counters, day)
    if gaps is None:
        lines += [f"⚠️ **The unanswered-query rows could not be read for {day}** "
                  f"({errors.get('counters', 'no reason recorded')}). Not a zero.", ""]
        return lines
    if not gaps:
        lines += [f"**unanswered on {day}**: the `gap` counter recorded no rows for that day — no "
                  f"zero-result search was logged that day.", ""]
        return lines

    top = _sorted_top(gaps, 8)
    miss_total = sum(gaps.values())
    lines += [f"**unanswered on {day}** (`counters` scope `gap`: queries that matched nothing and "
              f"that no lesson covers): **{len(gaps)} distinct, {miss_total} misses**", ""]
    lines += [f"- `{redact_gap_query(query)}` ×{count}" for query, count in top]
    if len(gaps) > len(top):
        lines += [f"- … {len(gaps) - len(top)} more distinct queries"]
    lines += ["",
              "_A `gap` bucket is a normalized query with no length bound, so a caller can leave a "
              "whole prompt in it — which is why `/api/analytics` withholds this field and why only "
              "short query-shaped text is repeated here. Prompt-like rows are marked, not printed; "
              "the full rows are readable with the maintainer token._", ""]
    return lines


def panel_helped(counters, analytics: dict | None, retrievals: dict[str, int] | None,
                 day: str, errors: dict[str, str]) -> list[str]:
    """Panel 3 — retrievals, the vote counts beside them, and the plain statement that help is
    not measured yet."""
    lines = ["## 3 · Whether it helped", ""]
    lines += ["**This panel cannot answer that question yet, and it will not pretend otherwise.**",
              ""]

    if analytics is None:
        lines += [f"⚠️ **`/api/analytics` could not be read for {day}** "
                  f"({errors.get('analytics', 'no reason recorded')}), so the per-lesson retrieval "
                  f"counts are missing. Not a zero.", ""]
    else:
        lessons = analytics.get("top_lessons") or []
        if lessons:
            lines += ["**top lessons — rolling 7 days** (`lesson_usage`, `event='get_lesson'`), i.e. "
                      "**how often a lesson was retrieved**:", ""]
            lines += _table(
                ["lesson", "retrievals (7d)"],
                [[str(row.get("lesson_id", "")), str(row.get("count", 0))] for row in lessons],
            )
            lines += [""]
        else:
            lines += ["`/api/analytics` returned no `get_lesson` rows in its 7-day window — no "
                      "retrieval was recorded, which is not the same as no lesson helping.", ""]

    lines += helpful_vote_lines(counters, retrievals, day, errors)

    lines += ["**Not measured: did this help?** A retrieval is a lesson that was *fetched*. "
              "Fetched is not fixed, and nothing here records whether the caller's problem went "
              "away — no vote, no follow-up, no identifier. There is no help number in this "
              "digest, only retrieval counts and vote counts.", "",
              "The closest thing to that signal is **failure recurrence**: a normalized query that "
              "comes back on a later day is a signal the earlier answer did not stick. It is "
              "observable without any identifier — the matched searches carry their query text and "
              "their `created_at` — so it needs no worker change and no client change, and it is "
              "measured in the reading below. It is not a help metric either: a repeat is an upper "
              "bound, because one person coming back and two people asking the same thing are the "
              "same observation.", ""]
    return lines


def panel_recurrence(recurrence: dict | None, error: str, day: str) -> list[str]:
    """The recurrence reading: the KPI of line A, inside panel 3.

    `recurrence` is the payload `scripts/recurrence_report.py` returns — the summary row, the
    recurring questions and the window they were measured over. **Every number in it comes from
    there**: the window, the threshold, the normalization, the shape predicate and the probe
    exclusion are defined in that one module, so the digest cannot drift away from the number the
    rest of the repository quotes.

    `None` means the read failed, and the panel says so in one sentence: a failed read is not a
    rate of zero (rule 4), and a zero rate would be a finding.
    """
    lines = ["### Failure recurrence — the closest thing to \"did it stick?\"", ""]
    if recurrence_report is None:  # pragma: no cover — only when the module is missing
        return lines + ["**Not compiled into this checkout** — `scripts/recurrence_report.py` is "
                        "missing, so the recurrence number is not in this digest.", ""]
    summary = (recurrence or {}).get("recurrence") or {}
    if not summary:
        reason = f" ({error})" if error else " (no reason recorded)"
        return lines + [f"⚠️ **The recurrence reading could not be read{reason}.** That is a "
                        "failed read, not a rate of zero: the KPI is missing from this digest "
                        "rather than measured as zero.", ""]

    window_days = int((recurrence or {}).get("window_days") or 0)
    min_days = int((recurrence or {}).get("min_recurring_days") or 0)
    distinct = int(summary.get("distinct_queries") or 0)
    recurring = int(summary.get("recurring_queries") or 0)
    same_lesson = int(summary.get("recurring_same_lesson_pairs") or 0)
    rate = summary.get("rate")
    rate_text = "—" if rate is None else f"{rate * 100:.1f}%"

    lines += [f"**recurrence rate = {recurring:,} / {distinct:,} = {rate_text}** — {recurring:,} of "
              f"{distinct:,} distinct questions came back on **{min_days} or more distinct days** "
              f"inside the {window_days} days ending on {day}. {same_lesson:,} of them came back "
              "*with the same lesson* every time — a subset of the number above, not a rival rate.", ""]
    lines += [f"- matched searches in the window: **{int(summary.get('window_rows') or 0):,}** · "
              f"rejected by the shape predicate (a pasted prompt or a one-word literal is not a "
              f"question): **{int(summary.get('unshapeable_rows') or 0):,}** · our own probes "
              f"subtracted by client id "
              f"(`{'`, `'.join((recurrence or {}).get('probe_client_ids') or [])}`): "
              f"**{int(summary.get('probe_rows_excluded') or 0):,}**", ""]

    recurring_rows = (recurrence or {}).get("recurring") or []
    if recurring_rows:
        lines += ["**The recurring questions** — the rate is the KPI; this is the list:", ""]
        for row in recurring_rows[:RECURRING_LIST_LIMIT]:
            days = int(row.get("days") or 0)
            lessons = int(row.get("lessons") or 0)
            lines.append(f"- `{redact_public_query(str(row.get('query') or ''))}` — {days} "
                         f"day{'' if days == 1 else 's'}, {lessons} "
                         f"lesson{'' if lessons == 1 else 's'}")
        if len(recurring_rows) > RECURRING_LIST_LIMIT:
            lines.append(f"- … {len(recurring_rows) - RECURRING_LIST_LIMIT} more recurring "
                         "questions (the full list is in `scripts/recurrence_report.py --json`)")
        lines += [""]

    lines += staleness_sentence(summary.get("newest"), day, int(summary.get("window_rows") or 0))
    lines += ["**What this number is, and what it is not.** It is an **upper bound**: without an "
              "identifier, \"the same person came back because the lesson did not help\" and \"a "
              "different person asked the same thing\" are the same observation. It is **not** a "
              "help metric and **not** a failure rate — a question that did not come back does not "
              "mean the lesson fixed anything. What it measures is narrow and worth having: how "
              "often a question returns after the corpus has already answered it.", ""]
    lines += ["Read from `search_signals` in the live telemetry database by "
              "`scripts/recurrence_report.py`, which is the single source of this number: the "
              "window, the threshold, the normalization and the probe exclusion are defined there "
              "and nowhere else.", ""]
    return lines


def helpful_vote_lines(counters, retrievals: dict[str, int] | None, day: str,
                       errors: dict[str, str]) -> list[str]:
    """Panel 3's vote reading: panel votes vs other votes, per day, over retrievals (#3510).

    The question the panel was built to move — *does the panel raise the rate at which a human
    judgment gets recorded?* — is answered here from two rows the worker already writes: the
    `helpful-source` counters (the numerator) and `lesson_usage` retrievals (the denominator). The
    denominator is stated as what it is, and the rate is named as what it is.
    """
    days = window_days(day)
    votes = helpful_vote_rows(counters, days)
    if votes is None:
        return [f"⚠️ **The `helpful-source` vote rows could not be read for {day}** "
                f"({errors.get('counters', 'no reason recorded')}). Not a zero: an unreadable "
                f"counter and a day with no votes are two different answers.", ""]

    rows = []
    for vote_day, panel, other in votes:
        day_retrievals = None if retrievals is None else retrievals.get(vote_day, 0)
        total = panel + other
        rows.append([vote_day, str(panel), str(other),
                     "—" if day_retrievals is None else str(day_retrievals),
                     vote_rate(total, day_retrievals)])

    lines = [f"**helpful votes by day — the {VOTE_WINDOW_DAYS} days ending on {day}** "
             f"(`counters` scope `{HELPFUL_SOURCE_SCOPE}`):", ""]
    lines += _table(
        ["day", f"panel votes (`{PANEL_VOTE_SOURCE}`)", "other votes", "retrievals",
         "votes / retrievals"],
        rows,
    )
    lines += [""]

    panel_total = sum(panel for _, panel, _ in votes)
    other_total = sum(other for _, _, other in votes)
    if retrievals is None:
        lines += [f"⚠️ **The retrieval denominator could not be read for the window ending {day}** "
                  f"({errors.get('retrievals', 'no reason recorded')}). The vote counts above are "
                  f"still the counter rows; the ratio is withheld, not zeroed.", ""]
    else:
        lines += [f"**{day} in one line:** panel votes **{sum(panel for d, panel, _ in votes if d == day)}** "
                  f"(`{PANEL_VOTE_SOURCE}`) · other votes "
                  f"**{sum(other for d, _, other in votes if d == day)}** · votes / retrievals "
                  f"**{vote_rate(sum(p + o for d, p, o in votes if d == day), retrievals.get(day, 0))}**. "
                  f"Window totals: panel {panel_total} · other {other_total}.", ""]

    lines += ["**What the ratio is, and what it is not.** Its denominator is **retrievals** — "
              f"`lesson_usage` rows with `event='{RETRIEVAL_EVENT}'` — so this is **votes over "
              "retrievals**: how often a retrieval ends with a human judgment being recorded. It "
              "is **not** a helpfulness rate. A vote says somebody judged a lesson; it does not "
              "say the lesson fixed anything, and nothing in this store can say that. A number "
              "that cannot show it helped says what it does show: this one shows judgment "
              "recording per retrieval.", ""]

    lines += ["**How to re-derive the two vote columns, and what they leave out.** Both come "
              f"from the `counters` table alone: `scope='{HELPFUL_SOURCE_SCOPE}'`, "
              "`period=<day>`, `bucket` = the vote's `source` label, `count` = votes that day. "
              f"Panel votes are the rows whose `bucket` is `{PANEL_VOTE_SOURCE}`; other votes are "
              "every other `bucket` in that scope. A day with no row is `0` — the worker writes "
              "one row per source-tagged vote — which is why a zero is printed here rather than "
              "the row being dropped. `source` is a **constant label**: the same string for every "
              "person, install and session, which is why this reading may group by it and by "
              "nothing finer. There is no per-person and no per-session dimension here, and none "
              "is being introduced. A vote that carried no `source` writes no row at all (the "
              "behaviour before 2026-10-16), so these columns count **source-tagged** votes "
              "only; that is what the Counter table holds, and it is all it holds.", ""]
    return lines


def staleness_sentence(newest: object, day: str, rows_total: int = 0) -> list[str]:
    """How old the table is, said out loud — a stale table reports a normal-looking number.

    This is the second half of #4640: the panel was reading a database copy that stopped on
    2026-10-26 and published its density as if it were current. Fixing the reader does not stop the
    next silent staleness (a write path that moves again, a day with no writes), so the reading
    carries its own age.
    """
    if not newest:
        if rows_total:
            return ["(The table's newest `created_at` could not be read; the density above still "
                    "comes from that table's rows.)", ""]
        return ["⚠️ **The table is empty** — no `created_at` to check. An empty table and a stale "
                "table are different readings, and neither is a density of zero.", ""]
    stamp = str(newest)
    try:
        age = (date.fromisoformat(day) - date.fromisoformat(stamp[:10])).days
    except ValueError:
        return [f"The table's newest row is `{stamp}` (it could not be compared with {day}).", ""]
    if age > 2:
        return [f"⚠️ **The table's newest row is `{stamp}` — {age} days before this digest.** The "
                "density above is a reading of that table, not of current traffic; a stale table "
                "reports a normal-looking number, which is why this line exists.", ""]
    return [f"The table's newest row is `{stamp}` ({age} day(s) before this digest).", ""]


def counters_staleness(freshness: dict | None, day: str) -> list[str]:
    """A banner when the `counters` table has stopped being written to, and nothing otherwise.

    The same failure as `staleness_sentence` above, one table over: panels 1-3 read `counters`, and
    a copy that stopped on 2026-10-27 answers "no traffic-class rows", "no `gap` rows" and `0` in
    every vote column — sentences that are true of the table and false of the traffic (#4696). A
    write clock more than two days behind the digest day cannot be that day's traffic, the same
    threshold `staleness_sentence` uses. The age is relative to the reported day, not to today, so
    re-rendering an old digest does not invent a stale table.
    """
    if not freshness:
        return []
    stamp = freshness.get("newest_write")
    if not stamp:
        if freshness.get("rows_total"):
            return ["(The `counters` table's newest `updated_at` could not be read; the empty or "
                    "zero sections below still come from that table's rows.)", ""]
        return []
    try:
        age = (date.fromisoformat(day) - date.fromisoformat(str(stamp)[:10])).days
    except ValueError:
        return []
    if age <= 2:
        return []
    return [f"⚠️ **`counters` was last written on `{str(stamp)[:10]}` — {age} days before this "
            f"digest.** Panels 1-3 read that table (traffic classes, self-declared client names, "
            f"`gap` rows, `{HELPFUL_SOURCE_SCOPE}` votes), so an empty panel or a `0` below is the "
            f"stopped table, not a quiet day. The worker writes `counters` to `{OPS_DB}` and this "
            f"digest reads `{OPS_DB}`; the main database's same-named copy ends on 2026-10-27, so "
            f"a table this old means the writes stopped or the read was pointed back at that "
            f"copy (#4696).", ""]


def panel_e4(e4: dict | None, day: str, errors: dict[str, str]) -> list[str]:
    """A separate reading: how many lessons actually reach the ladder's top rung.

    Deliberately **not** folded into the three panels. "Who is calling" is about this day's traffic
    and "whether it helped" is about retrievals; E4 is a cumulative property of the whole
    `search_signals` table, and mixing a stock into a day's flow is how a digest starts lying by
    adjacency.
    """
    lines = [
        "---",
        "",
        "## A separate reading · how dense the E4 rung is",
        "",
        "_Not one of the three questions above._ `E4` is the top rung of the evidence ladder: a "
        f"lesson retrieved by **{E4_MIN_DISTINCT_CLIENTS} distinct clients** "
        f"(`COUNT(DISTINCT client_hint) >= {E4_MIN_DISTINCT_CLIENTS}`, the worker's "
        "`E4_MIN_DISTINCT_CLIENTS`) — conferred by an observation, and impossible to type into a "
        "lesson. Nobody had measured it against the real table, and this digest is the one job "
        "here with the credential to do it.",
        "",
    ]
    if e4 is None:
        lines += [f"⚠️ **The E4 count could not be read for {day}** "
                  f"({errors.get('search_signals', 'no reason recorded')}). That is **not** a density "
                  f"of zero: a zero here would be a finding about the design, and a failed read is a "
                  f"failed read.", ""]
        return lines

    lines += [f"**E4 lessons: {e4['e4_lessons']} of {e4['lessons_seen']}.** `search_signals` holds "
              f"{e4['rows_total']} rows, {e4['rows_solved']} of them hits (`solved=1`).", ""]
    lines += staleness_sentence(e4.get("newest"), day, e4["rows_total"])
    if e4["e4_lessons"] == 0:
        lines += [
            "**Read the 0 as a finding, not as a fault.** No lesson has been retrieved by "
            f"{E4_MIN_DISTINCT_CLIENTS} distinct clients, so the top rung is empty — and that is "
            "evidence about the design, not a broken counter to be nursed back to health with "
            "softer wording. The rung is conferred only by "
            f"{E4_MIN_DISTINCT_CLIENTS} distinct `client_hint` values, and `client_hint` is written "
            "only for a caller that sends a `client_id`; an anonymous caller leaves none. So this "
            "number under-counts by construction, and under-counting is the direction a trust "
            "signal is allowed to be wrong in: silence can make it too small, but no lesson body "
            "and no vote button can make it too big.", "",
        ]
    else:
        lines += [f"{e4['e4_lessons']} lesson(s) have been retrieved by at least "
                  f"{E4_MIN_DISTINCT_CLIENTS} distinct clients. The same construction note applies: "
                  f"anonymous callers carry no `client_hint`, so this is a floor, never a ceiling.", ""]
    return lines


def panel_pipeline(pipeline: dict | None, error: str, day: str) -> list[str]:
    """The intake funnel: issues in, lessons out, and where the backlog is oldest.

    `pipeline` is `None` when the read failed, and the panel says so in one line — the same rule the
    other panels follow, because a failed read rendered as a zero is the defect this whole digest was
    written against.
    """
    if pipeline is None:
        return ["---", "", "## 4 · The pipeline (issues → lessons)", "",
                f"**Could not be read for this run** — {error or 'no reason recorded'}. This is a "
                "failed read, not an empty backlog.", ""]
    if pipeline_status is None:  # pragma: no cover — only when the module is missing
        return ["---", "", "## 4 · The pipeline (issues → lessons)", "",
                "**Not compiled into this checkout** — `scripts/pipeline_status.py` is missing.", ""]
    return ["---", ""] + pipeline_status.render_lines(pipeline) + [""]


#: Where the Search Console reading lives. It changes only when a human reads the console, so
#: the file's mtime is not a measurement and this reads `measured_on` instead.
SEO_BASELINE = REPO_ROOT / "data" / "seo-baseline.json"


def seo_reading_age(today: date) -> tuple[int, int, dict] | None:
    """`(age_days, interval_days, baseline)` — or None when the file cannot be read.

    None and (0, n, {}) are different answers: a missing file is "nobody can tell", which the
    panel states, and a fresh reading is "nothing to report", which the panel does not.
    """
    try:
        baseline = json.loads(SEO_BASELINE.read_text(encoding="utf-8"))
        measured = date.fromisoformat(str(baseline["measured_on"]))
        interval = int(baseline.get("check_interval_days", 7))
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return (today - measured).days, interval, baseline


def panel_seo(reading: tuple[int, int, dict] | None, day: str) -> list[str]:
    """The Search Console reading's age, in the one place someone reads every day.

    Why here and not only in `seo-watch.yml` (2026-12-05): that workflow is correct — one issue,
    opened when the reading goes stale, closed when it does not — and it had been reporting the
    same overdue reading since 2026-11-23. Both of its issues sat among **762 open issues**, where
    nothing reads them. A monitor whose only reader is the issue list is a monitor with no reader;
    the digest is the one surface a person opens on purpose.

    This is a *pointer*, not a second monitor: it states the age and the next action, and leaves
    the breakdown and the probe to `seo-watch.yml`.
    """
    if reading is None:
        return ["", "**Search Console reading**: could not be read "
                    f"(`{SEO_BASELINE.relative_to(REPO_ROOT)}` is missing or malformed). "
                    "Not a zero — nothing is known about the index today.", ""]
    age, interval, baseline = reading
    if age <= interval:
        return []
    indexed = baseline.get("indexed")
    not_indexed = baseline.get("not_indexed")
    breakdown = baseline.get("not_indexed_breakdown") or {}
    crawled = breakdown.get("crawled_not_indexed")
    return [
        "",
        f"⚠️ **Search Console reading is {age} days old** (measured {baseline['measured_on']}, "
        f"interval {interval}) — the only index figures that exist are "
        f"**{indexed} indexed / {not_indexed} not indexed**"
        + (f", of which **{crawled}** crawled-not-indexed" if crawled is not None else "")
        + ".",
        "",
        "Until it is refreshed, anything that moved after that date is invisible here — including "
        "the orphan-page fix (#5971, 2026-11-29) and the sitemap `lastmod` (#6216). "
        "**Next action:** read *Page indexing* in Search Console and run "
        "`python3 scripts/seo_baseline.py --indexed <N> --crawled-not-indexed <N>`.",
        "",
    ]


def panel_sources(counters, analytics: dict | None, funnel: dict | None, e4: dict | None,
                  retrievals: dict[str, int] | None, day: str, errors: dict[str, str],
                  counters_freshness: dict | None = None,
                  recurrence: dict | None = None) -> list[str]:
    """The footer: what was read, what each number cannot say, and the errors, if any."""
    lines = ["---", "", "## Sources, and what each number cannot say", ""]
    counters_state = ("read" if counters is not None
                      else f"**could not be read** ({errors.get('counters', 'no reason recorded')})")
    if counters is not None and counters_freshness:
        # The row stays "read" even when the table is old: the read succeeded, and the age is a
        # property of the table. The banner at the top of the digest is what makes it a warning.
        last_write = str(counters_freshness.get("newest_write") or "")[:16]
        counters_state = (f"read — {counters_freshness.get('rows_total', 0)} row(s)"
                          + (f", last written `{last_write}`" if last_write else ""))
    analytics_state = ("read" if analytics is not None
                       else f"**could not be read** ({errors.get('analytics', 'no reason recorded')})")
    funnel_state = ("read" if funnel is not None
                    else f"**could not be read** ({errors.get('funnel', 'no reason recorded')})")
    e4_state = ("read" if e4 is not None
                else f"**could not be read** ({errors.get('search_signals', 'no reason recorded')})")
    retrievals_state = (
        "read" if retrievals is not None
        else f"**could not be read** ({errors.get('retrievals', 'no reason recorded')})")
    recurrence_state = (
        "read" if recurrence is not None
        else f"**could not be read** ({errors.get('recurrence', 'no reason recorded')})")
    lines += _table(
        ["source", "state", "what it is"],
        [
            [f"`counters` (D1, `{OPS_DB}`)", counters_state,
             "the worker's own rows: traffic classes, self-declared client names, unanswered "
             f"queries, and the `{HELPFUL_SOURCE_SCOPE}` vote rows (panel vs other)"],
            ["`/api/analytics`", analytics_state,
             "rolling 7 days of `lesson_usage`; its `knowledge_gaps` and `mcpClients` are withheld "
             "there and read from D1 here instead"],
            ["`/api/funnel`", funnel_state, "the first-call funnel, from the worker's counters"],
            [f"`search_signals` (D1, `{OPS_DB}`)", e4_state,
             "the E4 reading above: rows, hits, distinct lessons, and how many lessons sit at the "
             "top rung"],
            ["the recurrence KPI (the same table)", recurrence_state,
             "the questions that came back on three or more distinct days — the KPI of line A, "
             "read by `scripts/recurrence_report.py`, which is where that number is defined"],
            [f"`lesson_usage` (D1, `{MAIN_DB}`)", retrievals_state,
             f"per-day retrievals (`event='{RETRIEVAL_EVENT}'`) — the denominator of the vote "
             f"ratio, read here because the API's `top_lessons` is capped at ten lessons and is "
             f"not a total"],
        ],
    )
    lines += [""]

    if funnel is None:
        lines += [f"The funnel could not be read for {day}"
                  f" ({errors.get('funnel', 'no reason recorded')}) — no register/search numbers "
                  f"this run.", ""]
    else:
        today = next((row for row in (funnel.get("series") or []) if row.get("date") == day), None)
        if today is None:
            lines += [f"The funnel reported no row for {day} in its window, so there is no "
                      f"register/search count for that day (absent is not zero).", ""]
        else:
            # `activate_24h` is printed because it is the number the funnel was missing, and it is
            # printed *together with the reason it reads near zero*: a reader who sees `0` without
            # the reason reads it as "nobody activated" (2026-12-05).
            activation = today.get("activate_24h")
            lines += [
                f"Funnel on {day}: register {today.get('register')} · search {today.get('search')} · "
                f"visit {today.get('visit')}"
                + (f" · activate_24h {activation}" if activation is not None
                   else " · activate_24h not reported by this payload")
                + ". Read it carefully: `visit` counts only the pageviews "
                f"*this* worker serves (`/` and `/search/` are served by `misakanet-web` and never "
                f"reach it), and `register` counts **nodes** — a client that omits `client_id` "
                f"creates a fresh one on every call — so it is neither people nor agents.", "",
            ]
            named = today.get("register_named")
            lines += [
                "`register_named` (the registrations that presented a `client_id`) was "
                + (f"{named}" if named is not None else "not reported by this payload")
                + f" on {day}. It is an **observation, not a decision anchor**: measured over the "
                "9 days 2026-11-26 → 2026-12-04 (`GET /api/funnel`) it equalled `register` on "
                "every single day, because automation supplies a random `client_id` too and a "
                "`client_id` is a self-declared string, not an identity. A counter that cannot "
                "separate a person from churn cannot decide where the next week goes. The counter "
                "is kept — deleting it would delete the evidence, not the problem — but the "
                "decision it was meant to carry has to be carried by something else.", "",
            ]
            lines += [
                "`activate_24h` (a node's first successful tool call within 24 h of its own "
                "registration) is the number the funnel was missing, and it reads near zero for a "
                "reason that is in the code, not in the users: `recordActivation` needs a token, "
                "and the read tools (`misakanet_search` / `misakanet_get_lesson`) are token-free — "
                "so a real client that reads without a `Bearer` header never counts as activation. "
                "Read it as *activation counted through a token*, never as *nobody activated*.", "",
            ]

    # `drop_off_rate` is a ratio between two different units and is deliberately unclamped, so it
    # can be negative; printed in a list of counts it would read like a rate, which it is not. The
    # live value is quoted instead of defined away, because on a register-heavy day it *is* the
    # honest reading of "the funnel is measuring unlike things".
    rate = None
    if funnel is not None:
        today = next((row for row in (funnel.get("series") or []) if row.get("date") == day), None)
        if today is not None:
            rate = today.get("drop_off_rate")
    lines += ["`drop_off_rate` is omitted on purpose: it divides `register + pair` by `visit`, two "
              "different units, and is deliberately unclamped"
              + (f" — the value for {day} was `{rate}`" if rate is not None else "")
              + ". Printed as a rate it would read like one.", ""]

    lines += ["Generated by `scripts/heartbeat_report.py`; one comment per UTC day, edited in "
              "place on re-run. It carries no maintainer token and changes no counter — it is a "
              "reading of what the worker already recorded.", ""]
    return lines


def render_digest(*, day: str, counters, analytics: dict | None, funnel: dict | None,
                  e4: dict | None = None, retrievals: dict[str, int] | None = None,
                  errors: dict[str, str] | None = None, pipeline: dict | None = None,
                  pipeline_error: str = "", counters_freshness: dict | None = None,
                  prs: list[dict] | None = None, prs_error: str = "",
                  recurrence: dict | None = None) -> str:
    """The whole comment body for one UTC day.

    `counters` / `analytics` / `funnel` / `e4` / `retrievals` / `recurrence` are plain data or
    `None` for "could not be read"; `errors` maps a source to the reason, so the digest can say
    what it could not see instead of printing a number nobody can trust. `counters_freshness` is
    the table's own age (`MAX(updated_at)`), which turns "no rows for this day" from an ambiguous
    answer into a checkable one.
    """
    errors = errors or {}
    lines = [
        day_marker(day),
        ISSUE_MARKER,
        "",
        f"# 💓 MisakaNet daily heartbeat — {day}",
        "",
        "_One comment per UTC day, covering the day that just ended: a count reported while its day "
        "is still running is a partial count, and a heartbeat that quotes partial counts needs a "
        "caveat on every number. Re-running the workflow edits **this** comment rather than "
        "posting a second one. It answers three questions — who is calling, what they asked, "
        "whether it helped (and, inside that third panel, the **recurrence rate**: the questions "
        "that came back after the corpus had already answered them) — plus a fourth panel on "
        "whether the intake pipeline moved (issues in, lessons out), and it needs nothing from "
        "anyone. The caveats at the bottom are part of the numbers, not small print._",
    ]
    lines += [""] + pulse_line(analytics, day, errors) + ["", "---", ""]
    lines += counters_staleness(counters_freshness, day)

    if counters is None and analytics is None and funnel is None:
        lines += [f"**No source could be read for {day}** — every panel below is a report of a "
                  f"failed read, not of a quiet day.", ""]

    lines += panel_who(counters, day, errors, intake_bot_counts_for(day, errors))
    lines += ["---", ""]
    lines += panel_what(counters, analytics, day, errors)
    lines += ["---", ""]
    lines += panel_helped(counters, analytics, retrievals, day, errors)
    lines += panel_recurrence(recurrence, errors.get("recurrence", ""), day)
    lines += panel_e4(e4, day, errors)
    lines += panel_pipeline(pipeline, pipeline_error, day)
    # The SEO reading's age rides here, not in a section of its own: a stale baseline is a backlog
    # item (nobody read the console), and this is the panel whose subject is backlog. See
    # `panel_seo` for why it is also not only in `seo-watch.yml`.
    try:
        seo = seo_reading_age(date.fromisoformat(day))
    except ValueError:
        seo = None
    lines += panel_seo(seo, day)
    lines += panel_contribution(prs, prs_error, day)
    lines += panel_sources(counters, analytics, funnel, e4, retrievals, day, errors,
                           counters_freshness, recurrence)
    return "\n".join(lines).rstrip() + "\n"


# ── panel 5 · Who is contributing (2026-11-23) ──────────────────────────────────────────────────
#
# The digest measures lessons daily and contributors never. Measured 2026-11-23 over the last 1200
# pull requests: 107 external, 24 merged (22%), 80 closed (75%), and **75% of those merges came from
# one author** — while 396 of 408 commits in 90 days were the maintainer's own. Without a row like
# this, "activity" means "commits", and commits mean cron.

#: The maintainer's login. Its own PRs are not the external funnel, and mixing them in hides it.
OWNER_LOGIN = "Ikalus1988"
BOT_LOGINS = {"app/dependabot", "dependabot[bot]", "github-actions[bot]", "misakanet-bot"}
CONTRIBUTION_WINDOW_DAYS = 30


def _hours_between(start: str, end: str) -> float | None:
    if not start or not end or end == "-":
        return None
    try:
        a = datetime.fromisoformat(start.replace("Z", "+00:00"))
        b = datetime.fromisoformat(end.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (b - a).total_seconds() / 3600.0


def _is_external(author: str) -> bool:
    login = str(author or "")
    return login not in BOT_LOGINS and not login.endswith("[bot]") and login != OWNER_LOGIN


def contribution_stats(prs: list[dict] | None, day: str) -> dict | None:
    """The external funnel for the `CONTRIBUTION_WINDOW_DAYS` ending `day`.

    `None` when there is no payload — the panel then says it could not read it rather than printing
    zeros, the same rule every other panel follows.
    """
    if prs is None:
        return None
    start = (date.fromisoformat(day) - timedelta(days=CONTRIBUTION_WINDOW_DAYS)).isoformat()
    window = [pr for pr in prs if str(pr.get("createdAt") or "")[:10] >= start]
    external = [pr for pr in window if _is_external((pr.get("author") or {}).get("login", ""))]

    merged = [pr for pr in external if str(pr.get("state", "")).upper() == "MERGED"]
    closed = [pr for pr in external if str(pr.get("state", "")).upper() == "CLOSED"]
    opened = [pr for pr in external if str(pr.get("state", "")).upper() == "OPEN"]

    by_author: dict[str, int] = {}
    for pr in merged:
        login = (pr.get("author") or {}).get("login", "")
        by_author[login] = by_author.get(login, 0) + 1
    top_author, top_merges = ("", 0)
    if by_author:
        top_author, top_merges = max(by_author.items(), key=lambda kv: kv[1])

    durations = [h for h in (_hours_between(str(pr.get("createdAt") or ""), str(pr.get("mergedAt") or ""))
                             for pr in merged) if h is not None]
    durations.sort()

    needs_dco = 0
    for pr in closed:
        labels = {str((label or {}).get("name", "")) for label in (pr.get("labels") or [])}
        if "needs-dco" in labels:
            needs_dco += 1

    return {
        "window_days": CONTRIBUTION_WINDOW_DAYS,
        "external": len(external),
        "merged": len(merged),
        "closed": len(closed),
        "open": len(opened),
        "authors": len({(pr.get("author") or {}).get("login", "") for pr in external}),
        "merge_share_top": (round(top_merges / len(merged) * 100) if merged else None),
        "top_author": top_author,
        "median_hours_to_merge": (round(durations[len(durations) // 2], 1) if durations else None),
        "closed_with_needs_dco": needs_dco,
    }


def panel_contribution(prs: list[dict] | None, error: str, day: str) -> list[str]:
    heading = ["---", "", "## 5 · Who is contributing", ""]
    stats = contribution_stats(prs, day)
    if stats is None:
        reason = f" ({error})" if error else ""
        return heading + [f"**Could not be read**{reason} — this is not a quiet month.", ""]
    if not stats["external"]:
        return heading + [f"No external pull requests in the last {stats['window_days']} days. "
                          "That is a reading, not a zero to celebrate.", ""]

    rows = [
        ["external PRs", f"{stats['external']} opened · {stats['merged']} merged · "
                         f"{stats['closed']} closed · {stats['open']} open"],
        ["distinct authors", str(stats["authors"])],
    ]
    if stats["merge_share_top"] is not None:
        rows.append(["largest share of merges",
                     f"{stats['top_author']} {stats['merge_share_top']}% "
                     f"({stats['merged']} merges total)"])
    if stats["median_hours_to_merge"] is not None:
        rows.append(["median time to merge", f"{stats['median_hours_to_merge']} h"])
    rows.append(["closed while carrying `needs-dco`",
                 f"{stats['closed_with_needs_dco']} of {stats['closed']}"])

    lines = heading + [f"Last {stats['window_days']} days, pull requests from anyone but the "
                       "maintainer and the bots:", ""] + _table(["", ""], rows) + [""]
    if stats["closed"] and stats["closed_with_needs_dco"] * 2 >= stats["closed"]:
        lines += ["More than half of the closed external pull requests were missing a sign-off. "
                  "`fix-dco.yml` only runs when someone comments `/fix-dco`, so a first-time "
                  "contributor's work dies on `git commit --amend -s` unless they know the word.", ""]
    return lines


def fetch_pull_requests() -> tuple[list[dict] | None, str]:
    """The last 300 pull requests, or the reason they could not be read."""
    result = subprocess.run(
        ["gh", "pr", "list", "--repo", "Ikalus1988/MisakaNet", "--state", "all", "--limit", "300",
         "--json", "number,author,state,createdAt,mergedAt,closedAt,labels"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        return None, (result.stderr or "gh pr list failed").strip().splitlines()[0][:200]
    try:
        return json.loads(result.stdout or "[]"), ""
    except ValueError as error:
        return None, f"unreadable gh output: {error}"


# ── Thin plumbing (the only part that needs a network or a credential) ───────────────────────

def wrangler_failure(stdout: str, stderr: str) -> str:
    """The one useful sentence out of a failed `wrangler d1 execute`.

    With `--json` the real message is a JSON `error.text` on stdout (the auth failure that a
    runner without the credential sees, for instance) and stderr holds colour codes, proxy
    warnings and a Node deprecation notice. Prefer the former; flatten either way.
    """
    try:
        document = json.loads(stdout)
        if isinstance(document, dict) and isinstance(document.get("error"), dict):
            text = document["error"].get("text")
            if text:
                return reason_text(text)
    except json.JSONDecodeError:
        pass
    return reason_text(stderr or stdout or "wrangler failed with no output")


def fetch_counter_rows(day: str) -> list[dict]:
    """Every `counters` row this digest reads, with the credential the counters report already uses.

    One query rather than three: `traffic` and `gap` are the scopes this digest reads for the
    reported day, and `helpful-source` for the whole vote window, so a single statement keeps the
    failure mode simple (either the rows arrive or they do not). The traffic and gap panels filter
    down to `day` themselves; the extra days in the result set are for the vote table only.

    Read from `OPS_DB`, the database the worker writes to. The main database has a same-named table
    that stopped during 2026-10-27; pointing this query at it is silent — the panels simply report
    "no rows for this day" (#4696).
    """
    days = window_days(day)
    sql = ("SELECT scope, bucket, period, count FROM counters "
           f"WHERE period >= '{days[0]}' AND period <= '{days[-1]}' "
           f"AND scope IN ('{TRAFFIC_SCOPE}', '{GAP_SCOPE}', '{HELPFUL_SOURCE_SCOPE}');")
    result = subprocess.run(
        ["wrangler", "d1", "execute", OPS_DB, "--remote", "--json", "--command", sql],
        cwd=REPO_ROOT / "workers", capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(wrangler_failure(result.stdout, result.stderr))
    return result_rows(result.stdout)


#: The counters table's own age. A separate read because the panel queries above are windowed: a
#: frozen table answers "no rows for this day", which is the same answer a quiet day gives, so the
#: table's `updated_at` is what tells the two apart (#4696).
#:
#: `MAX(updated_at)`, not `MAX(period)`: `period` mixes shapes (`YYYY-MM-DD`, `YYYY-MM-DDTHH:MM`,
#: `YYYY-MM`), and a month bucket sorts before every day inside that month, so a string MAX over
#: them is not a date.
COUNTERS_META_SQL = ("SELECT COUNT(*) AS rows_total, MAX(period) AS newest_period, "
                     "MAX(updated_at) AS newest_write FROM counters;")


def counters_freshness(row: dict | None) -> dict | None:
    """The counters table's row count and last write, or `None` when no row came back."""
    if not row:
        return None
    return {
        "rows_total": int(row.get("rows_total") or 0),
        "newest_period": row.get("newest_period"),
        "newest_write": row.get("newest_write"),
    }


def fetch_counters_freshness() -> dict | None:
    """Ask `OPS_DB` how old the counters table is; raises so `collect` can record the reason."""
    result = subprocess.run(
        ["wrangler", "d1", "execute", OPS_DB, "--remote", "--json", "--command", COUNTERS_META_SQL],
        cwd=REPO_ROOT / "workers", capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(wrangler_failure(result.stdout, result.stderr))
    rows = result_rows(result.stdout)
    return counters_freshness(rows[0] if rows else None)


def fetch_retrieval_counts(day: str) -> dict[str, int]:
    """Per-day retrievals over the vote window, the ratio's denominator.

    `lesson_usage` rather than a counter: a retrieval is one `event='get_lesson'` row, which is
    what panel 3 has always meant by "retrieved", and the API's own `top_lessons` is capped at ten
    lessons and so is not a total. Same D1 credential and same `wrangler` invocation as
    `fetch_counter_rows` — this is a read of a table the worker already writes, not a new route
    and not a write of any kind.
    """
    days = window_days(day)
    sql = (f"SELECT date(created_at) AS day, COUNT(*) AS count FROM lesson_usage "
           f"WHERE event = '{RETRIEVAL_EVENT}' "
           f"AND created_at >= '{days[0]}' AND created_at < '{(date.fromisoformat(days[-1]) + timedelta(days=1)).isoformat()}' "
           f"GROUP BY day ORDER BY day;")
    result = subprocess.run(
        ["wrangler", "d1", "execute", MAIN_DB, "--remote", "--json", "--command", sql],
        cwd=REPO_ROOT / "workers", capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(wrangler_failure(result.stdout, result.stderr))
    rows = result_rows(result.stdout)
    return retrieval_counts(rows) or {}


#: The intake bot's User-Agent prefix (`scripts/intake_bot.py`). It is the only server-side mark of a
#: marketplace-action run: GitHub Marketplace exposes no install or usage metric, so if the answer to
#: "is the action used?" exists anywhere, it is `lesson_usage.user_agent`.
INTAKE_BOT_UA_PREFIX = "misakanet-intakebot"


def intake_bot_counts(rows) -> dict[str, int] | None:
    """`{ua: runs}` for intake-bot rows over the vote window, or `None` when they could not be read.

    A run is a row, not a person: one repository can run the action on every push. The honest
    sentence is the one panel 1 already uses for client names, and it applies here too.
    """
    if rows is None:
        return None
    counts: dict[str, int] = {}
    for row in rows:
        ua = str(row.get("ua") or "").strip().lower()
        if not ua:
            continue
        counts[ua] = counts.get(ua, 0) + int(row.get("count") or 0)
    return dict(sorted(counts.items()))


def intake_bot_counts_for(day: str, errors: dict[str, str]) -> dict[str, int] | None:
    """The panel's view of the intake-bot numbers: `None` when unreadable, and the reason recorded.

    A failed read and a quiet day are different answers (rule 4), so the failure is written into
    `errors` and the panel says nothing rather than printing a zero.
    """
    try:
        counts = fetch_intake_bot_counts(day)
    except Exception as error:  # noqa: BLE001 — the digest must not die over one optional panel
        errors["intake_bot"] = str(error)[:200]
        return None
    if counts is None:
        errors["intake_bot"] = "wrangler could not read lesson_usage.user_agent"
    return counts


def fetch_intake_bot_counts(day: str) -> dict[str, int] | None:
    """Ask D1 which intake-bot User-Agents called, over the same window as the vote ratio.

    `None` on failure — including `no such table`, which a young deployment answers — because the
    digest has a sentence for "could not be read" and it is truer than a traceback.
    """
    days = window_days(day)
    sql = ("SELECT lower(user_agent) AS ua, COUNT(*) AS count FROM lesson_usage "
           f"WHERE lower(user_agent) LIKE '{INTAKE_BOT_UA_PREFIX}%' "
           f"AND created_at >= '{days[0]}' "
           f"AND created_at < '{(date.fromisoformat(days[-1]) + timedelta(days=1)).isoformat()}' "
           "GROUP BY ua ORDER BY count DESC;")
    result = subprocess.run(
        ["wrangler", "d1", "execute", MAIN_DB, "--remote", "--json", "--command", sql],
        cwd=REPO_ROOT / "workers", capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        return None
    try:
        return intake_bot_counts(result_rows(result.stdout))
    except (ValueError, TypeError):
        return None


def fetch_e4_density() -> dict | None:
    """Run `E4_SQL` against D1, through the same credential and the same `wrangler` invocation.

    `None` when the table does not exist yet (the worker creates it lazily, so a young deployment
    answers `no such table`) rather than raising: the digest already has a sentence for "could not be
    read", and it is a truer one than a traceback.
    """
    # Read the database the worker writes to. `search_signals` is written through `opsD1(env)`
    # (`MISAKANET_OPS_D1` → `misakanet-ops`), while this panel used to read the same-named table in
    # the main database — a copy frozen on 2026-10-26, so the digest published "1 of 453" while the
    # live table read "56 of 714" (#4640). `counters` is the same shape one table over and moved to
    # `OPS_DB` with it (#4696); `lesson_usage` and the intake reads really do belong to the main
    # database and must not be changed with this one.
    result = subprocess.run(
        ["wrangler", "d1", "execute", OPS_DB, "--remote", "--json", "--command", E4_SQL],
        cwd=REPO_ROOT / "workers", capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(wrangler_failure(result.stdout, result.stderr))
    rows = result_rows(result.stdout)
    return e4_density(rows[0] if rows else None)


def fetch_recurrence(day: str) -> dict:
    """The recurrence reading, from the module that defines it.

    `scripts/recurrence_report.py` owns the whole definition — the window, the threshold, the
    normalization, the shape predicate and the probe exclusion — so this function asks it for the
    reading and hands the result to the panel unchanged. The window **ends on the reported day**,
    not on the day the digest happens to be composed, which is the same rule the vote window uses.

    Raises `RuntimeError` when the read fails, so `collect` records the reason instead of the
    digest printing a zero.
    """
    if recurrence_report is None:  # pragma: no cover — only when the module is missing
        raise RuntimeError("scripts/recurrence_report.py is missing")
    return recurrence_report.collect(days=recurrence_report.WINDOW_DAYS,
                                     min_days=recurrence_report.MIN_RECURRING_DAYS,
                                     limit=RECURRING_LIST_LIMIT,
                                     end_day=day)


def fetch_json(url: str) -> dict:
    """A public GET. `urllib` rather than a client library: this repository's Python side has zero
    runtime dependencies by design, and both endpoints are plain JSON."""
    request = urllib.request.Request(url, headers={"User-Agent": "misakanet-heartbeat/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 — fixed https URLs
        return json.loads(response.read().decode("utf-8"))


def collect(day: str) -> tuple[list[dict] | None, dict | None, dict | None, dict | None,
                               dict[str, int] | None, dict | None, dict | str, dict | None,
                               dict[str, str]]:
    """Read every source, keeping each failure as a *reason* rather than as a zero."""
    errors: dict[str, str] = {}
    try:
        counters: list[dict] | None = fetch_counter_rows(day)
    except Exception as error:  # noqa: BLE001 — the digest reports the reason, it does not crash
        counters, errors["counters"] = None, reason_text(f"{type(error).__name__}: {error}")
    try:
        counters_freshness: dict | None = fetch_counters_freshness()
    except Exception as error:  # noqa: BLE001 — the rows above still stand; only their age is unknown
        counters_freshness = None
        errors["counters_freshness"] = reason_text(f"{type(error).__name__}: {error}")
    try:
        e4: dict | None = fetch_e4_density()
    except Exception as error:  # noqa: BLE001 — same reason: a failed read is reported, not fatal
        e4, errors["search_signals"] = None, reason_text(f"{type(error).__name__}: {error}")
    try:
        retrievals: dict[str, int] | None = fetch_retrieval_counts(day)
    except Exception as error:  # noqa: BLE001 — same reason: a failed read is reported, not fatal
        retrievals, errors["retrievals"] = None, reason_text(f"{type(error).__name__}: {error}")
    try:
        analytics: dict | None = fetch_json("https://misakanet.org/api/analytics")
    except (urllib.error.URLError, OSError, ValueError) as error:
        analytics, errors["analytics"] = None, reason_text(f"{type(error).__name__}: {error}")
    try:
        funnel: dict | None = fetch_json("https://misakanet.org/api/funnel?days=7")
    except (urllib.error.URLError, OSError, ValueError) as error:
        funnel, errors["funnel"] = None, reason_text(f"{type(error).__name__}: {error}")
    recurrence: dict | None = None
    try:
        recurrence = fetch_recurrence(day)
    except Exception as error:  # noqa: BLE001 — the digest reports the reason, it does not crash
        errors["recurrence"] = reason_text(f"{type(error).__name__}: {error}")
    return (counters, analytics, funnel, e4, retrievals, counters_freshness, errors, recurrence)


def collect_pipeline(day: str) -> tuple[dict | None, str]:
    """The fourth panel's source: GitHub issues + lesson provenance, or the reason it failed."""
    if pipeline_status is None:  # pragma: no cover — only when the module is missing
        return None, "scripts/pipeline_status.py is missing"
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    try:
        return pipeline_status.collect(token=token, today=date.fromisoformat(day))
    except Exception as error:  # noqa: BLE001 — a failed read is reported, never fatal
        return None, reason_text(f"{type(error).__name__}: {error}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--day", help="UTC day to report, YYYY-MM-DD (default: today UTC)")
    parser.add_argument("--counters-json", type=Path,
                       help="a saved `wrangler d1 execute --json` output, or a bare row array")
    parser.add_argument("--analytics", type=Path, help="a saved /api/analytics payload")
    parser.add_argument("--funnel", type=Path, help="a saved /api/funnel payload")
    parser.add_argument("--e4-json", type=Path,
                       help="a saved `E4_SQL` result (one row), or nothing to leave it unread")
    parser.add_argument("--retrievals-json", type=Path,
                       help="a saved per-day retrieval count ({day: count}), or nothing to leave "
                            "the denominator unread")
    parser.add_argument("--recurrence-json", type=Path,
                       help="a saved `scripts/recurrence_report.py --json` payload; without it (and "
                            "without --fetch) the recurrence reading says it could not be read")
    parser.add_argument("--issues-json", type=Path,
                       help="a saved GitHub issue list for the pipeline panel; without it (and "
                            "without --fetch) the panel reports that it could not be read")
    parser.add_argument("--prs-json", type=Path,
                       help="a saved `gh pr list --json …` payload for the contribution panel; "
                            "without it (and without --fetch) the panel says it could not be read")
    parser.add_argument("--lessons-dir", type=Path,
                       help="where to read lesson provenance from (default: the verified D1 snapshot via MISAKANET_D1_CORPUS_DIR, else live D1 lesson_source)")
    parser.add_argument("--fetch", action="store_true",
                       help="read every source live (needs the Cloudflare credential for D1 and a "
                            "GitHub token for the issues)")
    parser.add_argument("--out", type=Path, help="write the digest here instead of stdout")
    parser.add_argument("--find-comment", metavar="DAY",
                       help="print the id of the comment already carrying DAY's marker, else nothing")
    parser.add_argument("--comments-json", type=Path,
                       help="comments to search (default: stdin); JSON array or JSON Lines")
    args = parser.parse_args(argv)

    if args.find_comment:
        text = args.comments_json.read_text(encoding="utf-8") if args.comments_json else sys.stdin.read()
        found = find_comment_for_day(load_comments(text), args.find_comment)
        print("" if found is None else found)
        return 0

    day = args.day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    counters: list[dict] | None = None
    counters_freshness: dict | None = None
    analytics: dict | None = None
    funnel: dict | None = None
    e4: dict | None = None
    retrievals: dict[str, int] | None = None
    recurrence: dict | None = None
    errors: dict[str, str] = {}

    pipeline: dict | None = None
    pipeline_error = ""
    if args.fetch:
        (counters, analytics, funnel, e4, retrievals, counters_freshness, errors,
         recurrence) = collect(day)
        pipeline, pipeline_error = collect_pipeline(day)
    if args.issues_json:
        issues = json.loads(args.issues_json.read_text(encoding="utf-8"))
        pipeline = pipeline_status.summarize(issues, pipeline_status.lesson_records(args.lessons_dir),
                                             date.fromisoformat(day))
        pipeline_error = ""
    if args.counters_json:
        counters = result_rows(args.counters_json.read_text(encoding="utf-8"))
    if args.analytics:
        analytics = json.loads(args.analytics.read_text(encoding="utf-8"))
    if args.funnel:
        funnel = json.loads(args.funnel.read_text(encoding="utf-8"))
    if args.e4_json:
        rows = result_rows(args.e4_json.read_text(encoding="utf-8"))
        e4 = e4_density(rows[0] if rows else None)
    if args.retrievals_json:
        retrievals = retrieval_counts(json.loads(args.retrievals_json.read_text(encoding="utf-8")))
    if args.recurrence_json:
        recurrence = json.loads(args.recurrence_json.read_text(encoding="utf-8"))

    prs: list[dict] | None = None
    prs_error = ""
    if args.fetch:
        prs, prs_error = fetch_pull_requests()
    if args.prs_json:
        prs, prs_error = json.loads(args.prs_json.read_text(encoding="utf-8")), ""

    digest = render_digest(day=day, counters=counters, analytics=analytics, funnel=funnel, e4=e4,
                           retrievals=retrievals, errors=errors, pipeline=pipeline,
                           pipeline_error=pipeline_error,
                           counters_freshness=counters_freshness, prs=prs, prs_error=prs_error,
                           recurrence=recurrence)
    if args.out:
        args.out.write_text(digest, encoding="utf-8")
    else:
        sys.stdout.write(digest)
    for source, reason in errors.items():
        print(f"::warning::{source} could not be read: {reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
