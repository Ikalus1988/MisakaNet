#!/usr/bin/env python3
"""Failure recurrence — the KPI of line A, and the closest thing to "did it stick?" we can measure.

A retrieval is a lesson that was *fetched*; fetched is not fixed, and nothing here records whether
the caller's problem went away. What the data does show is **whether the same question came back**,
and it has to be read as two different things (#4634).

**This module is the single source of the recurrence number.** It was landed on 2026-11-11 as a
standalone reader; on 2026-12-04 the definition was settled against the three decisions the owner
took on 2026-10-28 (`docs/maintainer/heartbeat.md`) and the same reader was wired into the daily
heartbeat. Two definitions had drifted apart — the 2026-10-28 decision read `lesson_usage` from the
serving database with a 30-day window and a ≥3-day threshold, while this script read
`search_signals` from the telemetry database with a 7-day window and a ≥2-day threshold. One number
means one thing, so the definitions were merged and the older text was kept as history.

**① The authoritative series is `search_signals` in `misakanet-ops` — matched searches
(`solved = 1`).** It wins on three counts, and each of them is a measurement, not a preference:

* *It is the live table.* The main database's same-named copy stopped on 2026-10-26 (#4640/#4696);
  `misakanet-ops` is where the worker writes (`opsD1(env)`).
* *It knows which answer was served.* `search_signals.top_id` is the lesson that answered, so a
  repeat can be read as "the same question came back" **and** "with the same lesson" — the second
  reading is a subset of the first, not a rival to it. `lesson_usage` mixes `search`, `no_match`,
  `get_lesson`, `intent` and `intake_gate` rows under one text column, so it cannot say whether
  the question was answered at all without a second guess at the event type.
* *It can subtract our own probes.* `client_hint` carries the caller's client id, salted-hashed.
  `lesson_usage` has no client identity at all — its `user_agent` column is never written by the
  current worker (`workers/register-proxy-sw.js`, `trackUsage`) — so a probe's fixed query would
  sit in the recurrence list forever with no way to name it.

**② The normalization is the owner's 2026-10-28 decision, unchanged**: `LOWER(TRIM(query))`, plus a
shape predicate — **12 ≤ length ≤ 120** and no newline. A pasted prompt and a one-word literal are
not questions, and a query that is 200 characters of context is not a question either. The
predicate is applied to the stored text, which `search_signals` truncates to 80 characters
(`workers/register-proxy-sw.js`, `recordSearchSignal`), so the upper bound is unreachable there and
the floor does the work.

**③ The threshold is the owner's 2026-10-28 decision, unchanged**: the same normalized query on
**≥ 3 distinct days inside a 30-day window**. The window is long enough that the rate does not
jump around with the day, and short enough that a stale table is visible rather than averaged in.

**Our own probes are excluded on the read side.** `scripts/benchmarks/bench_ttfb.py` and
`scripts/ci/probe_mcp_body.py` each ask the same fixed question every day, so they recur by
construction and would otherwise sit at the top of the list forever. The worker hashes the client
id (`X-MisakaNet-Client`) into `search_signals.client_hint` with FNV-1a over `"{salt}:{client_id}"`,
so the reader can subtract them by name. The list of names lives here — **`PROBE_CLIENT_IDS`** —
and not in a shared place: the write side is being repaired elsewhere (2026-12-04), and the two lists
are expected to be merged there. Until they are, this one is the read side's own parameter, and the
panel prints how many rows it removed, so an exclusion that quietly stopped matching is visible
instead of silent.

**What the number is not.** It is **not** a help metric and **not** a failure rate: without an
identifier, "the same person came back because the lesson did not help" and "a different person
asked the same thing" are the same observation, so the rate is an **upper bound**. A non-repeat
does not mean the fix worked either. It exists so the digest has a *measured* recurrence number
instead of an invented one.

Read-only by construction: this script only runs `SELECT`s through `wrangler d1 execute --remote`;
it does not touch the worker, the client, or any write path.

    python3 scripts/recurrence_report.py                    # the KPI and the two readings
    python3 scripts/recurrence_report.py --json             # machine-readable
    python3 scripts/recurrence_report.py --days 7            # a shorter window
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

try:
    from console_utf8 import force_utf8_streams
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.console_utf8 import force_utf8_streams

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Both readings read the telemetry database: `search_signals` and `counters` are written by the
#: worker through `opsD1(env)`, and the main database's same-named copies are frozen (#4696).
OPS_DB = "misakanet-ops"

#: ③ The window the KPI covers: 30 days (the owner's 2026-10-28 decision).
WINDOW_DAYS = 30

#: ③ A question counts as recurring when it comes back on this many **distinct days**.
MIN_RECURRING_DAYS = 3

#: ② The shape predicate. A question is 12–120 characters long and carries no newline.
MIN_QUERY_LENGTH = 12
MAX_QUERY_LENGTH = 120

#: The salt the worker hashes client ids with when `MISAKANET_SIGNAL_SALT` is not set
#: (`workers/register-proxy-sw.js`, `dedupKey`). It is a constant in the worker, not a secret, and
#: it is what makes a client id subtractable from a read without storing the id itself.
SIGNAL_SALT = "misakanet-signal-v1"

#: **Our own probes**, by the client id they present in `X-MisakaNet-Client`. Each one asks the
#: same fixed question on every run, so each one recurs by construction: left in, they would be the
#: most recurrent questions in the corpus and they are not anybody's failure.
#:
#: This list is the **read side's own parameter** (2026-12-04). The write side is being repaired
#: elsewhere, and the two lists are meant to be merged into one shared parameter there; until then
#: they are deliberately not edited in a shared place.
PROBE_CLIENT_IDS = ("misakanet-ttfb-bench", "misakanet-body-probe")

#: How many recurring questions the JSON output carries. The list is a reading aid, not the KPI;
#: the heartbeat prints fewer (the digest is a public comment).
RECURRING_LIST_LIMIT = 25


def fnv1a_hex(text: str) -> str:
    """The worker's `hashString`, in Python: FNV-1a/32 over the code units, as 8 hex digits.

    `workers/register-proxy-sw.js` hashes a client id with `Math.imul`, so the arithmetic is
    32-bit and wraps; Python's unbounded integers have to be masked to the same 32 bits or the two
    answers diverge on the first overflow.
    """
    value = 0x811C9DC5
    for char in text:
        value ^= ord(char)
        value = (value * 0x01000193) & 0xFFFFFFFF
    return f"{value:08x}"


def client_hint(client_id: str, salt: str = SIGNAL_SALT) -> str:
    """The `search_signals.client_hint` a client id produces — the worker's `dedupKey`."""
    return fnv1a_hex(f"{salt}:{client_id}")


