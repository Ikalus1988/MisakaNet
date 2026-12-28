---
title: "FANUC R-J3 Control panel + Robot S430iF (six motors, RM1/RM2/RP1 cables): every"
domain: "fanuc"
tags:
  - "fanuc"
  - "j3"
  - "control"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7101"
summary_plain: "FANUC R-J3 Control panel + Robot S430iF (six motors, RM1/RM2/RP1 cables): every morning during cold start the…"
trigger: "SRVO-018 brake abnormal cold start heat panel R-J3 A16B-2100-020 CN6 electrolytic capacitor temperature"
verify: "Cold-soak cabinet overnight then power up: SRVO-018 must not appear and robot enables on first try without heating the panel."
provenance:
  issue: "#7101"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC R-J3 Control panel + Robot S430iF (six motors, RM1/RM2/RP1 cables): every morning during cold start the controller gives servo 018 (Brake Abnormal). After heating the panel for a few minutes it then runs the whole day without issue. Servo amplifier is two cards: bottom A20B-2002-071/R, top A16B-2100-020. Removing the brake wire connector from the top PCB before running still produced the same alarm, so the fault is on one of those two cards.

## Root Cause

Temperature-dependent failure of a weak electrolytic capacitor on the amplifier top board (A16B-2100-0200) in the brake circuit — the small electrolytic capacitor just to the bottom left of the CN6 Brake connector. When cold its capacitance/ESR is out of spec so the brake circuit raises SRVO-018; after the cabinet warms up the part returns into tolerance and the alarm disappears for the rest of the day. Board-level component ageing, not a brake coil or parameter problem.

## Fix

Replace that electrolytic capacitor near CN6 on A16B-2100-020 (or swap a known-good top card). Multilayer PCB rework must be done by someone with the right equipment/experience. Buying a used replacement card is the cheaper alternative.

Source: https://www.robot-forum.com/robotforum/thread/56758-fanuc-r-j3-controller-having-servo-018-alarm-while-cold-start-in-the-morning/
Dedup: misakanet_search("SRVO-018 cold start R-J3 brake abnormal capacitor") returned only an unrelated ROBOGUIDE cold-start FAQ; no existing lesson on R-J3 brake capacitor.

## Verification

Cold-soak cabinet overnight then power up: SRVO-018 must not appear and robot enables on first try without heating the panel.
