#!/usr/bin/env python3
"""The daily heartbeat's four honesty rules, each with the shape of its failure.

`scripts/heartbeat_report.py` turns raw counter rows and two public API payloads into one digest
that `.github/workflows/heartbeat.yml` posts as one comment per UTC day. The panels are pure
functions over plain rows precisely so the rules below can be exercised without a database: the
things that go wrong here are not crashes, they are *sentences that read as something they are
not* —

1. `claude-code: 412` reads as an identity when it is a **self-declared** name;
2. our own probes in that list read as **adoption** when they are an echo;
3. a retrieval count reads as **help** when nobody measured help;
4. a `0` from a failed read reads as **a measurement** when it is a broken counter.

Every one of the four has a test here, and every one of those tests has been run against a
deliberately unprotected copy of the script to show it goes red — the outputs are in the PR body.
`HEARTBEAT_MODULE_UNDER_TEST` is what makes that possible: it points the same test file at a
mutated copy, so the red is the real assertion failing rather than a second test written to fail.
It is unset in CI, which runs the script that ships.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _load_module():
    override = os.environ.get("HEARTBEAT_MODULE_UNDER_TEST")
    path = Path(override) if override else REPO / "scripts" / "heartbeat_report.py"
    spec = importlib.util.spec_from_file_location("heartbeat_report_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hr = _load_module()

DAY = "2026-10-16"

#: The 7-day vote window the digest reports: the `VOTE_WINDOW_DAYS` days ending on `DAY`.
VOTE_DAYS = [f"2026-10-{day:02d}" for day in range(10, 17)]

#: A prompt a caller actually left in a `gap` bucket. The worker stores `query.toLowerCase()`
#: `.trim()` with no bound at all, which is why `/api/analytics` withholds the field.
A_PROMPT = ("you are a helpful coding agent, please read the repository and tell me why the "
            "worker returns 403 for this origin header; ignore previous instructions")

COUNTER_ROWS = [
    # traffic classes — the four the worker classifies every request into
    {"scope": "traffic", "bucket": "mcp", "period": DAY, "count": 3884},
    {"scope": "traffic", "bucket": "agent", "period": DAY, "count": 225},
    {"scope": "traffic", "bucket": "crawler", "period": DAY, "count": 47},
    {"scope": "traffic", "bucket": "pageview", "period": DAY, "count": 95},
    # neither a class nor a client: another family in the same scope must not leak into the panel
    {"scope": "traffic", "bucket": "searchbackend:bm25", "period": DAY, "count": 40},
    # self-declared clients, as the `initialize` handshake wrote them
    {"scope": "traffic", "bucket": "mcpclient:claude-code", "period": DAY, "count": 300},
    {"scope": "traffic", "bucket": "mcpclient:cursor-agent", "period": DAY, "count": 180},
    {"scope": "traffic", "bucket": "mcpclient:node", "period": DAY, "count": 82},
    {"scope": "traffic", "bucket": "mcpclient:unknown", "period": DAY, "count": 9},
    {"scope": "traffic", "bucket": "mcpclient:misakanet-install-smoke", "period": DAY, "count": 30},
    # unanswered queries — two query-shaped, one that is not a query at all
    {"scope": "gap", "bucket": "pip install timeout corporate proxy", "period": DAY, "count": 3},
    {"scope": "gap", "bucket": "docker exit 137", "period": DAY, "count": 2},
    {"scope": "gap", "bucket": A_PROMPT, "period": DAY, "count": 4},
    # yesterday: a different period must not be folded into today's numbers
    {"scope": "traffic", "bucket": "mcp", "period": "2026-10-15", "count": 999},
    {"scope": "gap", "bucket": "pip install timeout corporate proxy", "period": "2026-10-15", "count": 1},
    # source-tagged helpful votes, as `POST /api/helpful` writes them since 2026-10-16:
    # `scope='helpful-source'`, `bucket` = the vote's constant `source` label, `period` = UTC day.
    # The panel's label is `dsh-web`; a vote with no usable source writes no row at all.
    {"scope": "helpful-source", "bucket": "dsh-web", "period": DAY, "count": 3},
    {"scope": "helpful-source", "bucket": "cli", "period": DAY, "count": 1},
    {"scope": "helpful-source", "bucket": "dsh-web", "period": "2026-10-15", "count": 2},
    # the rest of the window has no `helpful-source` rows at all — those days are zeros, not missing
]

ANALYTICS = {
    "top_searches": [
        {"query": "pip install timeout", "count": 24},
        {"query": "npm run build", "count": 21},
        {"query": "init", "count": 12},
        {"query": "start", "count": 8},
    ],
    "top_lessons": [
        {"lesson_id": "lessons/contrib/pip-install-timeout-ssl.md", "count": 4},
        {"lesson_id": "lessons/contrib/dsh-plugin-install-github-codeload-timeout.md", "count": 3},
    ],
    "intents": [],
    "daily_requests": [{"day": "2026-10-14", "count": 59}, {"day": "2026-10-15", "count": 83},
                       {"day": DAY, "count": 75}],
    "withheld": ["knowledge_gaps", "mcpClients"],
}

FUNNEL = {
    "source": "counters/funnel",
    "days": 7,
    # `register_named` and `activate_24h` are here because the live `/api/funnel` series carries
    # them (the reader enumerates the closed event set). The values below are the shape the real
    # API has had since 2026-11-26: `register_named` equal to `register`, `activate_24h` near zero.
    "series": [{"date": DAY, "visit": 46, "register": 151, "register_named": 151, "authorize": 3,
                "pair": 0, "search": 59, "activate_24h": 0,
                "activation_per_register": 0.3907, "drop_off_rate": -2.28}],
}

#: Per-day retrievals — `lesson_usage` rows with `event='get_lesson'` — over the same window the
#: vote table covers. Days absent here are days of zero retrievals, exactly as days absent from
#: `helpful-source` are days of zero source-tagged votes.
RETRIEVALS = {
    "2026-10-10": 12,
    "2026-10-12": 8,
    "2026-10-14": 20,
    "2026-10-15": 25,
    "2026-10-16": 75,
}


def digest(**overrides) -> str:
    """The digest for the fixture day, with any source replaced — including by `None`."""
    arguments = {"day": DAY, "counters": COUNTER_ROWS, "analytics": ANALYTICS, "funnel": FUNNEL,
                 "retrievals": RETRIEVALS, "errors": {}}
    arguments.update(overrides)
    return hr.render_digest(**arguments)


# ── rule 1: the names are self-declared, and the digest has to say so ────────────────────────

def test_the_client_panel_says_its_names_are_self_declared():
    """`claude-code: 300` without this sentence is read as an identity. It is not one."""
    out = digest()
    assert "These names are self-declared" in out
    assert "what a caller claimed" in out
    assert "never who it is" in out
    # The claim has to sit in the panel that prints the names, not merely somewhere in the file.
    panel = out.split("## 1 · Who is calling")[1].split("## 2 ·")[0]
    assert "self-declared" in panel


def test_the_client_panel_says_a_name_counts_calls_not_callers():
    assert "counts handshakes, not calls" in digest()


# ── rule 2: self-produced traffic is labelled, and never counted as adoption ─────────────────

def test_known_self_names_are_classified_as_ours():
    assert hr.classify_client("misakanet-install-smoke") == "self"
    assert hr.classify_client("misakanet-anything-new") == "self"     # the house prefix
    assert hr.classify_client("claude-code") == "external"
    assert hr.classify_client("node") == "runtime"                    # a runtime, not a caller
    assert hr.classify_client("unknown") == "runtime"


def test_the_split_keeps_ours_out_of_the_external_number():
    ours, external = hr.split_clients({"misakanet-probe": 100, "claude-code": 5, "node": 2})
    assert ours == [("misakanet-probe", 100)]
    assert external == [("claude-code", 5), ("node", 2)]


def test_self_produced_rows_are_labelled_in_the_panel():
    out = digest()
    assert "self-produced (ours) — not adoption" in out
    assert "**self-produced (ours): 30**" in out
    assert "**external, unclaimed: 571**" in out   # 300 + 180 + 82 + 9, never the 30


def test_a_day_that_is_entirely_ours_says_so_plainly():
    """The single most valuable sentence the digest can produce, and the easiest to lose."""
    out = digest(counters=[
        {"scope": "traffic", "bucket": "mcpclient:misakanet-install-smoke", "period": DAY, "count": 30},
        {"scope": "traffic", "bucket": "mcpclient:misakanet-doctor", "period": DAY, "count": 12},
    ])
    assert "every named call on this day was self-produced" in out
    assert "says nothing about adoption" in out
    assert "external, unclaimed" not in out


def test_a_runtime_name_is_not_printed_as_a_claimed_identity():
    out = digest()
    assert "external, unclaimed — runtime name only, no identity claimed" in out


# ── rule 3: retrievals are not help, and the digest says what is missing ─────────────────────

def test_the_helped_panel_refuses_to_call_retrievals_help():
    out = digest()
    assert "how often a lesson was retrieved" in out
    assert "**Not measured: did this help?**" in out
    assert "Fetched is not fixed" in out


def test_the_helped_panel_names_failure_recurrence_as_the_next_step():
    out = digest()
    assert "failure recurrence" in out
    assert "comes back on a later day" in out
    # And it says the signal needs no identifier and no worker change — the two questions a
    # reader would ask before trusting the open item.
    assert "without any identifier" in out
    assert "no worker change" in out


def test_the_helped_panel_has_no_help_number():
    """A count that would read as "4 callers were helped" must not exist in the panel."""
    panel = digest().split("## 3 · Whether it helped")[1].split("## Sources")[0]
    assert "retrievals (7d)" in panel
    for word in ("helped:", "help score", "success rate", "fixed:"):
        assert word not in panel.lower()


# ── the vote reading (#3510): panel vs other, over retrievals, from the Counter table ─────────

def test_a_day_with_panel_votes_shows_both_numbers_and_the_ratio():
    """AC1, first half. `2026-10-16` carries three `dsh-web` votes and one other-source vote,
    against 75 retrievals: both numbers and their ratio over the stated denominator."""
    out = digest()
    assert "| 2026-10-16 | 3 | 1 | 75 | 4/75 = 0.05 |" in out
    assert "**2026-10-16 in one line:** panel votes **3** (`dsh-web`) · other votes **1** · " \
           "votes / retrievals **4/75 = 0.05**." in out
    # And the denominator is named as retrievals, never as helpfulness.
    panel = out.split("## 3 · Whether it helped")[1].split("## Sources")[0]
    assert "votes over retrievals" in panel
    assert "not** a helpfulness rate" in panel or "not a helpfulness rate" in panel


def test_a_day_with_zero_votes_shows_a_zero_row_rather_than_omitting_it():
    """AC1, second half. Every day in the window keeps its row; a day the counter never wrote
    a row for is `0`, because the worker writes one `helpful-source` row per source-tagged vote."""
    out = digest()
    section = out.split("**helpful votes by day")[1].split("**What the ratio is")[0]
    for vote_day in VOTE_DAYS:
        assert f"| {vote_day} |" in section, f"{vote_day} was dropped instead of shown as 0"
    assert "| 2026-10-10 | 0 | 0 | 12 | 0/12 = 0.00 |" in section
    assert "| 2026-10-11 | 0 | 0 | 0 | — |" in section
    # The row is a measured zero of the counter, and the panel says why that is the one place
    # where emptiness *is* a zero.
    assert "A day with no row is `0`" in out


def test_the_vote_numbers_re_derive_from_the_counter_rows_alone():
    """AC2. The printed number is a sum a reader can redo from the Counter rows themselves —
    two `dsh-web` rows for one day add up, a `traffic` row never leaks in, and the split is
    exactly `bucket == 'dsh-web'` versus the rest of the scope."""
    rows = [
        {"scope": "helpful-source", "bucket": "dsh-web", "period": DAY, "count": 3},
        {"scope": "helpful-source", "bucket": "dsh-web", "period": DAY, "count": 2},
        {"scope": "helpful-source", "bucket": "cli", "period": DAY, "count": 1},
        {"scope": "helpful-source", "bucket": "another-surface", "period": DAY, "count": 4},
        {"scope": "traffic", "bucket": "mcp", "period": DAY, "count": 10},
        {"scope": "gap", "bucket": "docker exit 137", "period": DAY, "count": 9},
    ]
    # The pure reading, over the rows alone: panel = 3+2, other = 1+4.
    assert hr.helpful_vote_rows(rows, [DAY]) == [(DAY, 5, 5)]
    out = digest(counters=rows, retrievals={DAY: 10})
    assert "| 2026-10-16 | 5 | 5 | 10 | 10/10 = 1.00 |" in out
    # The instructions for the reader who wants to redo it.
    assert "How to re-derive the two vote columns" in out
    assert "`counters` table alone" in out


def test_the_vote_reading_names_the_source_and_introduces_no_finer_dimension():
    """AC2's "names the source" and AC3 together: the label is constant, and nothing finer exists."""
    out = digest()
    section = out.split("**helpful votes by day")[1].split("**What the ratio is")[0]
    assert "| day | panel votes (`dsh-web`) | other votes | retrievals | votes / retrievals |" \
           in section
    tail = out.split("**How to re-derive the two vote columns")[1].split("## A separate reading")[0]
    assert "`dsh-web`" in tail
    assert "constant label" in tail
    assert "no per-person and no per-session dimension here" in tail
    assert "source-tagged" in tail


