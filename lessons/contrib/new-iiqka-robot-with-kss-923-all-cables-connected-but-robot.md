---
title: "New iiQKA robot with KSS 9.2.3: all cables connected but robot cannot jog. Start"
domain: "automation"
tags:
  - "new"
  - "iiqka"
  - "robot"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7321"
summary_plain: "New iiQKA robot with KSS 9.2.3: all cables connected but robot cannot jog."
trigger: "KUKA iiQKA KSS 9.2 27003 27004 brake test Start-up-mode grayed SmartPAD Pro Operator Device XG11"
verify: "After Operator Device=SmartPAD Pro deploy and Approve Safety Config, E-Stop on PAD turns red and robot jogs with no 27003/27004 blocking."
provenance:
  issue: "#7321"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

New iiQKA robot with KSS 9.2.3: all cables connected but robot cannot jog. Start-up-mode button is greyed out ("Switching to start-up mode not available") even as Administration/Expert. Only alarms: 27003 Brake test for axes A1-A6 required, 27004 Brake test required.

## Root Cause

1) Factory Safety Configuration ships with Operator Device = SmartPLUG even when a SmartPAD Pro is supplied — SmartPAD Pro must be selected or the enabling device is wrong. 2) In KSS 9.2.x, Start-Up mode is only available when the Ethernet Safety interface (XG11.1 connector, XG58 plug prewired) is used.

## Fix

In Safety Configuration → Hardware options → Operator Device choose SmartPAD Pro (E-Stop on PAD turns red after deploy), then Approve Safety Config. Jogging works immediately. Start-Up mode still grey until XG11 wired; upgrading to 9.3.x gives clearer on-controller guidance.

Source: https://www.robot-forum.com/robotforum/thread/56060-how-to-manually-jog-new-iiqka-robot-with-safe-operation-installed-start-up-mode/ (robot-forum.com public). Dedup: searched 'KUKA iiQKA 27003 27004 Start-up-mode SmartPAD Pro' — no match.

## Verification

After Operator Device=SmartPAD Pro deploy and Approve Safety Config, E-Stop on PAD turns red and robot jogs with no 27003/27004 blocking.
