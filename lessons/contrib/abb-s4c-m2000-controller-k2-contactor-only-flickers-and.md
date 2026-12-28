---
title: "ABB S4C+ (M2000) controller: K2 contactor only flickers and never pulls in; \"Con"
domain: "automation"
tags:
  - "abb"
  - "s4c"
  - "m2000"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7110"
summary_plain: "ABB S4C+ (M2000) controller: K2 contactor only flickers and never pulls in; \"Contactor conflict\" error 370071."
trigger: "370071 Contactor Conflict S4C+ K2 flickers AL26-30-10 AF26Z-30-00-21 run chain wire 370 284 deadman"
verify: "With correct 24VDC 4-pole contactor and no 370→284 jumper, holding the deadman makes K2 pull in solidly and no 370071 is raised."
provenance:
  issue: "#7110"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB S4C+ (M2000) controller: K2 contactor only flickers and never pulls in; "Contactor conflict" error 370071. Everything replaced. Jumping wire 370 around to wire 284 (bypassing the board transistors / entire 0V run chain) makes K2 pull in and the robot jogs. Wire 284 to chassis: 18V idle, drops to 4V with deadman held. Coil: 3V idle, 7V with deadman. Panel Unit jumpers X1(3-4-5)(7-8)(9-10)(11-12), X2 same, X3(3-4)(7-8-9)(10-11-12), X4 same all ring true.

## Root Cause

Wrong contactor kit. Original K1/K2 contactors are AL26-30-10-81 (24VDC coil, 4 aux contacts = 1-NC + 3-NO, paired with CA5-31M aux block). They became obsolete; ABB supplied an IRC5 replacement kit AF26Z-30-00-21 which has an electronic board controlling the coil voltage. That electronic coil driver is not compatible with the S4C+ 0V run chain, so K2 flickers and 370071 is raised. The 370→284 "fix" only bypasses the run chain and hides the real problem.

## Fix

Fit a true 24VDC 4-pole contactor with 1-NC + 3-NO aux (AL26-30-10 + CA5-31M or equivalent). Do NOT use the IRC5 AF26Z-30-00-21 kit on S4C+ K1/K2. Verify Panel Unit run-chain jumpers first. Test contactor close ~19V / open ~16-17V with a variable supply; both K1 and K2 should operate at the same voltage.

Source: https://www.robot-forum.com/robotforum/thread/56156-contactor-conflict-370071/
Dedup: misakanet_search("S4C+ contactor conflict 370071 K2 AL26-30-10 AF26Z-30-00-21") — no matching lesson.

## Verification

With correct 24VDC 4-pole contactor and no 370→284 jumper, holding the deadman makes K2 pull in solidly and no 370071 is raised.
