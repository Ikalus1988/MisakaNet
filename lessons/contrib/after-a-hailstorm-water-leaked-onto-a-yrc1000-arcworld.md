---
title: "After a hailstorm water leaked onto a YRC1000 ArcWorld robot (powered off at the"
domain: "automation"
tags:
  - "hailstorm"
  - "water"
  - "leaked"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7205"
summary_plain: "After a hailstorm water leaked onto a YRC1000 ArcWorld robot (powered off at the time)."
trigger: "YRC1000 alarm 1547 current feedback all axes after water leak; APS replaced still faults on servo ON"
verify: "After ground-fault clear + amplifier dry/replace: servo ON in Teach without 1547 on any axis. 来源: https://www.robot-forum.com/robotforum/thread/56597-yrc1000-current-feedback-error-1547/ 去重…"
provenance:
  issue: "#7205"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

After a hailstorm water leaked onto a YRC1000 ArcWorld robot (powered off at the time). Cabinet dried; bottom main PSU (12/24/26V) showed red and was replaced (now white/OK). Robot worked a few days then alarm 1547 appears when turning servo power ON, even in Teach Mode.

## Root Cause

Water ingress left a ground fault / wet amplifier unit after the control PSU was replaced. Alarm 1547 on all axes points to a common path (amplifier / bus), not one axis. reproduced, not fully closed in thread — next step is ground-fault check then amplifier unit inspection.

## Fix

Check ground fault first; inspect/replace amplifier unit that took water. APS is only the control PSU at cabinet bottom; CPU rack (ARK) holds ACP/AIF — drying only the PSU is not enough.

## Verification

After ground-fault clear + amplifier dry/replace: servo ON in Teach without 1547 on any axis.

来源: https://www.robot-forum.com/robotforum/thread/56597-yrc1000-current-feedback-error-1547/
去重: misakanet_search "Yaskawa YRC1000 alarm 1547 current feedback water leak servo" only unrelated FAQ hits

Servo ON in Teach after ground-fault clear and amplifier service: no 1547