def probe_client_hints(client_ids: tuple[str, ...] = PROBE_CLIENT_IDS,
                       salt: str = SIGNAL_SALT) -> tuple[str, ...]:
    """The hashed client ids the probe exclusion removes, in the order the names were given."""
    return tuple(client_hint(client_id, salt) for client_id in client_ids)


def _sql_list(values) -> str:
    """A SQL literal list: `('a', 'b')`."""
    return "(" + ", ".join("'" + str(value).replace("'", "''") + "'" for value in values) + ")"


def window_bounds(days: int, end_day: str | None = None) -> tuple[str, str]:
    """The window as two ISO days, inclusive: `days` UTC days ending on `end_day`.

    `end_day` is the day the reading is *about*. The heartbeat reports the day that just ended, so
    its window has to end on that day rather than on the day the reader happens to look at it — the
    same discipline the vote window uses. `None` means "up to now", which is what the standalone
    script wants.
    """
    if end_day is None:
        end = date.today()
    else:
        end = date.fromisoformat(str(end_day)[:10])
    start = end - timedelta(days=max(int(days), 1) - 1)
    return start.isoformat(), end.isoformat()


def _created_at_bounds(days: int, end_day: str | None = None) -> str:
    """The `created_at` filter: an explicit window when the reading is about a day, "up to now"
    when it is not."""
    if end_day is None:
        return f"created_at >= datetime('now','-{int(days)} days')"
    start_day, end_day_iso = window_bounds(days, end_day)
    return (f"created_at >= '{start_day} 00:00:00' "
            f"AND created_at < datetime('{end_day_iso}', '+1 day')")


def _period_bounds(days: int, end_day: str | None = None) -> str:
    """The `period` filter for the daily counter rows — the same window, in day terms."""
    if end_day is None:
        return f"period >= date('now','-{int(days)} days')"
    start_day, end_day_iso = window_bounds(days, end_day)
    return f"period >= '{start_day}' AND period <= '{end_day_iso}'"


