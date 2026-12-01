#!/usr/bin/env python3
"""The KV panel answers two questions with two fields, and the cardinality is bounded (#2074, #2075).

Two issues, one subject: *what the KV meter is allowed to say*, and *which key families may still
grow with traffic*.

**#2074 — operations vs distinct keys.** `noteKvWriteFamily` counted `(isolate × key)` in a Set per
isolate, because isolates share nothing; the free allowance charges **distinct keys per day**. One
number was published for both, so `traffic: 1,342` sat next to 64 real keys in the namespace and the
question "do we need to pay $5?" could not be answered from the panel at all. The fix is two fields
with two names — `attempts_by_family` (per isolate, relative) and `distinct_keys_by_family` (the D1
table whose primary key *is* the definition) — and the shared name is gone on purpose.

**#2075 — the families that were still unbounded.** Each of the five is now routed through something
bounded: the rate limits through the counters path, `pair`/`feedback`/`intake_dedup` through
`storePut` (D1 first), and `intake_source_count` through a whitelist, because its key was the caller's
own string on an open endpoint. The behavioural half is pinned in
`workers/kv-write-family.test.mjs`; this file pins the shapes a runtime test cannot see.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKER = REPO / "workers" / "register-proxy-sw.js"
SCHEMA = REPO / "workers" / "d1" / "schema.sql"


def worker_source() -> str:
    return WORKER.read_text(encoding="utf-8")


def object_at(source: str, start: int) -> str:
    """The `{…}` literal starting at `start`, so a check can look at one object and not the file."""
    depth = 0
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start: index + 1]
    raise AssertionError("unbalanced braces: the object never closed")


# ── #2074: two numbers, two names ───────────────────────────────────────────────────────────────

def test_the_schema_has_a_unique_table_whose_key_is_the_definition():
    schema = SCHEMA.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS kv_write_keys" in schema, (
        "the distinct-key table is gone: without it 'distinct keys today' can only be approximated "
        "by an in-memory set, which is exactly the number that was wrong (#2074)")
    block = schema[schema.index("CREATE TABLE IF NOT EXISTS kv_write_keys"):]
    block = block[: block.index(");")]
    assert re.search(r"PRIMARY KEY \(day, key\)", block), (
        "the uniqueness constraint is the whole point: a rewrite of the same key on the same day has "
        "to be the same row, or the count drifts back toward 'operations'")
    assert "family" in block, "the table lost the bucket the panel groups by"


def test_the_health_payload_publishes_both_numbers_under_different_names():
    source = worker_source()
    start = source.index("async function readKvWriteFamilies(")
    body = source[start: source.index("\n}\n", start)]
    for field in ("attempts_by_family", "distinct_keys_by_family"):
        assert field in body, (
            f"readKvWriteFamilies no longer reports {field}: the two questions have to stay two "
            "(#2074)")
    assert "kv_write_keys" in body, (
        "the distinct-key half no longer reads the table, so it is back to counting attempts")
    # The payload object, not the first `kv_writes: {…}` in the file — the docstring above it quotes
    # one as an example, and matching that would have made this check unfailable (it did, until the
    # mutation exercise caught it).
    payload = object_at(source, source.index("kv_writes: { attempts: kvWriteStats.attempts"))
    assert "families:" not in payload, (
        "the shared `families` field is back — that is the name that let one number be read as the "
        "other (#2074)")


def test_an_absent_store_reports_nulls_not_zeros():
    """`null` means "this deployment cannot answer"; `0` would be a claim it did not verify."""
    source = worker_source()
    start = source.index("async function readKvWriteFamilies(")
    body = source[start: source.index("\n}\n", start)]
    assert "if (!d1) return out;" in body, (
        "without a D1 binding the function must still return the two field names, both null, so a "
        "reader can tell 'nobody wrote' from 'cannot tell'")


def test_the_meter_is_pruned_and_the_pruning_is_wired():
    source = worker_source()
    assert "async function pruneKvWriteKeyDays(" in source, "the meter's rows are never deleted"
    assert "pruneKvWriteKeyDays(env)" in source[source.index("async scheduled("):], (
        "the prune exists but no cron calls it — a table that only grows is the cost the issue was "
        "about, moved somewhere else")


def test_attempts_are_not_deduplicated_but_distinct_keys_are():
    """The two statements in the writer, in order: attempts always, the unique table once."""
    source = worker_source()
    start = source.index("function noteKvWriteFamily(")
    body = source[start: source.index("\n}\n", start)]
    assert "INSERT INTO counters (scope, bucket, period" in body, "the attempts counter is gone"
    assert "INSERT OR IGNORE INTO kv_write_keys" in body, (
        "the distinct-key insert is gone; `INSERT` without the IGNORE clause would also mean a "
        "second write of one key adds a row, or fails")
    assert body.index("INSERT INTO counters") < body.index("if (seen.has(statement)"), (
        "the attempts counter is now behind the per-isolate dedupe: that is the old behaviour, and "
        "it is what reported 1,342 attempts as 64 keys")


# ── #2075: the five families that were still unbounded ───────────────────────────────────────────

def test_the_per_source_ledger_key_is_a_bucket_not_the_callers_string():
    source = worker_source()
    assert "function intakeSourceBucket(" in source, (
        "the intake-source bucket is gone: its key becomes whatever an unauthenticated caller types")
    assert "intake_source_count:${intakeSourceBucket(args.source)}" in source, (
        "the ledger is keyed by the raw `source` again (#2075 item 5) — the endpoint is open, so "
        "that hands the key count to whoever calls it")


def test_the_families_that_were_unbounded_now_go_through_a_bounded_store():
    source = worker_source()
    # Multi-line calls (`storePut(env,` then the template on the next line) are the normal shape in
    # this file, so the check has to tolerate whitespace rather than match a single line.
    for key in ("pair:", "feedback:"):
        pattern = re.compile(r"storePut\(\s*env,\s*`" + re.escape(key))
        assert pattern.search(source), (
            f"`{key}` is not written through storePut any more — it was one of the families whose "
            "cardinality grew with traffic (#2075)")
    # `intake_dedup:` is composed into a variable first, then written — assert both halves exist so
    # neither the composition nor the write can quietly move back to KV.
    assert "const dedupKey = `intake_dedup:${dedupContentHash}`;" in source, (
        "the intake dedup key is no longer a `intake_dedup:<hash>` value")
    assert re.search(r"storePut\(\s*env,\s*dedupKey,", source), (
        "the intake dedup record is no longer written through storePut (#2075)")
    assert "rate_feedback" in source and "rate_intake" in source and "rate_connect" in source, (
        "a rate family lost its counters scope, which means it writes KV per address again")