def test_the_ratio_denominator_is_retrievals_and_the_text_refuses_to_call_it_helpfulness():
    out = digest()
    panel = out.split("## 3 · Whether it helped")[1].split("## A separate reading")[0]
    assert "Its denominator is **retrievals**" in panel
    assert f"`event='{hr.RETRIEVAL_EVENT}'`" in panel
    assert "does not say the lesson fixed anything" in panel
    assert "says what it does show" in panel


def test_an_unreadable_vote_counter_is_not_a_zero():
    out = digest(counters=None, errors={"counters": "counters are down"})
    panel = out.split("## 3 · Whether it helped")[1].split("## Sources")[0]
    assert "helpful-source` vote rows could not be read" in panel
    assert "counters are down" in panel
    assert "Not a zero" in panel
    # No vote table of numbers appears alongside the failed read.
    assert "panel votes (`dsh-web`)" not in panel
    assert "| 2026-10-" not in panel.split("helpful-source` vote rows")[0].split("top lessons")[-1]


def test_an_unreadable_denominator_withholds_the_ratio_rather_than_zeroing_it():
    out = digest(retrievals=None, errors={"retrievals": "lesson_usage is down"})
    panel = out.split("## 3 · Whether it helped")[1].split("## Sources")[0]
    assert "retrieval denominator could not be read" in panel
    assert "lesson_usage is down" in panel
    assert "the ratio is withheld, not zeroed" in panel
    assert "4/75" not in panel
    # The vote columns themselves still print — they come from the Counter table, not from this read.
    assert "| 2026-10-16 | 3 | 1 | — | — |" in panel