def _base_cte(days: int, hints: tuple[str, ...], end_day: str | None = None) -> str:
    """The one scan both readings share: matched searches in the window, with probes marked.

    `client_hint` is NULL for an anonymous caller, and `NULL IN (...)` is NULL rather than false,
    so the probe test is written as a `CASE` that folds NULL into `0`: an anonymous caller is not
    a probe and must not be dropped with the probes.
    """
    probe_test = (f"CASE WHEN client_hint IN {_sql_list(hints)} THEN 1 ELSE 0 END" if hints
                  else "0")
    bounds = _created_at_bounds(days, end_day)
    return f"""WITH base AS (
  SELECT LOWER(TRIM(query)) AS q,
         top_id,
         date(created_at) AS day,
         {probe_test} AS probe
    FROM search_signals
   WHERE solved = 1
     AND query IS NOT NULL AND TRIM(query) <> ''
     AND {bounds}
),
shape AS (
  SELECT q, top_id, day FROM base
   WHERE probe = 0
     AND LENGTH(q) BETWEEN {MIN_QUERY_LENGTH} AND {MAX_QUERY_LENGTH}
     AND INSTR(q, char(10)) = 0
)"""


def summary_sql(days: int = WINDOW_DAYS, min_days: int = MIN_RECURRING_DAYS,
                 hints: tuple[str, ...] = (), end_day: str | None = None) -> str:
    """The KPI in one row: the denominator, the numerator, and what was left out.

    Four numbers besides the rate, each of which can change it silently, so each is counted:
    `window_rows` (every matched search in the window), `unshapeable_rows` (the ones the shape
    predicate rejected — pasted prompts and one-word literals), `probe_rows_excluded` (our own
    probes) and `newest` (the table's own age).
    """
    shape_filter = (f"LENGTH(q) BETWEEN {MIN_QUERY_LENGTH} AND {MAX_QUERY_LENGTH} "
                    f"AND INSTR(q, char(10)) = 0")
    return f"""{_base_cte(days, hints, end_day)}
SELECT
  (SELECT COUNT(DISTINCT q) FROM shape) AS distinct_queries,
  (SELECT COUNT(*) FROM (
     SELECT q FROM shape GROUP BY q HAVING COUNT(DISTINCT day) >= {int(min_days)}
   )) AS recurring_queries,
  (SELECT COUNT(*) FROM (
     SELECT q, top_id FROM shape GROUP BY q, top_id HAVING COUNT(DISTINCT day) >= {int(min_days)}
   )) AS recurring_same_lesson_pairs,
  (SELECT COUNT(*) FROM base) AS window_rows,
  (SELECT COUNT(*) FROM base WHERE probe = 0 AND NOT ({shape_filter})) AS unshapeable_rows,
  (SELECT COUNT(*) FROM base WHERE probe = 1) AS probe_rows_excluded,
  (SELECT MAX(created_at) FROM search_signals) AS newest;"""


def recurring_list_sql(days: int = WINDOW_DAYS, min_days: int = MIN_RECURRING_DAYS,
                        hints: tuple[str, ...] = (), limit: int = RECURRING_LIST_LIMIT,
                        end_day: str | None = None) -> str:
    """The recurring questions themselves: the text, how many days it came back on, how many
    lessons answered it."""
    return f"""{_base_cte(days, hints, end_day)}
SELECT q AS query,
       COUNT(DISTINCT day) AS days,
       COUNT(DISTINCT top_id) AS lessons
  FROM shape
 GROUP BY q
HAVING COUNT(DISTINCT day) >= {int(min_days)}
 ORDER BY days DESC, q ASC
 LIMIT {int(limit)};"""


#: The second reading: the *unanswered* questions, from the `gap` counter in the same telemetry
#: database. Same window, same threshold, same shape predicate as the KPI — the only difference is
#: the population: a gap is a question the corpus never covered, which is a different thing from a
#: question that came back. It is reported, and it is **not** the KPI.
GAP_SQL_TEMPLATE = """WITH gap AS (
  SELECT LOWER(TRIM(bucket)) AS q, period AS day
    FROM counters
   WHERE scope = 'gap'
     AND {period_bounds}
     AND bucket IS NOT NULL AND TRIM(bucket) <> ''
),
shape AS (
  SELECT q, day FROM gap
   WHERE LENGTH(q) BETWEEN {min_len} AND {max_len} AND INSTR(q, char(10)) = 0
)
SELECT
  (SELECT COUNT(DISTINCT q) FROM shape) AS buckets_total,
  (SELECT COUNT(*) FROM (
     SELECT q FROM shape GROUP BY q HAVING COUNT(DISTINCT day) >= {min_days}
   )) AS recurring_buckets,
  (SELECT COUNT(*) FROM shape) AS bucket_days,
  (SELECT MAX(period) FROM counters WHERE scope = 'gap') AS newest;"""


