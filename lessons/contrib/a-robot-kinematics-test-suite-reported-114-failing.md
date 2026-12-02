---
title: "A robot-kinematics test suite reported 114 failing assertions for months and was"
domain: "mcp"
tags:
  - "and"
  - "the"
  - "in"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6061"
summary_plain: "A robot-kinematics test suite reported 114 failing assertions for months and was eventually #[ignore]d as \"known…"
trigger: "114 test failures zero_placement forward base_offset CAD frame controller base frame false failure ignored test"
verify: "With base_offset() applied, the previously failing assertions pass 114/114 and the #[ignore] can be removed; removing the transform reproduces exactly the same 114 failures (deterministic, not…"
provenance:
  issue: "#6061"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A robot-kinematics test suite reported 114 failing assertions for months and was eventually #[ignore]d as "known broken", while the library itself was correct: the test compared zero_placement() output (computed in the CAD assembly frame) against forward() output (computed in the controller base frame) as if the two were the same frame.

## Root Cause

The two APIs return poses in different frames that differ by a fixed base_offset(); asserting equality without applying the transform produces deterministic failures for every non-trivial pose. A long-red test that is really a frame mismatch is as dangerous as a false green: the gate had been running empty while everyone believed it was guarding something.

## Fix

Convert one side into the other's frame (apply/remove base_offset()) before asserting, or make the assertion frame-aware. After the fix, re-baseline and un-ignore the test so the gate is live again.

## Verification

With base_offset() applied, the previously failing assertions pass 114/114 and the #[ignore] can be removed; removing the transform reproduces exactly the same 114 failures (deterministic, not flaky).

Frame-aware assertions pass 114/114 and the test is un-ignored; dropping base_offset() reproduces exactly 114 deterministic failures.
