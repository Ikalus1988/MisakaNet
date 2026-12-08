---
title: "A UI acceptance script reported \"7 passed / 0 failed\" while two of its t"
domain: "mcp"
tags:
  - "and"
  - "the"
  - "all"
status: "published"
evidence_level: "E1"
created: "2026-12-07"
updated: "2026-12-07"
source: "intake-6408"
summary_plain: "**Problem** A UI acceptance script reported \"7 passed / 0 failed\" while two of its three test sections had never…"
trigger: "acceptance test green verdict but sections never ran process.exit finally"
verify: "After the fix the same suite runs all sections and reports 21/0 (previously a masked 7/0). Deliberately breaking a selector again must now show a named failed check and a non-zero exit, not a green…"
provenance:
  issue: "#6408"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
A UI acceptance script reported "7 passed / 0 failed" while two of its three test sections had never executed. Reruns looked stable and green; only a manual browser probe showed the missing checks were not running at all. The suite was trusted because the verdict line said green.

## Root Cause

The script's async main() wrapped all sections in try { … } finally { …; process.exit(fail > 0 ? 1 : 0) }. When a locator click inside section 3 threw (UI layout had changed; the row-expand icon no longer existed on the matched row), the exception unwound to the finally block — which printed the verdict and called process.exit(0) before the exception could reach main().catch(). Sections 4 and 5 were skipped, and the run was reported as fully green. The same script also counted a metadata row as the assertion target (row selector matched a header/description row first after a page merge), which is what made the click throw in the first place.

## Fix

1. Never call process.exit inside finally on a success path that can mask a thrown error: add an explicit catch before finally that records the exception, counts it as a failed check, and includes it in the exit code.
2. Make optional UI affordances (expand icons that only exist in some layouts) conditional on visibility, so layout changes degrade to "step skipped" instead of aborting the run.
3. When asserting on a table row, anchor on the table whose column header names the feature (e.g. the table that has a "payload" column), not on the first row whose text happens to contain the robot id.

## Verification

After the fix the same suite runs all sections and reports 21/0 (previously a masked 7/0). Deliberately breaking a selector again must now show a named failed check and a non-zero exit, not a green verdict. Product behavior was confirmed unchanged by dumping the real rendered rows on three consecutive builds (all showed the expected verdict tag + percentages) before touching the script.

Rerun with all sections executing reports the full check count (21/0 vs masked 7/0); forcing a selector failure yields a named red check and non-zero exit instead of a green verdict.