def gap_sql(days: int = WINDOW_DAYS, min_days: int = MIN_RECURRING_DAYS,
            end_day: str | None = None) -> str:
    """The gap reading's SQL, with the same window and threshold as the KPI."""
    return GAP_SQL_TEMPLATE.format(period_bounds=_period_bounds(days, end_day),
                                    min_days=int(min_days),
                                    min_len=MIN_QUERY_LENGTH, max_len=MAX_QUERY_LENGTH)


def result_rows(stdout: str) -> list[dict]:
    """Rows from either `wrangler ... --json` envelope (`[{results: [...]}]` or a bare array)."""
    try:
        payload = json.loads(stdout or "")
    except json.JSONDecodeError:
        return []
    if isinstance(payload, dict):
        payload = payload.get("results") or payload.get("result") or []
    if isinstance(payload, list) and payload and isinstance(payload[0], dict) and "results" in payload[0]:
        rows: list[dict] = []
        for chunk in payload:
            rows.extend(chunk.get("results") or [])
        return rows
    return payload if isinstance(payload, list) else []


def _rate(part: int, whole: int) -> float | None:
    return (part / whole) if whole else None


def summarize(row: dict | None) -> dict:
    """The KPI row, with the rate and the denominators it is made of.

    `None` in, `None` out: a failed read is not a rate of zero, and the two have to be told apart
    downstream (the same rule the heartbeat follows for every other source).
    """
    if not row:
        return {}
    distinct = int(row.get("distinct_queries") or 0)
    recurring = int(row.get("recurring_queries") or 0)
    summary = {
        "distinct_queries": distinct,
        "recurring_queries": recurring,
        "recurring_same_lesson_pairs": int(row.get("recurring_same_lesson_pairs") or 0),
        "window_rows": int(row.get("window_rows") or 0),
        "unshapeable_rows": int(row.get("unshapeable_rows") or 0),
        "probe_rows_excluded": int(row.get("probe_rows_excluded") or 0),
        "newest": row.get("newest"),
        "rate": _rate(recurring, distinct),
    }
    return summary


def gap_summary(row: dict | None) -> dict:
    """The gap reading's row: the same shape as the KPI's, over a different population."""
    if not row:
        return {}
    total = int(row.get("buckets_total") or 0)
    recurring = int(row.get("recurring_buckets") or 0)
    return {
        "buckets_total": total,
        "recurring_buckets": recurring,
        "bucket_days": int(row.get("bucket_days") or 0),
        "newest": row.get("newest"),
        "rate": _rate(recurring, total),
    }


def _age_days(newest: object) -> int | None:
    if not newest:
        return None
    try:
        return (date.today() - date.fromisoformat(str(newest)[:10])).days
    except ValueError:
        return None


def render(result: dict, days: int = WINDOW_DAYS,
           min_days: int = MIN_RECURRING_DAYS) -> list[str]:
    """The KPI as text, with the two readings beside it and every number's caveat attached."""
    recurrence = result.get("recurrence") or {}
    gap = result.get("gap_recurrence") or {}

    def pct(rate: float | None) -> str:
        return "—" if rate is None else f"{rate * 100:.1f}%"

    lines = [
        f"# Failure recurrence — last {days} days",
        "",
        "The KPI of line A, and the closest thing to \"did it stick?\" the data can say. It is not a "
        "help metric and not a failure rate: a repeat is an upper bound (one person coming back "
        "and two people asking the same thing are the same observation), and a non-repeat does not "
        "mean the fix worked.",
        "",
        f"## The KPI · recurrence rate (`search_signals`, `misakanet-ops`, matched searches)",
        "",
        f"- a question that came back on **{min_days} or more distinct days** inside the window: "
        f"**{recurrence.get('recurring_queries', 0)}**",
        f"- distinct questions in the window: **{recurrence.get('distinct_queries', 0)}**",
        f"- `recurrence_rate = {recurrence.get('recurring_queries', 0)} / "
        f"{recurrence.get('distinct_queries', 0)} = {pct(recurrence.get('rate'))}`",
        f"- of those, the ones that came back **with the same lesson** every time: "
        f"**{recurrence.get('recurring_same_lesson_pairs', 0)}** (a subset, not a rival rate)",
        f"- matched searches in the window: **{recurrence.get('window_rows', 0)}**; rejected by the "
        f"shape predicate: **{recurrence.get('unshapeable_rows', 0)}**; our own probes excluded: "
        f"**{recurrence.get('probe_rows_excluded', 0)}**",
    ]
    age = _age_days(recurrence.get("newest"))
    if recurrence.get("newest") and age is not None and age > 2:
        lines.append(f"- ⚠️ newest row `{recurrence['newest']}` is **{age} days old** — the rate "
                     "describes that table, not today")
    elif recurrence.get("newest"):
        lines.append(f"- newest row: `{recurrence['newest']}`")

    recurring = result.get("recurring") or []
    if recurring:
        lines += ["", "**The recurring questions** (the number is the rate; this is the list):", ""]
        lines += [f"- `{row.get('query', '')}` — {row.get('days', 0)} day(s), "
                  f"{row.get('lessons', 0)} lesson(s)" for row in recurring]

    lines += [
        "",
        f"## The second reading · unanswered repeats (`counters` scope=gap, `misakanet-ops`)",
        "",
        "Same window, same threshold, same shape predicate — a different population: a question "
        "the corpus never covered. **This is not the KPI.**",
        "",
        f"- gap buckets: **{gap.get('buckets_total', 0)}** over **{gap.get('bucket_days', 0)}** "
        f"bucket-days",
        f"- seen on {min_days} or more days: **{gap.get('recurring_buckets', 0)}**",
        f"- `gap_recurrence_rate = {gap.get('recurring_buckets', 0)} / {gap.get('buckets_total', 0)} "
        f"= {pct(gap.get('rate'))}`",
    ]
    age = _age_days(gap.get("newest"))
    if gap.get("newest") and age is not None and age > 2:
        lines.append(f"- ⚠️ newest bucket day `{gap['newest']}` is **{age} days old**")
    return lines


