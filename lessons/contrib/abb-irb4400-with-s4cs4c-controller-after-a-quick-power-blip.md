---
title: "ABB IRB4400 with S4C/S4C+ controller. After a quick power blip the robot reboote"
domain: "automation"
tags:
  - "abb"
  - "irb4400"
  - "s4c"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7109"
summary_plain: "ABB IRB4400 with S4C/S4C+ controller."
trigger: "39237 33415 20030 10034 IRB4400 S4C S4C+ drive communication RJ45 X3 daisy-chain GT drive power blip"
verify: "After re-crimping all RJ45 and swapping the faulty GT drive, cold reboot: errors 39237/33415/20030/10034 must not appear and the robot enables normally."
provenance:
  issue: "#7109"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB4400 with S4C/S4C+ controller. After a quick power blip the robot rebooted into errors 39237, 33415, 20030 and 10034 together (after the boot sequence completes). Already replaced: SMB cable panel→robot, SMB board, all drive units, CPU/memory/robot boards in the rack. Still failing after a week. Communication to the drives is daisy-chain from Base Connector Unit X3 to the drives (DC-Link rectifier has its own comm line).

## Root Cause

Two independent faults sharing one symptom: (1) a bad GT drive module and (2) a bad/intermittent RJ45 connector on the cable to another drive. RJ45 connectors on S4C/S4C+ drive chains get brittle with age and are a known cause of these drive-comm errors. Because the chain is daisy-chained the system cannot name which drive is faulty, so replacing one part at a time never cleared the symptom.

## Fix

Inspect/re-crimp ALL RJ45 connectors on the X3→drive and DC-Link cables (ABB service kit did this proactively on S4C/S4C+ sales). Then swap GT drives one by one with a known-good unit — all 3 GT drives on IRB4400/6400 are identical, so one spare suffices. Carry drives by the heatsink; the plastic covers are brittle with age. Also verify Panel Unit run-chain jumpers X1–X4 before condemning boards.

Source: https://www.robot-forum.com/robotforum/thread/56538-irb4400-s4-errors-on-startup-39237-33415-20030-10034/
Dedup: misakanet_search("IRB4400 S4C 39237 33415 20030 10034 drive RJ45 X3") returned no_match.

## Verification

After re-crimping all RJ45 and swapping the faulty GT drive, cold reboot: errors 39237/33415/20030/10034 must not appear and the robot enables normally.