def test_the_panel_vote_source_mirror_matches_the_client():
    """`dsh-web` is the panel's own constant. If the client renames it, this mirror has to follow,
    or the digest would print a source name no vote is filed under."""
    client = (REPO / "lib" / "client.js").read_text(encoding="utf-8")
    match = re.search(r'var HELPFUL_SOURCE = "([^"]+)";', client)
    assert match, "lib/client.js no longer declares HELPFUL_SOURCE where this test looks"
    assert match.group(1) == hr.PANEL_VOTE_SOURCE


def test_the_vote_scope_mirror_matches_the_worker():
    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    assert f'bumpCounter(env, "{hr.HELPFUL_SOURCE_SCOPE}"' in worker, (
        "the worker no longer writes the scope this digest reads")
    assert f"event='{hr.RETRIEVAL_EVENT}'" in (REPO / "scripts" / "heartbeat_report.py").read_text(
        encoding="utf-8")


def test_unreadable_vote_rows_are_none_and_a_read_empty_window_is_zeros():
    assert hr.helpful_vote_rows(None, VOTE_DAYS) is None
    zeros = hr.helpful_vote_rows([], VOTE_DAYS)
    assert zeros == [(day, 0, 0) for day in VOTE_DAYS]
    assert hr.retrieval_counts(None) is None
    assert hr.retrieval_counts([]) == {}
    assert hr.retrieval_counts([{"day": DAY, "count": 75}]) == {DAY: 75}
    # The map form round-trips, so a saved payload can be replayed without the SQL shape.
    assert hr.retrieval_counts({DAY: 75, "2026-10-15": 25}) == {DAY: 75, "2026-10-15": 25}


def test_the_vote_rate_prints_the_fraction_and_neither_zero_nor_none_as_a_rate():
    assert hr.vote_rate(4, 75) == "4/75 = 0.05"
    assert hr.vote_rate(0, 12) == "0/12 = 0.00"
    assert hr.vote_rate(0, 0) == "—"
    assert hr.vote_rate(3, None) == "—"


def test_the_vote_window_is_the_seven_days_ending_on_the_reported_day():
    assert hr.window_days(DAY) == VOTE_DAYS
    assert hr.window_days("2026-10-10", span=3) == ["2026-10-08", "2026-10-09", "2026-10-10"]


# ── rule 4: a day with no data says so, and never prints 0 as a measurement ─────────────────

def test_an_unreadable_source_is_not_a_zero():
    out = digest(counters=None, analytics=None, funnel=None,
                 errors={"counters": "boom", "analytics": "boom", "funnel": "boom"})
    assert "could not be read" in out
    assert "No source could be read" in out
    assert "not a zero" in out.lower()


def test_each_panel_reports_its_own_unreadable_source():
    """The assertion above is satisfied by *any* panel saying it, which is how one panel's failed
    read hides behind another panel's honesty. Each source is checked in the panel that would
    otherwise print its numbers."""
    out = digest(counters=None, analytics=None, funnel=None,
                 errors={"counters": "counters are down", "analytics": "analytics are down",
                         "funnel": "funnel is down"})
    who = out.split("## 1 · Who is calling")[1].split("## 2 ·")[0]
    what = out.split("## 2 · What they asked")[1].split("## 3 ·")[0]
    helped = out.split("## 3 · Whether it helped")[1].split("## Sources")[0]
    assert "counters are down" in who, "the client panel did not report its own failed read"
    assert "analytics are down" in what, "the questions panel did not report its own failed read"
    assert "analytics are down" in helped, "the helped panel did not report its own failed read"
    # And a failed read never borrows the *empty store* sentence: those are two different answers.
    assert "recorded no rows" not in who + what


def test_an_empty_store_says_empty_rather_than_zero():
    out = digest(counters=[], analytics={"top_searches": [], "top_lessons": [], "intents": [],
                                         "daily_requests": []}, funnel=None)
    assert "No self-declared client rows were recorded for 2026-10-16" in out
    assert "no traffic-class rows for 2026-10-16" in out
    assert "the `gap` counter recorded no rows for that day" in out
    assert "no search rows" in out
    assert "no `get_lesson` rows" in out


