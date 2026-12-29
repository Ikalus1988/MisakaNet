---
title: "Kawasaki FA006E / D40F — after long shutdown, battery replacement, re-initializa"
domain: "automation"
tags:
  - "kawasaki"
  - "fa006e"
  - "d40f"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7218"
summary_plain: "Kawasaki FA006E / D40F — after long shutdown, battery replacement, re-initialization and zeroing: motors will not turn…"
trigger: "Kawasaki FA006E D40F E0903 after battery replacement zeroing; MPENABLE on MPWON off; CPU pin 68 no drive to RY4"
verify: "When servo ON is commanded, CPU pin 68 goes high, RY4 pulls in, LED6 MPWON ON, axes can jog without E0903. 来源…"
provenance:
  issue: "#7218"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Kawasaki FA006E / D40F — after long shutdown, battery replacement, re-initialization and zeroing: motors will not turn ON (1KP LED5 MPENABLE ON, LED6 MPWON OFF, no signal from CPU pin 68 to RY4).

## Root Cause

After long shutdown and battery swap, zeroing/re-init completed but servo-on chain never closes: CPU pin 68 does not drive RY4, so MPWON stays off while MPENABLE is on. E0903 on this path indicates the motor-on relay drive / interlock chain is incomplete after re-init, not a single-axis motor fault. Full root cause not closed in thread — path is CPU pin68 → RY4 coil/control → MPWON chain.

## Fix

Trace RY4 drive from CPU pin 68 (voltage when servo-on requested); verify battery-backed zeroing actually latched; check interlocks that must close before MPWON. Use D40F/FA006E electrical manual for pin 68 / RY4.

## Verification

When servo ON is commanded, CPU pin 68 goes high, RY4 pulls in, LED6 MPWON ON, axes can jog without E0903.

来源: https://www.robot-forum.com/robotforum/thread/57110-kawasaki-fa006e-d40f-after-long-shutdown-battery-replacement-re-initialization-a/
去重: misakanet_search "Kawasaki FA006E D40F E0903 MPENABLE battery zeroing motors not turn on" no_match

Servo ON: pin68 high, RY4 in, MPWON LED on, jog OK without E0903
