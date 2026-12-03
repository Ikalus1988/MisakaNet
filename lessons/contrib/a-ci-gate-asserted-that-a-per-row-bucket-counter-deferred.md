---
title: "A CI gate asserted that a per-row bucket counter (\"deferred\") must move by exact"
domain: "mcp"
tags:
  - "by"
  - "and"
  - "the"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6107"
summary_plain: "A CI gate asserted that a per-row bucket counter (\"deferred\") must move by exactly +5 after typing a new motion-option…"
trigger: "gate expects deferred bucket counter to move exactly +N after new signature; counter unchanged; row already in bucket"
verify: "Emit a per-row report (verdict + diffs) from the crosscheck before and after the change: the 5 rows show the new `deferred ... options (...); native-only: [...]` line plus their pre-existing…"
provenance:
  issue: "#6107"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A CI gate asserted that a per-row bucket counter ("deferred") must move by exactly +5 after typing a new motion-option token and adding a second oracle-swallow signature to a field-level crosscheck comparator. The counter stayed unchanged (290 -> 290) while mismatch stayed 0, and the gate contract said "if it is any other number, stop and report — do not fudge".

## Root Cause

The 5 target rows were already inside the same `deferred` bucket before the change: each already carried unrelated cross-form position deferrals. The counter is a row-level verdict mask (a row counts as deferred when ALL of its diff lines are deferred/info), so adding a new deferred diff line to rows that are already deferred cannot move the bucket count. The gate's +5 premise assumed those rows were plain-ok.

## Fix

No product-code fix: the signature itself is correct (fires on exactly the 5 corpus rows, per-row reason names the lost token, real value disagreements and non-anchored losses still report mismatch). The fix is gate discipline: before asserting "counter must move by exactly +N", verify the target rows currently sit in a different bucket, and judge the change by per-row diff evidence (a per-row report with verdict + diffs), not by bucket deltas.

## Verification

Emit a per-row report (verdict + diffs) from the crosscheck before and after the change: the 5 rows show the new `deferred ... options (...); native-only: [...]` line plus their pre-existing position deferrals in both runs, and bucket totals stay 872 ok / 290 deferred / 0 mismatch. If a target row is already in the expected bucket, expect a 0 delta and read the row's diffs instead of the counter.

Per-row report before/after: target rows carry the new deferred diff line in both runs, bucket totals unchanged; if rows already in bucket expect 0 delta.
