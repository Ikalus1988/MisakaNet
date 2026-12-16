#!/usr/bin/env python3
"""KV may only be the fallback, or a once-a-day budget counter (epic #2115).

The epic's premise: Cloudflare's free KV charges **distinct keys written per day**, so the worker died
every day at 23:57Z (#2111) while its reads kept working — the symptom was *stale*, not *broken*.
The migration is done (`storePut`/`storeGet` over `kv_store`, counters in the `counters` table), but
"done" is a statement about today's source, and the shape that caused the outage is one bare
`await kvPut(env, ...)` away from returning.

So this file pins **which functions may write KV at all**, by name, with the reason each one is
allowed. Anything new is red until someone adds it here with an argument — which is the moment to ask
"does this key set grow with traffic?" (the question that decides whether the free tier survives).

Two properties, both cheap:

* the set of enclosing functions of every `kvPut(env, …)` call equals the pinned set. A new primary
  write site therefore cannot arrive quietly, and a renamed function is a red test rather than a
  silently widened allowlist (a stale entry is the failure mode this repository keeps meeting).
* every function on that list, except the once-a-day budget counter, contains a D1 marker — so a
  "fallback" that stopped consulting D1 (and became the primary path) turns red too.

The behavioural half lives next door: `workers/kv-write-family.test.mjs` pins the family mapping and
the per-isolate dedupe, `workers/kv-store-lifecycle.test.mjs` pins the store itself. This is the
source-shape half — it answers "who is even allowed to write there", which no runtime test can.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKER = REPO / "workers" / "register-proxy-sw.js"

# function -> why it is allowed to own a KV write. Order is documentation, not significance.
ALLOWED = {
    "storePutDetailed": "the generic durable writer: D1 first, KV only when the statement failed "
                         "or the binding is absent; `storePut` is its thin boolean wrapper. Every "
                         "family that migrated goes through this one.",
    "bumpCounter": "counters: a row in the `counters` table first; KV is the fallback when D1 "
                   "rejects the statement, and the count of those falls is exported to /api/health.",
    "nextNodeCounter": "`node_counter` is a single fixed key, and it already has its D1 path — the "
                       "KV line is the same fallback shape as bumpCounter.",
    "logSearchGap": "gap rows go through bumpCounter (D1) first; the `gap:<query>` / `gap:index` "
                    "keys only exist for a deployment without the D1 binding, cap included.",
    "cleanupCoveredGaps": "same shape: the `gap:index` rewrite is guarded by `if (!useD1 …)`.",
    "mayCreateTelemetryKey": "the one deliberate KV counter: `telemetry:newkeys:<date>`, one key per "
                             "day, itself capped — its key set cannot grow with traffic.",
}

# The single function whose KV write is *not* a D1 fallback, and why that is still safe: one key,
# dated, per day. It is excluded from the D1-marker check below rather than hand-waved.
ONCE_A_DAY = {"mayCreateTelemetryKey"}

# What "this function consults D1" looks like in this worker: it asks for the binding, tests a
# boolean computed from it, or uses the counters' accessor. Deliberately narrow: the counters table
# name and the function's own name were both tried first, and both made the check unfailable — a
# function could stop asking D1 entirely and still match on a string it merely prints or writes.
D1_MARKERS = ("d1Binding(", "useD1", "opsD1(")

FUNC_DECL = re.compile(r"^\s{0,4}(?:async\s+)?function\s+([A-Za-z0-9_$]+)\s*\(")


def kv_put_sites() -> dict[str, list[int]]:
    """`{enclosing function: [line numbers]}` for every `kvPut(env, …)` call, definition excluded."""
    sites: dict[str, list[int]] = {}
    current = "<top-level>"
    for number, line in enumerate(WORKER.read_text(encoding="utf-8").splitlines(), start=1):
        match = FUNC_DECL.match(line)
        if match:
            current = match.group(1)
        if "kvPut(env," not in line:
            continue
        if FUNC_DECL.match(line) and "function kvPut" in line:
            continue                      # the definition itself
        if line.lstrip().startswith("//"):
            continue                      # prose about the migration is not a call site
        sites.setdefault(current, []).append(number)
    return sites


def function_body(name: str) -> str:
    """The source of one function, from its declaration to the next top-level declaration."""
    lines = WORKER.read_text(encoding="utf-8").splitlines()
    start = None
    for index, line in enumerate(lines):
        match = FUNC_DECL.match(line)
        if match and match.group(1) == name:
            start = index
            break
    assert start is not None, f"{name} is on the allowlist but no longer exists in the worker"
    for index in range(start + 1, len(lines)):
        if FUNC_DECL.match(lines[index]):
            return "\n".join(lines[start:index])
    return "\n".join(lines[start:])


def test_no_new_function_writes_kv():
    sites = kv_put_sites()
    unexpected = {name: lines for name, lines in sites.items() if name not in ALLOWED}
    assert not unexpected, (
        "these functions write KV and are not on the allowlist: " + repr(unexpected) + "\n"
        "Before adding one, answer the question that decides the free tier: does its key set grow "
        "with traffic? A per-request or per-entity key does (that is #2117/#2119's whole subject); "
        "a fixed key or a dated counter does not. If it is a fallback, route it through `storePut` "
        "or `bumpCounter` instead of adding a site.")


def test_every_allowlisted_name_is_still_a_kv_writer():
    """A stale entry is a hole: it keeps permitting a function that no longer needs permitting."""
    sites = kv_put_sites()
    stale = sorted(set(ALLOWED) - set(sites))
    assert stale == [], (
        f"{stale} no longer writes KV, so its allowlist entry now only widens the gate — delete the "
        "entry in the same change that removed the write")


def test_every_fallback_still_consults_d1():
    for name in sorted(set(ALLOWED) - ONCE_A_DAY):
        body = function_body(name)
        assert any(marker in body for marker in D1_MARKERS), (
            f"{name} writes KV but no longer mentions D1 ({', '.join(D1_MARKERS)}) — either it "
            "became the primary write path, which is how #2111 happened, or the D1 call moved out "
            "and this one is now unconditional")


def test_the_one_non_fallback_is_a_dated_counter():
    body = function_body("mayCreateTelemetryKey")
    assert "telemetry:newkeys:" in body, (
        "the once-a-day exception is keyed by something else now; the exception only holds while the "
        "key is dated, because a dated key is one distinct key per day")
    assert "dateKey" in body, "the budget counter key no longer carries the date"
    assert re.search(r"TELEMETRY_NEW_KEYS_PER_DAY\s*=\s*\d+", WORKER.read_text(encoding="utf-8")), (
        "the cap is gone: without it this counter stops bounding anything")


def test_the_health_endpoint_still_reports_kv_writes():
    """The invariant has to be observable from outside, or the next outage is found by users."""
    source = WORKER.read_text(encoding="utf-8")
    for field in ("kv_writes", "global_last_failure_at", "counters"):
        assert field in source, (
            f"/api/health no longer reports {field!r}; that field is how the epic's end condition "
            "(`kv writes failing` on an ordinary day) is checked without reading logs")
