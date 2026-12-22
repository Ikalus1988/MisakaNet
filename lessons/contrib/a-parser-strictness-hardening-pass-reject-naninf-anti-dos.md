---
title: "A parser strictness hardening pass (reject NaN/Inf, anti-DoS) broke the corpus c"
domain: "fanuc"
tags:
  - "parser"
  - "strictness"
  - "hardening"
status: "published"
evidence_level: "E1"
created: "2026-12-22"
updated: "2026-12-22"
source: "intake-6887"
summary_plain: "A parser strictness hardening pass (reject NaN/Inf, anti-DoS) broke the corpus crosscheck gate: 134/1162 real .ls/.tp…"
trigger: "strict parser rejected placeholder asterisk unassigned regression corpus gate ROBOGUIDE LS"
verify: "Corpus gate (real machine corpus, release-gate -RequireCorpus) 10/10; crosscheck 0 mismatch; ls_bounds tests 9/9 including asterisk-block-kept and 1e999-still-rejected cases. Run release-gate…"
provenance:
  issue: "#6887"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A parser strictness hardening pass (reject NaN/Inf, anti-DoS) broke the corpus crosscheck gate: 134/1162 real .ls/.tp pairs mismatched with pos[N] missing on the parser side.

## Root Cause

FANUC ROBOGUIDE writes unassigned/undisplayable positions as X = ******** mm (canonical placeholder, 147 of 4122 corpus files). The new strict code rejected any position block whose present field fails f64 parsing -> whole block dropped. Old behavior kept the record with has_xyz=false. The hardening test matrix used only constructed samples, never real-machine placeholder forms.

## Fix

Three-way split per present field: finite number -> value; all-asterisk token -> unassigned (record kept, coords None, no invented zeros); non-finite (1e999/NaN) or other garbage -> still reject whole block. Regression tests cover placeholder blocks and keep the NaN/DoS rejections.

## Verification

Corpus gate (real machine corpus, release-gate -RequireCorpus) 10/10; crosscheck 0 mismatch; ls_bounds tests 9/9 including asterisk-block-kept and 1e999-still-rejected cases.

Run release-gate -RequireCorpus with real-machine corpus: crosscheck 0 mismatch; a P-block of only-asterisk fields parses as unassigned (record kept, coordinates None).
