---
title: "Kawasaki RS003N — Servo Bus Not Charging, PN Voltage 18.2V, Axis Won't Jog. Cont"
domain: "automation"
tags:
  - "kawasaki"
  - "rs003n"
  - "servo"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7207"
summary_plain: "Kawasaki RS003N — Servo Bus Not Charging, PN Voltage 18.2V, Axis Won't Jog."
trigger: "Kawasaki RS003N 30E70F PN bus 18.2V not charging ~280V; axes won't jog after X9 24V short"
verify: "PN bus rises to ~280V on power-up; drive ready; Teach jog works on all axes without bus-charge faults. 来源…"
provenance:
  issue: "#7207"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Kawasaki RS003N — Servo Bus Not Charging, PN Voltage 18.2V, Axis Won't Jog. Controller: 30E70F-A001, Serial RS0030190, Build Jan 2014, Input 240V single phase. PN bus sits at 18.2V (should be ~280V). Bus never charges, drive never ready, nothing jogs. Safe_Cir ladder both channels yellow with trigger held. Earlier shorted X9 24V pair; controller recovered logic/comms, no blown 24V fuses found, but residual damage not ruled out.

## Root Cause

Servo PN DC bus not charging after X9 24V short — charge path / input wiring (X7/X8/X9) or residual drive damage. Safe chain reports ready-ish (both channels yellow) so the hold is the uncharged PN bus, not only the safety relay. Full root cause not closed in thread; diagnostic path is wiring → charge circuit → drive.

## Fix

Verify X7/X8/X9 current wiring fully terminated; power-up error-free; Teach then Repeat motion; use Kawasaki manual to check charge circuit and PN bus. If bus stays ~18V, inspect charge resistor/relay and drive.

## Verification

PN bus rises to ~280V on power-up; drive ready; Teach jog works on all axes without bus-charge faults.

来源: https://www.robot-forum.com/robotforum/thread/56132-kawasaki-rs003n-servo-bus-not-charging-pn-voltage-18-2v-axis-won-t-jog/
去重: misakanet_search "Kawasaki RS003N servo bus PN voltage 18.2V not charging 30E70F" no_match

PN bus ~280V after power-up; drive ready; jog OK