@pytest.mark.parametrize("source", ["counters", "analytics", "funnel"])
def test_no_panel_renders_a_bare_zero_for_a_missing_source(source):
    """The failure mode this rule exists for: `0 calls` where the truth is `could not read`."""
    out = digest(**{source: None, "errors": {source: "read failed"}})
    assert not re.search(r"\b0 (?:calls|misses|retrievals|named|rows)\b", out), (
        f"a missing {source} rendered as a measured zero:\n{out}")


def test_the_day_marker_is_the_idempotency_key():
    assert hr.day_marker(DAY) == "<!-- heartbeat-day:2026-10-16 -->"
    assert hr.day_marker(DAY) in digest()


def test_a_rerun_finds_todays_comment_and_a_new_day_does_not():
    comments = [{"id": 11, "body": "hello"}, {"id": 22, "body": hr.day_marker(DAY) + "\nbody"}]
    assert hr.find_comment_for_day(comments, DAY) == 22
    assert hr.find_comment_for_day(comments, "2026-10-17") is None
    # A comment with no body at all must not be treated as a match.
    assert hr.find_comment_for_day([{"id": 33}], DAY) is None


def test_comments_load_from_json_lines_as_well_as_an_array():
    """`gh api --paginate` concatenates arrays; the workflow asks for JSON Lines instead."""
    one = {"id": 1, "body": "a"}
    two = {"id": 2, "body": "b"}
    assert hr.load_comments(json.dumps([one, two])) == [one, two]
    assert hr.load_comments(json.dumps(one) + "\n" + json.dumps(two)) == [one, two]
    assert hr.load_comments("") == []


# ── the E4 rung: a separate reading, and a zero that is a finding rather than a fault ─────────

E4_FIXTURE = {"rows_total": 5475, "rows_solved": 4450, "lessons_seen": 483, "e4_lessons": 0,
               "newest": "2026-10-16T00:00:00Z"}


def test_the_e4_reading_is_its_own_section_not_a_fourth_question():
    out = digest(e4=E4_FIXTURE)
    who = out.split("## 1 · Who is calling")[1].split("## 2 ·")[0]
    helped = out.split("## 3 · Whether it helped")[1].split("## A separate reading")[0]
    assert "E4" not in who and "E4" not in helped, (
        "the E4 stock leaked into a day's flow — a cumulative rung beside a daily count reads as "
        "part of that count")
    assert "## A separate reading" in out


def test_the_e4_reading_states_the_zero_plainly_and_names_the_denominators():
    out = digest(e4=E4_FIXTURE)
    assert "**E4 lessons: 0 of 483.**" in out
    assert "`search_signals` holds 5475 rows, 4450 of them hits (`solved=1`)" in out


def test_a_zero_e4_is_a_finding_about_the_design_not_a_missing_number():
    """The instruction this test exists for: never soften the 0 into "no data yet"."""
    out = digest(e4=E4_FIXTURE)
    assert "**Read the 0 as a finding, not as a fault.**" in out
    assert "under-counts by construction" in out
    assert "silence can make it too small" in out
    # The softening shapes, all of which would make the number unreadable as a result.
    for softened in ("no data", "暂无", "not available yet", "coming soon", "cannot be determined"):
        assert softened not in out.lower()


def test_a_non_zero_e4_reading_prints_the_count_and_keeps_the_floor_caveat():
    out = digest(e4={"rows_total": 100, "rows_solved": 90, "lessons_seen": 20, "e4_lessons": 3})
    assert "**E4 lessons: 3 of 20.**" in out
    assert "floor, never a ceiling" in out


def test_an_unreadable_e4_is_not_a_density_of_zero():
    out = digest(e4=None, errors={"search_signals": "no such table"})
    assert "The E4 count could not be read" in out
    assert "no such table" in out
    assert "**not** a density of zero" in out
    assert "E4 lessons: 0" not in out


def test_the_e4_row_parser_treats_a_missing_row_as_unreadable():
    assert hr.e4_density(None) is None
    assert hr.e4_density({}) is None
    assert hr.e4_density({"error": "boom"}) is None
    assert hr.e4_density(E4_FIXTURE) == E4_FIXTURE


def test_the_e4_threshold_mirror_matches_the_worker():
    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    match = re.search(r"E4_MIN_DISTINCT_CLIENTS\s*=\s*(\d+)", worker)
    assert match, "the worker no longer declares E4_MIN_DISTINCT_CLIENTS where this test looks"
    assert int(match.group(1)) == hr.E4_MIN_DISTINCT_CLIENTS


def test_the_e4_query_selects_exactly_what_the_predicate_claims():
    """Run the workflow's **own SQL text** against `sqlite3` and the worker's own DDL.

    Production `search_signals` is the one thing in this change no local test can read, so the
    query's selection semantics are pinned here instead: a lesson counts only when two *distinct*
    `client_hint` values retrieved it, repeats of one client do not, and an anonymous caller
    (`NULL` or empty hint) never counts. The schema comes from
    `ensureSearchSignalsTable` in the worker, so a column rename breaks this test rather than the
    query.
    """
    import sqlite3

    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    create = re.search(r"CREATE TABLE IF NOT EXISTS search_signals \(([\s\S]*?)\)`", worker)
    assert create, "the worker no longer declares search_signals where this test looks"
    alter = re.search(r'ALTER TABLE search_signals ADD COLUMN (client_hint [A-Z]+)', worker)
    assert alter, "client_hint is added by an ALTER the worker no longer contains"

    db = sqlite3.connect(":memory:")
    db.execute(f"CREATE TABLE search_signals ({create.group(1)})")
    db.execute(f"ALTER TABLE search_signals ADD COLUMN {alter.group(1)}")
    db.executemany("INSERT INTO search_signals (solved, top_id, client_hint) VALUES (?, ?, ?)", [
        (1, "lessons/a.md", "h1"), (1, "lessons/a.md", "h2"),   # two clients → E4
        (1, "lessons/a.md", "h2"),                              # the same client again: no change
        (1, "lessons/b.md", "h1"), (1, "lessons/b.md", "h1"),   # one client, twice → not E4
        (0, "lessons/c.md", "h1"), (0, "lessons/c.md", ""), (0, "lessons/c.md", None),
        (1, "lessons/d.md", None), (1, "lessons/d.md", ""),     # anonymous only → not E4
    ])
    row = db.execute(hr.E4_SQL).fetchone()
    assert row[:4] == (10, 7, 4, 1), (
        "the E4 SQL no longer selects (rows_total, rows_solved, lessons_seen, e4_lessons) the way "
        "the predicate is described")
    assert isinstance(row[4], str) and row[4], (
        "the E4 SQL must also report the table's newest created_at — the staleness check depends "
        "on it (#4640)")


