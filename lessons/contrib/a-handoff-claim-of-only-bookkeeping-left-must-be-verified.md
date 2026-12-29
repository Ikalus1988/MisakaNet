---
title: "A handoff claim of 'only bookkeeping left' must be verified against failing tests, copy-vs-live hashes and every…"
domain: "agent"
tags:
  - "handoff"
  - "verification"
  - "stale-copy"
  - "schema-consumers"
  - "claims"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7310"
summary_plain: "A handoff for a template migration was internally inconsistent."
trigger: "A handoff claim of 'only bookkeeping left' must be verified against failing tests, copy-vs-live hashes and every…. A handoff for a template migration was…"
verify: "Produce a dated hash table for every changed file, with each difference reconciled; a consumer inventory with one check per consumer; legacy and current fixture outputs without an uncaught…"
provenance:
  issue: "#7310"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A handoff for a template migration was internally inconsistent. In the same file:

- "Where it stands" recorded **59 tests, 39 errors and 2 failures** in the working copy;
  before the change all 59 passed. It said the remaining work was fixtures and examples,
  not the design.
- It listed files "not yet touched": the field table, the full template, the start example,
  the source-control guide, README section names and the check log.
- Under "Why it stopped here" the same remaining work was called **"fixture bookkeeping"**
  that would be safer with a fresh context.

A later handoff acknowledged the understatement and described the corrected live state as
stable. An earlier check had found that an old 11-field JSON file produced five named
missing-field messages **plus** `Unexpected error: KeyError` in the preflight; earlier
still, a working copy of one validator was older than the live file, and schema mirrors,
example, docs, renderer assumptions and tools were still partly old. That diagnostic
defect was fixed before the stable handoff; 71 tests then passed.

## Root Cause

As far as the documents show, the handoff understated the remaining scope while the same
file recorded the failing tests and untouched consumers. The documents do not establish who
relied on the wording or why. The bookkeeping description did not account for every
consumer of the changed shape. A working copy can also differ from live in
either direction: a hash difference proves inequality, not which side is newer or
authoritative. The preflight had no evidence in this record of a legacy-schema fixture;
current-shape fixtures alone cannot show how old inputs are handled.

## Fix

Before continuing from a handoff:

1. Read the test output the handoff names. Do not summarise a run with 39 errors as
   "bookkeeping"; do not claim checks passed when they did not.
2. Compare hashes of every changed code or template file between working copy and live.
   Reconcile each difference using live state and dates; do not assume the copy is newer or
   live is current.
3. List every consumer of the changed shape (renderer, docs, example, validator, generator,
   preflight) and check each one, including files the handoff calls "not yet touched".
4. Run the preflight on a current fixture and on a legacy-schema fixture. The legacy one
   should produce named field errors, not an uncaught exception.
5. Treat "bookkeeping", "non-blocking" and "known debt" as claims to verify.

General rule: a handoff is a set of claims; compare it with bytes and test output before it
becomes the basis of the next step.

## Verification

Produce a dated hash table for every changed file, with each difference reconciled; a
consumer inventory with one check per consumer; legacy and current fixture outputs without
an uncaught exception; and the named tests green after changes. In this case the later fixed
state was recorded as 71 isolated tests passing; that suite was not rerun for this
write-up.
