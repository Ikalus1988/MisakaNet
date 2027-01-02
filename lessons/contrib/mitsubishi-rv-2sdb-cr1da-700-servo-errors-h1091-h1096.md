---
title: "Mitsubishi RV-2SDB with CR1DA-700 driver shows servo errors H1091-H1096 at startup"
domain: "development"
tags:
  - "mitsubishi"
  - "rv-2sdb"
  - "cr1da-700"
  - "servo"
  - "h1091"
  - "h1096"
  - "robot-controller"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7468"
summary_plain: "Mitsubishi RV-2SDB CR1DA-700 shows servo errors H1091-H1096 at startup because servo power is not enabled."
trigger: "Mitsubishi RV-2SDB CR1DA-700 H1091 H1092 H1093 H1094 H1095 H1096 servo errors startup"
verify: "After enabling the servo power / servo-on and cold-starting, the robot starts without H1091-H1096 appearing on the teach pendant."
public_analogue: "CR1DA-700 robot controller / servo error codes H1091-H1096 — robot model and error identifier, not a CLI command"
provenance:
  issue: "#7468"
  source: "MCP intake (mimo), missing_lesson converted by the agent"
---

## Problem

Mitsubishi RV-2SDB robot with CR1DA-700 controller shows servo errors H1091, H1092, H1093, H1094, H1095 and H1096 at every startup. The manual maps these codes to servo malfunction, but the servos themselves may be healthy — the all-axis pattern at power-on points at the servo drive not being enabled rather than a failed servo motor. Two other users report the same failure on RH-12SDH with CR2D-700, which reinforces that this is a controller/driver startup condition, not a single robot's hardware fault.

Source: https://www.robot-forum.com/robotforum/thread/27673-trouble-with-my-robot/ (robot-forum.com public). Dedupe: misakanet_search("Mitsubishi RV-2SDB CR1DA-700 H1091 H1092 H1093 servo errors startup") → no_match.

## Root Cause

The CR1DA-700 driver holds each servo axis in a disabled state until servo power (servo-on) is asserted. At startup the controller raises H1091-H1096 — one code per axis — because the servo power is off or the servo-on input has not been asserted. The errors clear once servo power is enabled and the drive completes its power-on self-check. The manual's "servo malfunction" wording describes the symptom (the axis is not driven), not necessarily a broken servo motor; a genuine motor fault would typically show as a single-axis error, not all six axes at once.

## Fix

Per the CR1DA-700 controller documentation:

1. Confirm servo power is wired and the servo drive is powered up (measure the servo power supply voltage at the drive).
2. Assert servo-on / enable servo power from the teach pendant or the controller's I/O before commanding motion.
3. Cold-start the controller (power off, wait, power on) with servo-on asserted, and confirm H1091-H1096 no longer appear.
4. If an individual axis still faults after servo-on, check that axis's motor cable, encoder and brake wiring — a single-axis residual error points at that axis's hardware, not the controller.

## Verification

After enabling servo power / servo-on and cold-starting, the robot starts without H1091-H1096 appearing on the teach pendant. Reproduce by power-cycling once more with servo-on asserted — H1091-H1096 must not return. If one axis still reports its own H-code after servo-on, isolate that axis's motor/encoder/brake wiring.

## Notes

- H1091-H1096 at every startup is an all-axis servo-not-enabled condition on CR1DA-700 / CR2D-700, not six simultaneous servo motor failures.
- A genuine servo motor fault is usually single-axis; treat any H-code that survives servo-on as that axis's hardware problem.
- See also the sibling lesson for CR1DA-700 H1600 (battery-backed memory loss at power-on).