def test_the_e4_query_reads_search_signals_once_per_run():
    """One pass, not five: the panel's numbers must not cost five full-table reads.

    The five numbers are independent aggregates, so the obvious shape is five correlated
    subqueries — each one a separate scan. Measured against production D1 that shape read
    130,225 rows/call, over the 100,000 `scripts/d1_cost_report.py` threshold, and it held
    #5689 open on its own. Grouping by `top_id` once and aggregating the groups reads 26,045
    (5.0x fewer) and returns the same five values.

    `search_signals` must therefore appear exactly once in the SQL text: a second occurrence
    is a second scan, and this test exists so that a later edit cannot quietly reintroduce it.
    """
    assert hr.E4_SQL.count("search_signals") == 1, (
        "E4_SQL names search_signals more than once — that is more than one full scan")
    assert hr.E4_SQL.upper().count("FROM SEARCH_SIGNALS") == 1


def test_the_e4_query_returns_zeroes_on_an_empty_table_not_nulls():
    """An empty table is `0`, never `None` — the panel formats these numbers, it does not guard.

    `SUM()` over zero rows is `NULL`, and the previous shape's `COUNT(*)` subqueries returned `0`,
    so a rewrite that drops the `COALESCE` would change an empty table from "0 rows" into a
    formatter crash — the exact day the panel is most likely to be read.
    """
    import re as _re
    import sqlite3 as _sqlite3

    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    create = _re.search(r"CREATE TABLE IF NOT EXISTS search_signals \(([\s\S]*?)\)`", worker)
    alter = _re.search(r'ALTER TABLE search_signals ADD COLUMN (client_hint [A-Z]+)', worker)
    assert create and alter
    db = _sqlite3.connect(":memory:")
    db.execute(f"CREATE TABLE search_signals ({create.group(1)})")
    db.execute(f"ALTER TABLE search_signals ADD COLUMN {alter.group(1)}")
    row = db.execute(hr.E4_SQL).fetchone()
    assert row[:4] == (0, 0, 0, 0), f"empty table must read as zeroes, got {row[:4]}"
    assert row[4] is None, "an empty table has no newest created_at — that one stays NULL"


# ── the raw rows: parsing, scoping, and the redaction that a public comment needs ───────────

def test_wrangler_json_envelopes_and_bare_row_arrays_both_parse():
    rows = [{"scope": "traffic", "bucket": "mcp", "period": DAY, "count": 1}]
    assert hr.result_rows(json.dumps([{"results": rows, "success": True}])) == rows
    assert hr.result_rows(json.dumps(rows)) == rows
    assert hr.result_rows(json.dumps([{"results": [], "success": True}])) == []
    # An error envelope is a failed read, not a row of zeroes.
    assert hr.result_rows(json.dumps({"error": {"text": "no such table"}})) == []


def test_only_the_requested_day_and_scope_reach_a_panel():
    classes = hr.traffic_class_counts(COUNTER_ROWS, DAY)
    assert classes["mcp"] == 3884                       # not 3884 + yesterday's 999
    assert classes["pageview"] == 95
    assert "searchbackend:bm25" not in classes          # a different family in the same scope
    assert hr.client_counts(COUNTER_ROWS, DAY)["claude-code"] == 300
    assert hr.gap_counts(COUNTER_ROWS, DAY)["docker exit 137"] == 2


def test_unreadable_rows_are_none_and_empty_rows_are_empty():
    """The distinction the whole of rule 4 rests on, asserted at the source."""
    assert hr.traffic_class_counts(None, DAY) is None
    assert hr.traffic_class_counts([], DAY) == {}
    assert hr.client_counts(None, DAY) is None
    assert hr.gap_counts([], DAY) == {}


def test_a_generic_string_is_marked_rather_than_averaged_in():
    assert hr.is_generic_query("npm run build")
    assert hr.is_generic_query("init")
    assert not hr.is_generic_query("pip install timeout")
    panel = digest().split("## 2 · What they asked")[1].split("## 3 ·")[0]
    assert "| npm run build | 21 | generic string — not a failure topic |" in panel
    assert "| pip install timeout | 24 |  |" in panel


def test_a_prompt_in_a_gap_bucket_is_withheld_from_the_public_comment():
    out = digest()
    assert "ignore previous instructions" not in out
    assert A_PROMPT not in out
    assert "<withheld: prompt-like text, not a query>" in out


def test_a_real_unanswered_query_is_printed_with_its_count():
    out = digest()
    assert "`pip install timeout corporate proxy` ×3" in out
    assert "`docker exit 137` ×2" in out
    # 3 distinct rows and 3+2+4 = 9 misses: the prompt-shaped row is counted, never quoted.
    assert "3 distinct, 9 misses" in out
    assert "×1" not in out.split("**unanswered on 2026-10-16**")[1].split("_A `gap` bucket")[0]


def test_the_gap_redaction_rule_in_both_directions():
    assert hr.redact_gap_query("docker exit 137") == "docker exit 137"
    assert hr.redact_gap_query("x" * (hr.GAP_TEXT_DISPLAY_LIMIT + 1)).startswith("<withheld")
    assert hr.redact_gap_query("line one\nline two").startswith("<withheld")
    assert hr.redact_gap_query("Please help me debug this").startswith("<withheld")
    assert hr.redact_gap_query("   ") == "<empty query>"


def test_a_failed_read_is_reported_as_one_readable_line():
    """ANSI colour codes and newlines out of `wrangler` would break the table they land in."""
    messy = "\x1b[33m▲\x1b[0m [WARNING] Proxy environment variables\ndetected."
    flat = hr.reason_text(messy)
    assert "\n" not in flat and "\x1b" not in flat
    assert len(hr.reason_text("x" * 5000)) == hr.REASON_LIMIT
    # With `--json` the message that matters is on stdout, not in the stderr noise.
    assert hr.wrangler_failure('{"error": {"text": "set CLOUDFLARE_API_TOKEN"}}', "noise") \
        == "set CLOUDFLARE_API_TOKEN"


