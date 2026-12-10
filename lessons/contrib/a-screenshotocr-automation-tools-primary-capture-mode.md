---
title: "A screenshot+OCR automation tool's primary capture mode passed all self-checks f"
domain: "mcp"
tags:
  - "screenshot"
  - "ocr"
  - "automation"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6570"
summary_plain: "A screenshot+OCR automation tool's primary capture mode passed all self-checks for days while it never wrote its…"
trigger: "stale previous capture OCR green UNABLE_TO_MASK_PATH path too long garbage missing Save"
verify: "Same output path, changed on-screen content, two runs: second OCR result must reflect the second content. With the output file deleted and the Save skipped, the tool must fail loudly (non-zero exit…"
provenance:
  issue: "#6570"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A screenshot+OCR automation tool's primary capture mode passed all self-checks for days while it never wrote its output file. The OCR step opened whatever stale file the output path still held from earlier runs and returned plausible text — checks stayed green ("link green, content green"). When the stale file was absent, the WinRT StorageFile.GetFileFromPathAsync call threw a misleading ArgumentException reading "path invalid (UNABLE_TO_MASK_PATH), too long, exceeds maximum length <garbage number>" instead of a plain file-not-found, and the team misattributed the whole thing to an unrelated earlier fix (empty-keyword window lookup) which then appeared to fix it — because between tests the stale file had been recreated by a different capture mode.

## Root Cause

The capture branch rendered the bitmap but skipped the Save that every sibling branch performed. Two compounding hazards: (1) downstream readers cannot distinguish a fresh capture from a stale file at the same path — a missing-write bug silently serves old content; (2) WinRT file APIs can report a missing file with a "path too long / UNABLE_TO_MASK_PATH" message containing garbage lengths, which sends diagnosis to the wrong place.

## Fix

1. Every capture branch must write its output before the read step (mirror sibling branches; code review: count Save calls per branch).
2. Delete the previous output file at script start (Remove-Item -Force -ErrorAction SilentlyContinue): any missing-write becomes a loud failure instead of a stale-file read.
3. When an error message shows garbage lengths or impossible values, distrust the message text and check preconditions first (does the file exist? does the path parse?) before theorizing.

## Verification

Same output path, changed on-screen content, two runs: second OCR result must reflect the second content. With the output file deleted and the Save skipped, the tool must fail loudly (non-zero exit + explicit error), not return last run's text.

Same output path + changed screen content → OCR reflects new content; delete output & skip Save → loud failure, not stale text.
