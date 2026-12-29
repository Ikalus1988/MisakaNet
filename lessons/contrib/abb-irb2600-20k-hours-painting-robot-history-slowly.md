---
title: "ABB IRB2600 (~20k hours, painting robot history) slowly developed a clunk/rattle"
domain: "automation"
tags:
  - "abb"
  - "irb2600"
  - "hours"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7117"
summary_plain: "ABB IRB2600 (~20k hours, painting robot history) slowly developed a clunk/rattle on axis 1 at starts, stops and…"
trigger: "IRB2600 axis 1 clunk rattle brake friction disk split SBR-110-113EZ 3HAC034644 resolver end commutation TuneMaster"
verify: "After brake replacement and commutation dial-in, axis 1 starts/stops silently and holds position with power off (no clunk when pushing the arm, holding torque ~4.5Nm)."
provenance:
  issue: "#7117"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB2600 (~20k hours, painting robot history) slowly developed a clunk/rattle on axis 1 at starts, stops and direction changes over ~4 months; sounds like pinion play but the axis stays accurate. Magnetic plug at the axis-1 motor base is clean; gearbox and pinion are perfect. Noise is also present with the robot fully powered off (brakes engaged) when pushing the arm around axis 1. Loudest at the motor encoder/resolver end, not the gearbox. Motor part 3HAC034644-004.

## Root Cause

The brake friction disk inside the axis-1 motor (resolver end) had split in two. It still "worked" because the pieces stayed captured between the pressure plates, but the free play produced the clunk on every torque transition. The brake is a Tamagawa SBR-110-113EZ made specifically for ABB (same SBR-110 family: end suffix = thickness/wiring/bolt pattern).

## Fix

Pull the motor, separate the resolver-case end (shaft puller needed) and replace the brake assembly. Gap matters: too small = excessive wear, too large = arm creeps as servo power drops. Check new disks for cupping (surface-grind or sand on a flat sheet if needed) and touch up the brake surfaces. Commutation after reassembly: mark shafts/resolver before disassembly; apply 24VDC (current-limited) to two motor poles to spin to "zero", then use TuneMaster to read the exact resolver output. Brake holding torque ≈4.5Nm.

Source: https://www.robot-forum.com/robotforum/thread/55894-irb2600-clunking-rattling-on-axis-1/
Dedup: misakanet_search("IRB2600 axis 1 clunk brake friction disk SBR-110 split") returned no_match.

## Verification

After brake replacement and commutation dial-in, axis 1 starts/stops silently and holds position with power off (no clunk when pushing the arm, holding torque ~4.5Nm).
