---
title: "Several Yaskawa manipulators with DX100 / DX200 controllers: alignment marks and"
domain: "automation"
tags:
  - "several"
  - "yaskawa"
  - "manipulators"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7227"
summary_plain: "Several Yaskawa manipulators with DX100 / DX200 controllers: alignment marks and zeroing sensor covers missing; home…"
trigger: "Yaskawa DX100 DX200 missing alignment marks zeroing covers home calibration replaced motor controller"
verify: "After re-mastering from the jig reference: all joints return to recorded home within tolerance; no mastering alarms on power-up. 来源…"
provenance:
  issue: "#7227"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Several Yaskawa manipulators with DX100 / DX200 controllers: alignment marks and zeroing sensor covers missing; home position calibration from scratch required. Mismatched controllers and replaced motors make factory marks unusable.

## Root Cause

After mark/sensor-cover loss and motor/controller mismatch, standard mastering procedure cannot run — encoder origin and mechanical home must be reconstructed. Fingerprint: Yaskawa DX100/DX200 + missing alignment marks + replaced motors/controllers.

## Fix

Establish a consistent mechanical reference (fixture/jig or measured pose), then run encoder set / mastering from that reference; record new marks. Do not guess zero from soft limits alone.

## Verification

After re-mastering from the jig reference: all joints return to recorded home within tolerance; no mastering alarms on power-up.

来源: https://www.robot-forum.com/robotforum/thread/56979-home-position-calibration-from-scratch-missing-alignment-marks-mismatched-controllers-replaced-motors/
去重: misakanet_search "Yaskawa DX200 home position calibration missing marks" not previously filed this round

Jig-based re-master: home pose within tolerance; no master alarms
