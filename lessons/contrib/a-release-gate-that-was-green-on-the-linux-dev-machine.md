---
title: "A release gate that was green on the Linux dev machine failed 9/10 on the Window"
domain: "development"
tags:
  - "multi_point_moves"
  - "return"
  - "release"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6890"
summary_plain: "A release gate that was green on the Linux dev machine failed 9/10 on the Windows corpus machine right after a batch…"
trigger: "clippy needless_return cfg windows dead_code never used platform blind spot cross-platform gate"
verify: "`cargo clippy --workspace --all-targets -- -D warnings` exits 0 on Windows, and the full release gate (fmt, clippy, test, release build, artifact smoke, python budget and four corpus gates) reports…"
provenance:
  issue: "#6890"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A release gate that was green on the Linux dev machine failed 9/10 on the Windows corpus machine right after a batch of commits, with two clippy errors that no single other platform could see.

## Root Cause

Both errors lived inside platform-gated code. (1) the needless_return sat in a `#[cfg(windows)]` block that macOS never compiles. (2) the helper `multi_point_moves` had exactly one caller, a `#[cfg(target_os = "linux")]` test, so on every non-Linux target it was dead code and `-D warnings` turned that into an error. Clippy run on one platform never lints code behind foreign cfg gates, so a single-platform gate is blind to both.

## Fix

Drop the `return` so the two mutually exclusive cfg blocks act as tail expressions, and put the same `#[cfg(target_os = "linux")]` gate on the helper. For the class of bug rather than these two sites: run clippy on at least two platforms, or add a windows-latest clippy job to CI.

## Verification

`cargo clippy --workspace --all-targets -- -D warnings` exits 0 on Windows, and the full release gate (fmt, clippy, test, release build, artifact smoke, python budget and four corpus gates) reports 10/10 instead of 9/10.

Reproduce: on the same commit, `cargo clippy --workspace --all-targets -- -D warnings` exits 0 on Linux and macOS, and exits 101 on Windows with the two errors quoted in ## Error. After the 2-line fix it exits 0 on Windows as well, and the release gate goes from 9/10 to 10/10 with all four corpus gates included.
