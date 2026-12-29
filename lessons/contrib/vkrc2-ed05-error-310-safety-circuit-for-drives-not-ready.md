---
title: "VKRC2 ed05 - Error 310 Safety circuit for drives not ready. Root Cause Error 310"
domain: "automation"
tags:
  - "vkrc2"
  - "ed05"
  - "safety"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7225"
summary_plain: "VKRC2 ed05 - Error 310 Safety circuit for drives not ready."
trigger: "KUKA VKRC2 ed05 Error 310 safety circuit for drives not ready run chain"
verify: "Safety chain fully closed: Error 310 clears and drives can be enabled in AUT. 来源: https://www.robot-forum.com/robotforum/thread/56686-vkrc2-ed05-error-310-safety-circuit-for-drives-not-ready/ 去重…"
provenance:
  issue: "#7225"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

VKRC2 ed05 - Error 310 Safety circuit for drives not ready.

## Root Cause

Error 310 on VKRC2 means the drive enable/safety chain is not closed (E-stop, gates, safe board, or run chain). On a welding VKRC2 this is the safety circuit to the drive power section, not a motor fault. Full root cause not closed in thread; path is safety chain continuity → safe inputs → drive contactor feedback.

## Fix

Walk the safety circuit (E-stop, doors, safe board LEDs); verify run chain hardware; only then reset 310. Do not bypass the safety circuit.

## Verification

Safety chain fully closed: Error 310 clears and drives can be enabled in AUT.

来源: https://www.robot-forum.com/robotforum/thread/56686-vkrc2-ed05-error-310-safety-circuit-for-drives-not-ready/
去重: misakanet_search "KUKA VKRC2 Error 310 Safety circuit" only unrelated FAQ

Safety chain closed: no 310; drives enable in AUT
