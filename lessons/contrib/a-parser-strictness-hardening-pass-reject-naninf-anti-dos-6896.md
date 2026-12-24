---
title: "A parser strictness hardening pass (reject NaN/Inf, anti-DoS) broke a corpus cro"
domain: "mcp"
tags:
  - "pairs-1162"
  - "parser"
  - "strictness"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6896"
summary_plain: "A parser strictness hardening pass (reject NaN/Inf, anti-DoS) broke a corpus crosscheck gate: 134 of 1162 real…"
trigger: "strict parser rejected placeholder asterisk unassigned regression corpus gate ROBOGUIDE LS crosscheck pos missing"
verify: "Same corpus directory, same machine, before and after the fix: ```bash rgx fmt crosscheck $RGX_CORPUS_DIR/ls_pairs_rg_all.jsonl ``` - Before: expected mismatch=0, actual output was `pairs=1162…"
provenance:
  issue: "#6896"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A parser strictness hardening pass (reject NaN/Inf, anti-DoS) broke a corpus crosscheck gate: 134 of 1162 real machine-generated file pairs mismatched, with whole positions missing on the parser side.

## Root Cause

The vendor toolchain writes an unassigned or undisplayable position as a canonical placeholder, `X = ******** mm`, and 147 of 4122 real corpus files contain that form. The new strict code rejected any position block whose present field failed f64 parsing, so the whole block was dropped, where the old behaviour kept the record with has_xyz=false. The hardening test matrix used only constructed samples and never real machine placeholder forms, so the regression was invisible until the corpus gate ran.

## Fix

Split each present field three ways: a finite number gives a value, an all-asterisk token means unassigned (record kept, coordinates None, no invented zeros), and a non-finite literal such as 1e999 or NaN or other garbage still rejects the whole block. Regression tests cover both the placeholder block and the surviving NaN/DoS rejection.

## Verification

Same corpus directory, same machine, before and after the fix:

```bash
rgx fmt crosscheck $RGX_CORPUS_DIR/ls_pairs_rg_all.jsonl
```

- Before: expected mismatch=0, actual output was `pairs=1162 ok=1028 mismatch=134`, CROSSCHECK FAIL.
- After: `pairs=1162 ok=1162 (of which deferred=290) mismatch=0`, CROSSCHECK OK.

```bash
pwsh scripts/release-gate.ps1 -RequireCorpus
```

- After: 10/10 gates, including tpcheck ok=527 mismatch=0, tpbytes positions=1368 bad=0 and golden selfcheck 5/5.

Verified by the corpus gate going from red to green, plus unit tests where an asterisk-only position block is kept as unassigned while a 1e999 literal is still rejected.

Before the fix the corpus crosscheck prints mismatch=134 over 1162 pairs with pos[N] missing in a. After the fix it prints pairs=1162 ok=1162 mismatch=0 and the release gate is 10/10. Verified by running the same command against the same corpus directory before and after.