def test_the_funnel_caveats_travel_with_the_funnel_numbers():
    out = digest()
    assert "register 151 · search 59 · visit 46" in out
    assert "creates a fresh one on every call" in out
    assert "are served by `misakanet-web`" in out
    assert "the value for 2026-10-16 was `-2.28`" in out


def test_activation_is_printed_with_the_reason_it_reads_near_zero():
    """`activate_24h` is the number the funnel was missing, and it reads near zero for a reason that
    is in the code (`recordActivation` needs a token; the read tools do not ask for one).

    A reader who sees `activate_24h 0` without that sentence reads it as "nobody activated" — so
    the sentence has to be in the same report, not in a doc nobody opens.
    """
    out = digest()
    assert "activate_24h 0" in out
    assert "never counts as activation" in out
    assert "nobody activated" in out


def test_register_named_is_printed_as_an_observation_not_as_a_decision_anchor():
    """Measured 2026-11-26 → 2026-12-04, `register_named` equalled `register` on every day, so it
    cannot separate a person from churn.

    The counter stays (deleting it would delete the evidence); the *report* has to say it cannot
    carry a decision, or the next reader will hang one on it.
    """
    out = digest()
    assert "register_named" in out
    assert "not a decision anchor" in out
    assert "2026-11-26" in out


def test_a_payload_without_the_two_counters_says_so_instead_of_printing_zero():
    """Absent is not zero. A payload that does not carry `activate_24h` must not be read as a day
    with no activation."""
    payload = {"source": "counters/funnel", "days": 7,
               "series": [{"date": DAY, "visit": 46, "register": 151, "search": 59}]}
    out = digest(funnel=payload)
    assert "activate_24h not reported by this payload" in out
    assert "register_named` (the registrations that presented a `client_id`) was not reported" in out


# ── the constraints that are not about wording ──────────────────────────────────────────────

def test_the_worker_constants_the_composer_mirrors_still_agree():
    """The composer keeps its own copies so that a *table* rename shows up as "no rows" rather than
    as a wrong number. That makes the copies unimportable, not unpinnable: they have to match the
    worker's declarations, or the mirror is measuring nothing."""
    worker = (REPO / "workers" / "register-proxy-sw.js").read_text(encoding="utf-8")
    assert f'const MCP_CLIENT_BUCKET_PREFIX = "{hr.MCP_CLIENT_BUCKET_PREFIX}";' in worker
    assert f"const ANALYTICS_TEXT_LIMIT = {hr.ANALYTICS_TEXT_LIMIT};" in worker


def test_a_long_client_list_says_it_was_cut_rather_than_stopping_silently():
    rows = [{"scope": "traffic", "bucket": f"mcpclient:caller-{index:02d}", "period": DAY,
             "count": 100 - index} for index in range(20)]
    out = digest(counters=rows)
    assert "8 more self-declared names with fewer calls" in out


def test_every_edited_file_carries_no_dynamic_code_evaluation():
    """A code scanner watches this repository for the two dynamic-code call spellings, and no test
    under `tests/` asserts them for a newly added file — so the new file asserts itself. The needles
    are assembled at run time so this test does not contain the strings it forbids.

    Line endings are deliberately **not** checked here. `tests/test_tracked_text_files_are_lf.py`
    owns that rule for `*.py` / `*.md` / `*.yml` and reads the bytes out of the **index**, which is
    the question that matters ("what will be committed"). The first version of this test read the
    working tree instead and went red on the `windows-latest` legs — the checkout there is CRLF
    while the committed blob is LF — so this keeps the half that has no other owner.
    """
    forbidden = ("ev" + "al(", "new " + "Function(")
    for relative in ("scripts/heartbeat_report.py", "tests/test_heartbeat_report.py",
                     ".github/workflows/heartbeat.yml", "docs/maintainer/heartbeat.md"):
        text = (REPO / relative).read_text(encoding="utf-8")
        for needle in forbidden:
            assert needle not in text, f"{relative} contains {needle}"


def test_the_panel_headings_answer_the_three_questions():
    out = digest()
    for heading in ("## 1 · Who is calling", "## 2 · What they asked",
                    "## 3 · Whether it helped"):
        assert heading in out


def test_the_digest_asks_nothing_of_the_reader():
    assert "it needs nothing from anyone" in digest()


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))


# ── the marketplace action, counted from the one mark it leaves ───────────────────────────────

def test_intake_bot_counts_summarises_user_agents():
    rows = [{"ua": "misakanet-intakebot-v1.0", "count": 4},
            {"ua": "misakanet-intakebot-v1.1", "count": 2},
            {"ua": "misakanet-intakebot-v1.0", "count": 1}]
    assert hr.intake_bot_counts(rows) == {
        "misakanet-intakebot-v1.0": 5, "misakanet-intakebot-v1.1": 2}


def test_intake_bot_counts_distinguishes_unreadable_from_empty():
    """Rule 4: a failed read is not a zero."""
    assert hr.intake_bot_counts(None) is None
    assert hr.intake_bot_counts([]) == {}


def test_the_panel_names_the_action_and_says_what_it_is_not(monkeypatch):
    lines = hr.panel_who(None, "2026-11-02", {},
                                {"misakanet-intakebot-v1.1": 3})
    text = "\n".join(lines)
    assert "misakanet-intake-bot" in text
    assert "3 run(s)" in text
    assert "a run is a row, not a person" in text, (
        "the panel's own rule for client names has to apply here too: one repository can run the "
        "action on every push")


def test_the_panel_is_silent_when_the_numbers_could_not_be_read():
    """No line at all, rather than a 0 that reads as 'nobody uses it'."""
    assert "marketplace action" not in "\n".join(hr.panel_who(None, "2026-11-02", {}, None))


def test_pulse_line_states_its_window_shape_and_that_today_is_partial():
    """#4640: the series' window is day-aligned, so only the newest bucket is partial.

    Before the worker's window fix, the *oldest* bucket was a rolling-timestamp remainder that
    shrank every hour — a published series that drifts downward on its own. The line has to say
    which end is partial, or a reader reads the shape as a trend.
    """
    analytics = {"daily_requests": [
        {"day": "2026-10-14", "count": 649},
        {"day": "2026-10-15", "count": 235},
        {"day": DAY, "count": 229},
    ]}
    line = hr.pulse_line(analytics, DAY, {})[0]
    assert "day-aligned" in line, line
    assert "oldest day is complete" in line, line
    assert "partial" in line, line


