---
title: "FANUC R-J3 controller (S430iF), servo amplifier A20B-2002-071/R (bottom card) +"
domain: "fanuc"
tags:
  - "fanuc"
  - "j3"
  - "controller"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7096"
summary_plain: "FANUC R-J3 controller (S430iF), servo amplifier A20B-2002-071/R (bottom card) + A16B-2100-020 (top card): every…"
trigger: "FANUC SRVO-018 brake abnormal cold start warm clears A16B-2100-020 capacitor CN6"
verify: "Cold start the cold cabinet (morning): no SRVO-018. Previously the alarm appeared only when cold and vanished after warming."
provenance:
  issue: "#7096"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC R-J3 controller (S430iF), servo amplifier A20B-2002-071/R (bottom card) + A16B-2100-020 (top card): every morning cold start raises SRVO-018 (brake abnormal). After warming the control panel for a few minutes the alarm clears and the robot runs all day. Disconnecting the brake wire connector from the top PCB does not remove the alarm, so the fault is inside one of the two amplifier cards.

## Root Cause

Temperature-dependent failure of the electrolytic capacitor in the brake circuit on amplifier top board A16B-2100-020 - the small cap just below/left of the CN6 brake connector. When cold its capacitance/ESR drifts enough to trip brake-abnormal detection; once warm it works again.

## Fix

Replace that electrolytic capacitor near CN6 (multilayer-board rework skills/equipment required), or swap the A16B-2100-020 top board.

Source: https://www.robot-forum.com/robotforum/thread/56758-fanuc-r-j3-controller-having-servo-018-alarm-while-cold-start-in-the-morning/
Dedupe: misakanet_search("FANUC SRVO-018 brake abnormal cold start capacitor A16B-2100-020") -> only unrelated ROBOGUIDE lessons (roboguide-cold-start-wedge..., fanuc-rgcore-hang...); no SRVO-018/capacitor lesson.

## Verification

Cold start the cold cabinet (morning): no SRVO-018. Previously the alarm appeared only when cold and vanished after warming.
