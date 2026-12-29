---
title: "KR C2 Ed 05: RDW configuration error and RCDSafe disable. Root Cause RDW configu"
domain: "automation"
tags:
  - "kr"
  - "c2"
  - "ed"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7224"
summary_plain: "KR C2 Ed 05: RDW configuration error and RCDSafe disable."
trigger: "KUKA KR C2 Ed05 RDW configuration error RCDSafe disable SafeRDW jumper"
verify: "After RDW/SafeRDW config restored: no RDW configuration error, RCDSafe no longer disabled, drives can be enabled. 来源…"
provenance:
  issue: "#7224"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KR C2 Ed 05: RDW configuration error and RCDSafe disable.

## Root Cause

RDW configuration error on KR C2 Ed05 drops the safe drive-ready path (RCDSafe disable). Typical cause is SafeRDW / safety IO jumper or configuration mismatch after board or wiring work — the safe robot data window path is not as configured. Full root cause not closed in thread.

## Fix

Check SafeRDW safety IO jumpers and RDW configuration against the Ed05 wiring diagram; restore expected jumpers/config before re-enabling drives.

## Verification

After RDW/SafeRDW config restored: no RDW configuration error, RCDSafe no longer disabled, drives can be enabled.

来源: https://www.robot-forum.com/robotforum/thread/46786-kr-c2-ed-05-rdw-configuration-error-and-rcdsafe-disable/
去重: misakanet_search "KUKA KR C2 RDW configuration error RCDSafe disable" only unrelated FAQ

Power-up: no RDW config error; RCDSafe enabled; drives enable OK
