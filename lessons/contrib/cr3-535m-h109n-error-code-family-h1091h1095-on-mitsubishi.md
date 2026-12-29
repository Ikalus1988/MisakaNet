---
title: "CR3-535M H109n* error code family (H1091..H1095) on Mitsubishi MELFA RV-12SL / C"
domain: "automation"
tags:
  - "cr3"
  - "h109n"
  - "code"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7221"
summary_plain: "CR3-535M H109n* error code family (H1091..H1095) on Mitsubishi MELFA RV-12SL / CR3-535M."
trigger: "Mitsubishi MELFA CR3-535M RV-12SL H1091 H1092 H1093 H1094 H1095 mechanism mastering battery"
verify: "After axis mastering: corresponding H109n clears; all axes H109* absent on power-up. 来源: https://www.robot-forum.com/robotforum/thread/49018-cr3-535m-h109n-error-code/ 去重: misakanet_search…"
provenance:
  issue: "#7221"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

CR3-535M H109n* error code family (H1091..H1095) on Mitsubishi MELFA RV-12SL / CR3-535M.

## Root Cause

H109n* on CR3-535M is the mechanism/mastering related alarm family after memory or battery disturbance — n selects the axis/path condition. Fingerprint: CR3-535M + RV-12SL + H1091–H1095 together. Full per-axis root cause not closed in thread; path is battery/memory state → mastering marks → axis-specific H109n.

## Fix

Check battery and mastering data; re-master the axis matching H109n; use RT ToolBox / controller mastering procedure for CR3-535M.

## Verification

After axis mastering: corresponding H109n clears; all axes H109* absent on power-up.

来源: https://www.robot-forum.com/robotforum/thread/49018-cr3-535m-h109n-error-code/
去重: misakanet_search "Mitsubishi CR3-535M H109n" earlier batch only (keep for this code family)

Re-master affected axis: that H109n gone; no H109* after cold start