def wrangler_json(database: str, sql: str) -> list[dict]:
    """One read, through `wrangler d1 execute --remote`.

    Raises `RuntimeError` rather than exiting: the heartbeat imports this reader, and a failed read
    there is a *reason to report*, not a reason to kill the digest.
    """
    result = subprocess.run(
        ["wrangler", "d1", "execute", database, "--remote", "--json", "--command", sql],
        cwd=REPO_ROOT / "workers", capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"wrangler failed for {database}: {(result.stderr or result.stdout)[:400]}")
    return result_rows(result.stdout)


def collect(days: int = WINDOW_DAYS, min_days: int = MIN_RECURRING_DAYS,
            hints: tuple[str, ...] | None = None, limit: int = RECURRING_LIST_LIMIT,
            database: str = OPS_DB, end_day: str | None = None) -> dict:
    """The whole reading: the KPI row, the recurring list and the gap row.

    `hints` defaults to the probe hashes; pass an empty tuple to switch the exclusion off (which
    the tests do, so that both sides of the exclusion are pinned). `end_day` is the day the reading
    is about; `None` means "up to now".
    """
    excluded = probe_client_hints() if hints is None else tuple(hints)
    summary_rows = wrangler_json(database, summary_sql(days, min_days, excluded, end_day))
    list_rows = wrangler_json(database, recurring_list_sql(days, min_days, excluded, limit, end_day))
    gap_rows = wrangler_json(database, gap_sql(days, min_days, end_day))
    recurring = [
        {"query": str(row.get("query") or ""), "days": int(row.get("days") or 0),
         "lessons": int(row.get("lessons") or 0)}
        for row in list_rows
    ]
    start_day, end_iso = window_bounds(days, end_day)
    return {
        "window_days": days,
        "window_start": start_day,
        "window_end": end_iso,
        "min_recurring_days": min_days,
        "recurrence": summarize(summary_rows[0] if summary_rows else None),
        "gap_recurrence": gap_summary(gap_rows[0] if gap_rows else None),
        "recurring": recurring,
        "probe_client_ids": list(PROBE_CLIENT_IDS),
        "probe_client_hints": list(excluded),
    }


def main(argv: list[str] | None = None) -> int:
    # A Windows console reports cp936, where the warning sign below raises UnicodeEncodeError —
    # after the read has already succeeded, so the script would die for its own decoration. The
    # guard runs inside `main()`, not at import: this module is imported by the heartbeat composer
    # and by the tests, and a module that reconfigures a caller's streams merely by being imported
    # breaks that caller's capture.
    force_utf8_streams()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=WINDOW_DAYS,
                    help=f"window for both readings (default {WINDOW_DAYS})")
    ap.add_argument("--min-days", type=int, default=MIN_RECURRING_DAYS,
                    help=f"distinct days a question must come back on (default {MIN_RECURRING_DAYS})")
    ap.add_argument("--ops-db", default=OPS_DB,
                    help=f"database that owns the live search_signals and counters (default {OPS_DB})")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        result = collect(args.days, args.min_days, database=args.ops_db)
    except RuntimeError as error:
        print(f"::warning::recurrence could not be read: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("\n".join(render(result, args.days, args.min_days)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
