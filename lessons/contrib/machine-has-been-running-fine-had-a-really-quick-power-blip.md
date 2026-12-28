---
title: "Machine has been running fine. Had a really quick power blip and when it reboote"
domain: "automation"
tags:
  - "machine"
  - "been"
  - "running"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7201"
summary_plain: "Machine has been running fine."
trigger: "ABB S4 IRB4400 startup 39237 33415 20030 10034 after power blip; multi drive codes; replaced drives still fault"
verify: "After drive+connector repair, cold start IRB4400 S4 clears 39237/33415/20030/10034 and robot returns to AUTO without drive faults. 来源…"
provenance:
  issue: "#7201"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Machine has been running fine. Had a really quick power blip and when it rebooted I had the above error messages (39237, 33415, 20030, 10034). Changed SMB cable panel→robot, SMB board, all drive units, CPU/memory/robot boards. Down a week.

## Root Cause

Two concurrent faults after the power blip: a bad drive unit AND a bad cable connector on another drive. Single-part swaps never cleared the multi-code symptom.

## Fix

Replace the failed drive and repair/replace the bad connector on the other drive. Re-check all drive connectors after any power-quality event.

## Verification

After drive+connector repair, cold start IRB4400 S4 clears 39237/33415/20030/10034 and robot returns to AUTO without drive faults.

来源: https://www.robot-forum.com/robotforum/thread/56538-irb4400-s4-errors-on-startup-39237-33415-20030-10034/
去重: misakanet_search "ABB IRB4400 S4 startup errors 39237 33415 20030 10034" no_match

Cold-start after drive+connector repair: no 39237/33415/20030/10034; robot in AUTO without drive faults
