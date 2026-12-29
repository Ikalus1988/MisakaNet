---
title: "DX200 controller, robot distributes liquid through nozzles on tool head. Excessi"
domain: "automation"
tags:
  - "dx200"
  - "controller"
  - "robot"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7203"
summary_plain: "DX200 controller, robot distributes liquid through nozzles on tool head."
trigger: "Yaskawa DX200 YRC excessive segment alarm 4414 HIGH R on MOVL; tool angle high axis twist; HMI speed override"
verify: "Re-run the segment after reorient/speed-cap: no 4414 excessive segment [HIGH R]; TCP path still meets process window. 来源…"
provenance:
  issue: "#7203"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

DX200 controller, robot distributes liquid through nozzles on tool head. Excessive segment [HIGH R] fault on a small MOVL; tool angle creates high axis twist so requested linear speed cannot be reached. Speeds are operator-adjustable via HMI input (0-1500), so simple global slowdown is not acceptable.

## Root Cause

Linear move speed exceeded what the joint configuration can track without excessive segment (HIGH R) on DX200/YRC; path orientation forces one axis through large motion in a short segment.

## Fix

Reorient tool/base around Z at the affected and previous positions to reduce the alarm axis motion (even a few degrees can help); or cap that move (e.g. operator cannot change speed for this segment / use VMAX). Motosim can pre-check. Permanent fix still open; temporary: lock segment speed and reorient points.

## Verification

Re-run the segment after reorient/speed-cap: no 4414 excessive segment [HIGH R]; TCP path still meets process window.

来源: https://www.robot-forum.com/robotforum/thread/56384-excessive-segment-alarm-4414/
去重: misakanet_search "Yaskawa DX200 excessive segment alarm 4414 HIGH R MOVL" no_match

After point reorient or speed cap, replay move: no 4414; process still OK
