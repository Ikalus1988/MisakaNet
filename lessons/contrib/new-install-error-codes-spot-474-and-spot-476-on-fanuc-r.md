---
title: "New Install - Error Codes SPOT-474 and SPOT-476 on FANUC R-30iB during commissio"
domain: "fanuc"
tags:
  - "new"
  - "install"
  - "codes"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7219"
summary_plain: "New Install - Error Codes SPOT-474 and SPOT-476 on FANUC R-30iB during commissioning."
trigger: "FANUC R-30iB new install SPOT-474 SPOT-476 spot welding commissioning alarms"
verify: "After spot setup/config match: SPOT-474 and SPOT-476 do not return on cold start; spot schedule can run in T1. 来源…"
provenance:
  issue: "#7219"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

New Install - Error Codes SPOT-474 and SPOT-476 on FANUC R-30iB during commissioning.

## Root Cause

SPOT-474 / SPOT-476 on a new R-30iB install are spot-welding option/tooling configuration faults (process data or spot tool setup incomplete at first power-up), not a servo hardware failure. Thread diagnosis path is verify Spot process/tool setup and install options before chasing drives. Full root cause not closed in thread.

## Fix

Check Spot option / tool configuration and process data match the installed gun; complete new-install spot setup; clear alarms after configuration is consistent.

## Verification

After spot setup/config match: SPOT-474 and SPOT-476 do not return on cold start; spot schedule can run in T1.

来源: https://www.robot-forum.com/robotforum/thread/34104-new-install-error-codes-spot-474-and-spot-476/
去重: misakanet_search "FANUC SPOT-474 SPOT-476 new install spot tooling" only unrelated FAQ

Cold start after spot config: no SPOT-474/476; spot run in T1 OK