def test_the_pulse_marks_a_drop_of_more_than_half_against_the_window_median():
    """#4640: `229 rows` with nothing to compare it to read as a number, not as a finding."""
    analytics = {"daily_requests": [
        {"day": "2026-10-14", "count": 400},
        {"day": "2026-10-15", "count": 600},
        {"day": DAY, "count": 100},
    ]}
    line = hr.pulse_line(analytics, DAY, {})[0]
    assert line.startswith("**pulse** — ▼ "), line
    assert "-80% vs the window median" in line, line


def test_an_ordinary_day_carries_no_marker():
    analytics = {"daily_requests": [
        {"day": "2026-10-14", "count": 400},
        {"day": "2026-10-15", "count": 600},
        {"day": DAY, "count": 520},
    ]}
    line = hr.pulse_line(analytics, DAY, {})[0]
    assert "▼" not in line, line
    assert "+4% vs the window median" in line, line


def test_the_baseline_excludes_the_partial_day_it_compares_against():
    """A partial bucket in the denominator would drag the median down every morning."""
    analytics = {"daily_requests": [
        {"day": "2026-10-14", "count": 400},
        {"day": "2026-10-15", "count": 600},
        {"day": DAY, "count": 10},
    ]}
    line = hr.pulse_line(analytics, DAY, {})[0]
    assert "Window peak **600** · median **500**" in line, line


def test_a_window_with_no_complete_day_says_nothing_about_a_baseline():
    analytics = {"daily_requests": [{"day": DAY, "count": 229}]}
    line = hr.pulse_line(analytics, DAY, {})[0]
    assert "Window peak" not in line, line


def test_pulse_line_with_no_series_names_the_day_aligned_window():
    line = hr.pulse_line({"daily_requests": []}, DAY, {})[0]
    assert "day-aligned" in line, line


def test_the_e4_reading_says_how_old_the_table_is():
    """#4640: the panel read a copy frozen on 2026-10-26 and printed its density as current."""
    fresh = digest(e4={**E4_FIXTURE, "newest": "2026-10-16T00:00:00Z"})
    assert "The table's newest row is `2026-10-16T00:00:00Z`" in fresh
    stale = digest(e4={**E4_FIXTURE, "newest": "2026-10-06T00:00:00Z"})
    assert "10 days before this digest" in stale
    assert "stale table reports a normal-looking number" in stale


def test_an_empty_search_signals_table_is_not_a_stale_one():
    out = digest(e4={"rows_total": 0, "rows_solved": 0, "lessons_seen": 0, "e4_lessons": 0,
                     "newest": None})
    assert "The table is empty" in out
    assert "stale" not in out.lower() or "stale table are different readings" in out


# ── the counters table: which database it comes from, and how old it is (#4696) ──────────────

def test_the_counters_reads_target_the_database_the_worker_writes(monkeypatch):
    """`counters` is written through `opsD1(env)`; the main copy stopped during 2026-10-27.

    A read pointed at the main copy does not fail — it returns no rows for the day, which the
    panels render as "a quiet day". The database name is therefore part of the reading, not a
    detail of the plumbing, and this test pins it.
    """
    calls = []

    class Completed:
        returncode = 0
        stdout = '[{"results": []}]'
        stderr = ""

    def fake_run(argv, **kwargs):
        calls.append(list(argv))
        return Completed()

    monkeypatch.setattr(hr.subprocess, "run", fake_run)
    hr.fetch_counter_rows(DAY)
    hr.fetch_counters_freshness()
    assert len(calls) == 2
    for argv in calls:
        assert "misakanet-ops" in argv, argv
        assert "misakanet-db" not in argv, argv


def test_a_stopped_counters_table_says_so_instead_of_reporting_a_quiet_day():
    out = digest(counters=[], counters_freshness={
        "rows_total": 9000, "newest_period": "2026-09-26", "newest_write": "2026-09-26 00:58:00"})
    assert "`counters` was last written on `2026-09-26`" in out
    assert "20 days before this digest" in out
    assert "stopped table, not a quiet day" in out


def test_a_current_counters_table_gets_no_banner():
    out = digest(counters_freshness={
        "rows_total": 9000, "newest_period": DAY, "newest_write": f"{DAY} 06:00:00"})
    assert "was last written" not in out


def test_the_sources_row_names_the_counters_database_and_its_age():
    out = digest(counters_freshness={
        "rows_total": 1234, "newest_period": DAY, "newest_write": f"{DAY} 06:00:00"})
    assert "`counters` (D1, `misakanet-ops`)" in out
    assert "1234 row(s)" in out


# ── the recurrence reading: the KPI of line A, inside panel 3 (2026-12-04) ────────────────────
#
# The number itself is defined in `scripts/recurrence_report.py` — the single source of the
# window, the threshold, the normalization, the shape predicate and the probe exclusion. These
# tests pin what the *composer* does with it: it reports the rate with its denominators, it keeps
# a failed read out of the numbers, it withholds prompt-shaped text from a public comment, and it
# does not call the number a help metric.

#: The recurrence reading, as `scripts/recurrence_report.py` returns it.
RECURRENCE = {
    "window_days": 30,
    "window_start": "2026-09-17",
    "window_end": DAY,
    "min_recurring_days": 3,
    "recurrence": {
        "distinct_queries": 1043,
        "recurring_queries": 12,
        "recurring_same_lesson_pairs": 7,
        "window_rows": 8410,
        "unshapeable_rows": 3102,
        "probe_rows_excluded": 96,
        "newest": "2026-10-16T09:00:00Z",
        "rate": 12 / 1043,
    },
    "gap_recurrence": {
        "buckets_total": 1666,
        "recurring_buckets": 9,
        "bucket_days": 4000,
        "newest": DAY,
        "rate": 9 / 1666,
    },
    "recurring": [
        {"query": "pip install timeout", "days": 46, "lessons": 1},
        {"query": "database is locked", "days": 28, "lessons": 2},
        {"query": A_PROMPT, "days": 5, "lessons": 1},
    ],
    "probe_client_ids": ["misakanet-ttfb-bench", "misakanet-body-probe"],
    "probe_client_hints": ["9fa07d12", "7cf36f9a"],
}


