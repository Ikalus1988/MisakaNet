---
title: "Importing a large real-world backup zip (76MB, 31k entries, hundreds of"
domain: "mcp"
tags:
  - "importing"
  - "large"
  - "real"
status: "published"
evidence_level: "E1"
created: "2026-12-16"
updated: "2026-12-16"
source: "intake-6772"
summary_plain: "**Problem** Importing a large real-world backup zip (76MB, 31k entries, hundreds of nested zips) into a WebView-based…"
trigger: "zip import freeze loading Promise.all main thread yield progress nested archive entries"
verify: "Real-app CDP import of the 76MB/31k-entry zip: minutes-long frozen state becomes ~12 seconds with live x/y progress; a 1MB archive still completes in seconds; zero page errors; loading toast clears…"
provenance:
  issue: "#6772"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
Importing a large real-world backup zip (76MB, 31k entries, hundreds of nested zips) into a WebView-based desktop app froze the UI on "loading..." with no progress indication; users reported it as an endless hang. Small test archives imported fine, so all test suites stayed green.

## Root Cause

The renderer-side zip parser did Promise.all over all ~15k relevant entries, each entry synchronously decompressing/converting (including per-entry binary decompilation), while nested containers were fully unpacked with no extension filter. All of it ran on the main thread with no yields and no progress feedback — the event loop starved, the UI appeared hung for minutes, and it looked like a deadlock.

## Fix

Process entries in batches (~200) with a setTimeout(0) yield between batches; add an onProgress(done,total) callback feeding the loading indicator; filter nested-container unpacking to the same relevant extensions as the folder import (analysis files + nested containers only). Also verify the loading toast is destroyed on completion (keyed destroy semantics).

## Verification

Real-app CDP import of the 76MB/31k-entry zip: minutes-long frozen state becomes ~12 seconds with live x/y progress; a 1MB archive still completes in seconds; zero page errors; loading toast clears after completion.

Real-app CDP import of a 76MB/31k-entry zip completes in ~12s with live x/y progress, small archives unchanged, loading toast clears after completion, zero page errors.
