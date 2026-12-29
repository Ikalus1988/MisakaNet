---
title: "Yaskawa XRC control with UP130. Batteries were dead and the memory was lost with"
domain: "automation"
tags:
  - "yaskawa"
  - "xrc"
  - "control"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7226"
summary_plain: "Yaskawa XRC control with UP130."
trigger: "Yaskawa XRC UP130 dead batteries memory lost cmos.bin no backup mastering"
verify: "After cmos/mastering restore: UP130 masters all axes, no memory-lost alarms, can run a known program. 来源: https://www.robot-forum.com/robotforum/thread/56846-cmos-bin-for-xrc-with-up130/ 去重…"
provenance:
  issue: "#7226"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Yaskawa XRC control with UP130. Batteries were dead and the memory was lost with no backup available. Replaced batteries and re-initialized. Need cmos.bin / system identity after total memory loss on XRC+UP130.

## Root Cause

XRC controller + UP130 manipulator lost all CMOS-backed memory when batteries failed; after battery replace there is no cmos.bin/backup so mastering and options must be rebuilt. Fingerprint: XRC + UP130 + dead batteries + no backup.

## Fix

Rebuild cmos/system data from UP130-specific init and mastering (or obtain matching cmos.bin from known-good same model); re-master all axes against marks; restore options. Do not copy a mismatched UP6/UP130 image blindly.

## Verification

After cmos/mastering restore: UP130 masters all axes, no memory-lost alarms, can run a known program.

来源: https://www.robot-forum.com/robotforum/thread/56846-cmos-bin-for-xrc-with-up130/
去重: misakanet_search "Yaskawa XRC UP130 cmos.bin batteries dead" only unrelated FAQ

Re-master UP130 after cmos restore: axes master, no memory-lost alarms
