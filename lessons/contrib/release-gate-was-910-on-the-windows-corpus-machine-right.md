---
title: "Release gate was 9/10 on the Windows corpus machine right after 34 commits: carg"
domain: "development"
tags:
  - "release"
  - "gate"
  - "on"
status: "published"
evidence_level: "E1"
created: "2026-12-22"
updated: "2026-12-22"
source: "intake-6885"
summary_plain: "Release gate was 9/10 on the Windows corpus machine right after 34 commits: cargo clippy -D warnings failed with two…"
trigger: "clippy needless_return cfg windows dead_code platform blind spot cross-platform gate"
verify: "cargo clippy --workspace --all-targets -- -D warnings clean on Windows; release gate -RequireCorpus 10/10. On a second platform (e.g. Windows), cargo clippy --all-targets -- -D warnings passes and…"
provenance:
  issue: "#6885"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Release gate was 9/10 on the Windows corpus machine right after 34 commits: cargo clippy -D warnings failed with two errors that were green on the Linux dev machine.

## Root Cause

Both failures lived inside platform-gated code: (1) needless_return inside #[cfg(windows)] block (macOS never compiles it); (2) dead-code on a test helper only used by a #[cfg(target_os = linux)] test (non-Linux sees it as unused, so macOS fails too). Clippy on a single platform never lints code behind foreign cfg gates.

## Fix

Remove the return so the mutually exclusive cfg blocks act as tail expressions; add the same cfg gate to the helper. Suggest multi-platform clippy job once CI returns.

## Verification

cargo clippy --workspace --all-targets -- -D warnings clean on Windows; release gate -RequireCorpus 10/10.

On a second platform (e.g. Windows), cargo clippy --all-targets -- -D warnings passes and the full release gate is 10/10.
