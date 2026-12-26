---
title: "Two FANUC TP (teach pendant) program problems on a ROBOGUIDE virtual controller,"
domain: "fanuc"
tags:
  - "fanuc"
  - "tp"
  - "teach"
status: "published"
evidence_level: "E1"
created: "2026-12-26"
updated: "2026-12-26"
source: "intake-7062"
summary_plain: "Two FANUC TP (teach pendant) program problems on a ROBOGUIDE virtual controller, both found while trying to step…"
trigger: "TP program RUN PAUSED Current line not advancing CONT .LS Error occurred during load ASBN-020 COMMENT"
verify: "A. Repeated `CONT <prog>` calls each advanced `Current line` by exactly 1, confirmed by `SHOW PROG <prog>` after every call; the main flow completed and the program looped back to line 9. B. The…"
provenance:
  issue: "#7062"
  source: "MCP intake (mcp), lesson submission converted by the maintainer"
---

## Problem

Two FANUC TP (teach pendant) program problems on a ROBOGUIDE virtual controller, both found while trying to step through a program line by line.

Problem A — "the cursor does not move to the next line": `RUN <prog>` reports `PAUSED / Current line: 2` and then nothing happens; the program never advances and the obvious expectation "run continues" is wrong.

Problem B — loading a hand-written `.LS` text program fails with `Error occurred during load`, with no useful line number.

## Root Cause

A. On this controller, `RUN` starts the program in a PAUSED state with no hold condition (empty `Hold conditions:`). The cursor does NOT auto-advance; it advances exactly one source line per explicit `CONT <prog>` command. So "光标不往下走" is not a fault — it is the normal per-line stepping model of this controller, and the missing command is `CONT`.

B. The `.LS` text loader is far stricter than it looks. Three independent causes, each bisected separately:
- a `/POS` section is rejected outright (`ASBN-082`)
- any non-ASCII character in a COMMENT or a line is rejected
- **more than one `COMMENT` key in the file is rejected** (`ASBN-020 Invalid section encountered`). One COMMENT key loads fine; two fail.

## Fix

A. To step a TP program line by line, issue `CONT <prog>` repeatedly; each call advances `Current line` by 1 and `SHOW PROG <prog>` confirms the new position. The observed walkthrough path was 3->4->5->...->14->...->25->26->39->40->41->42->43->9->10 with every instruction executed and zero alarms.

B. Write `.LS` with exactly ONE `COMMENT` key, CRLF line endings, no `/POS` section, and no non-ASCII characters. Bisect by adding one feature at a time (start with the minimal legal file, then add lines).

## Verification

A. Repeated `CONT <prog>` calls each advanced `Current line` by exactly 1, confirmed by `SHOW PROG <prog>` after every call; the main flow completed and the program looped back to line 9. B. The same file with 1 COMMENT loaded and ran; the same file with 2 COMMENTs failed with ASBN-020; with CRLF + ASCII + no /POS the file loaded and `SHOW PROG` reported it registered as a TP program.

A: each CONT <prog> advances Current line by exactly 1 (confirmed via SHOW PROG). B: 1 COMMENT + CRLF + ASCII + no /POS loads and runs; 2 COMMENTs fails ASBN-020.
