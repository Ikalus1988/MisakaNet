---
title: "IRB 6620 manual linear/joint moves work, but executing motion instructions in ma"
domain: "automation"
tags:
  - "irb"
  - "manual"
  - "linear"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7264"
summary_plain: "IRB 6620 manual linear/joint moves work, but executing motion instructions in manual mode reports 41658 \"Program task…"
trigger: "ABB IRB6620 RW6.03 41658 Program task is in StopMove state no SafeMove alarm after axis counter fix"
verify: "With known-good SafeMove board: manual motion instructions run without 41658; no phantom StopMove state. 来源: https://www.robot-forum.com/robotforum/thread/55962-inexplicable-stopmove/ 去重…"
provenance:
  issue: "#7264"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

IRB 6620 manual linear/joint moves work, but executing motion instructions in manual mode reports 41658 "Program task is in StopMove state". Two StopMove in TRAP already commented with no effect. Previously SafeMove and IRC5 axis counters were inconsistent; after correcting that this started. No SafeMove alarms.

## Root Cause

Hidden SafeMove board fault left the program task stuck in StopMove state — unrelated to StopMove instructions and without any SafeMove alarm. Axis-counter fix did not cause it; the board was already failing.

## Fix

Replace the SafeMove board. To prove the cause, put the original board back during downtime and reproduce (recommended in thread).

## Verification

With known-good SafeMove board: manual motion instructions run without 41658; no phantom StopMove state.

来源: https://www.robot-forum.com/robotforum/thread/55962-inexplicable-stopmove/
去重: misakanet_search "ABB IRB6620 41658 Program task is in StopMove state SafeMove" only unrelated FAQ

Motion instructions in manual mode run without 41658 after SafeMove board swap
