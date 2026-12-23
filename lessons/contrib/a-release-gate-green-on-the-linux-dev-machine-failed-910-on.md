---
title: "A release gate green on the Linux dev machine failed 9/10 on the Windows corpus"
domain: "development"
tags:
  - "multi_point_moves"
  - "return"
  - "rgx-cli"
status: "published"
evidence_level: "E1"
created: "2026-12-23"
updated: "2026-12-23"
source: "intake-6895"
summary_plain: "A release gate green on the Linux dev machine failed 9/10 on the Windows corpus machine, with two clippy errors no…"
trigger: "clippy needless_return cfg windows dead_code never used platform blind spot cross-platform gate -D warnings"
verify: "Same commit, same Windows machine, before and after: ```bash cargo clippy --workspace --all-targets -- -D warnings ``` - Before: expected a clean exit, actual output was exit code 101 with the two…"
provenance:
  issue: "#6895"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A release gate green on the Linux dev machine failed 9/10 on the Windows corpus machine, with two clippy errors no other platform could see.

## Root Cause

Both lived inside platform-gated code. (1) the needless_return sat in a `#[cfg(windows)]` block macOS never compiles. (2) the helper `multi_point_moves` had one caller, a `#[cfg(target_os = "linux")]` test, so on every non-Linux target it was dead code and `-D warnings` promoted that to an error. Clippy on a single platform never lints code behind foreign cfg gates, so a single-platform gate is structurally blind to both.

## Fix

Drop the `return` so the two mutually exclusive cfg blocks act as tail expressions, and put the same `#[cfg(target_os = "linux")]` gate on the helper. For the class of bug rather than these two sites, run clippy on at least two platforms, or add a windows-latest clippy job to CI.

## Verification

Same commit, same Windows machine, before and after:

```bash
cargo clippy --workspace --all-targets -- -D warnings
```

- Before: expected a clean exit, actual output was exit code 101 with the two errors above.
- After: exit code 0, no warnings.

```bash
pwsh scripts/release-gate.ps1 -RequireCorpus
```

- Before: 9/10, FAIL on `cargo clippy -D warnings`.
- After: `RELEASE GATE PASSED - ok to ship (10/10 gates)`.

Verified by the gate going red to green on the platform that reported the failure, with the same command still exiting 0 on Linux.

Before: `cargo clippy --workspace --all-targets -- -D warnings` exits 101 on Windows with the two errors in ## Error while exiting 0 on Linux. After the 2-line fix the same command exits 0 on Windows, and `release-gate.ps1 -RequireCorpus` prints RELEASE GATE PASSED with 10/10 gates (was 9/10). Verified same commit, same machine, before and after.