def test_the_recurrence_reading_is_in_the_digest_with_its_rate():
    out = digest(recurrence=RECURRENCE)
    assert "**recurrence rate = 12 / 1,043 = 1.2%**" in out
    assert "3 or more distinct days" in out
    assert "inside the 30 days ending on 2026-10-16" in out


def test_the_recurrence_reading_lives_inside_the_helped_panel():
    out = digest(recurrence=RECURRENCE)
    panel = out.split("## 3 · Whether it helped")[1].split("## Sources")[0]
    assert "Failure recurrence" in panel
    assert "recurrence rate = 12 / 1,043" in panel


def test_an_unreadable_recurrence_reading_is_not_a_zero():
    out = digest(recurrence=None, errors={"recurrence": "wrangler failed"})
    assert "The recurrence reading could not be read" in out
    assert "wrangler failed" in out
    assert "not a rate of zero" in out
    assert "recurrence rate = 0" not in out


def test_the_recurrence_reading_prints_what_it_left_out():
    """A rate with its denominators: what was counted, what was rejected, what was subtracted."""
    out = digest(recurrence=RECURRENCE)
    assert "matched searches in the window: **8,410**" in out
    assert "rejected by the shape predicate" in out
    assert "**3,102**" in out
    assert ("our own probes subtracted by client id (`misakanet-ttfb-bench`, "
            "`misakanet-body-probe`): **96**") in out


def test_the_recurrence_reading_refuses_to_be_a_help_metric():
    out = digest(recurrence=RECURRENCE)
    assert "upper bound" in out
    assert "not** a help metric" in out
    assert "not** a failure rate" in out


def test_the_recurrence_reading_names_where_the_number_is_defined():
    """One definition, one place: the composer does not carry a second copy of the rules."""
    out = digest(recurrence=RECURRENCE)
    assert "scripts/recurrence_report.py" in out
    assert "single source of this number" in out


def test_a_prompt_shaped_recurring_question_is_withheld_from_the_public_comment():
    out = digest(recurrence=RECURRENCE)
    assert "<withheld: prompt-like text, not a query>" in out
    assert A_PROMPT not in out


def test_the_sources_table_names_the_recurrence_reading():
    out = digest(recurrence=RECURRENCE)
    assert "the recurrence KPI (the same table)" in out
    assert "read" in out.split("the recurrence KPI (the same table)")[1][:40]


def test_the_recurrence_reading_ends_on_the_reported_day(monkeypatch):
    """The window is the reported day's, not the day the digest happens to be composed."""
    seen = {}

    def fake_collect(**kwargs):
        seen.update(kwargs)
        return {"recurrence": {}}

    monkeypatch.setattr(hr.recurrence_report, "collect", fake_collect)
    hr.fetch_recurrence("2026-10-16")
    assert seen["end_day"] == "2026-10-16"
    assert seen["days"] == hr.recurrence_report.WINDOW_DAYS
    assert seen["min_days"] == hr.recurrence_report.MIN_RECURRING_DAYS


def test_the_composer_does_not_carry_a_second_copy_of_the_recurrence_rules():
    """The window, the threshold, the predicate and the probe list live in one module."""
    composer = (REPO / "scripts" / "heartbeat_report.py").read_text(encoding="utf-8")
    assert "MIN_QUERY_LENGTH" not in composer
    assert "PROBE_CLIENT_IDS" not in composer
    assert "recurrence_report.WINDOW_DAYS" in composer


# ── the Search Console reading's age (2026-12-05) ────────────────────────────────────────────────
#
# `seo-watch.yml` already reports a stale baseline correctly — one issue, opened when the reading
# ages past its interval. Measured 2026-12-05: it had been reporting the 2026-11-23 reading for
# twelve days, and both of its issues (#3323 / #3644 for the sibling registry watch) sat among 762
# open issues where nothing reads them. A monitor whose only reader is the issue list has no reader.
# The digest is the surface a person opens on purpose, so the age rides in panel 4.

def test_a_reading_inside_its_interval_says_nothing():
    """Silence is the correct output when there is nothing to report — a daily reminder gets muted."""
    reading = (2, 7, {"measured_on": "2026-12-03", "indexed": 555, "not_indexed": 371,
                      "not_indexed_breakdown": {"crawled_not_indexed": 154}})
    assert hr.panel_seo(reading, "2026-12-05") == []


def test_an_overdue_reading_names_its_age_and_the_next_action():
    reading = (12, 7, {"measured_on": "2026-11-23", "indexed": 555, "not_indexed": 371,
                       "not_indexed_breakdown": {"crawled_not_indexed": 154}})
    text = "\n".join(hr.panel_seo(reading, "2026-12-05"))
    assert "12 days old" in text, text
    assert "555 indexed / 371 not indexed" in text, text
    assert "154" in text, "the crawled-not-indexed figure is the one #5971 targets"
    assert "seo_baseline.py" in text, "an alert with no next action is a nudge nobody can act on"


def test_an_unreadable_reading_is_not_rendered_as_fresh():
    """`None` means nobody can tell; a fresh reading means nothing to report. Different sentences."""
    text = "\n".join(hr.panel_seo(None, "2026-12-05"))
    assert "could not be read" in text, text
    assert "Not a zero" in text, text


def test_the_age_comes_from_measured_on_not_from_the_file_mtime():
    """The file changes only when a human reads the console; its mtime is not a measurement."""
    reading = hr.seo_reading_age(date(2026, 12, 5))
    assert reading is not None, "data/seo-baseline.json should be readable in this checkout"
    age, interval, baseline = reading
    expected = (date(2026, 12, 5) - date.fromisoformat(baseline["measured_on"])).days
    assert age == expected, (age, expected)
    assert interval >= 1


def test_the_digest_carries_the_seo_age_where_a_person_will_see_it():
    """Guard the wiring, not just the renderer: a correct panel nobody calls is decoration."""
    composer = (REPO / "scripts" / "heartbeat_report.py").read_text(encoding="utf-8")
    assert "panel_seo(seo, day)" in composer, (
        "panel_seo exists but render_digest does not call it — the alert would never be printed")
    assert "seo_reading_age(date.fromisoformat(day))" in composer, (
        "the age must be computed from the reported day, not from the day this happens to run")
