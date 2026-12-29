---
title: "Have a problem getting the K2 contactor to pull in. K2 only flickers but doesn't"
domain: "automation"
tags:
  - "getting"
  - "k2"
  - "contactor"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7204"
summary_plain: "Have a problem getting the K2 contactor to pull in."
trigger: "ABB S4C+ K2 contactor flickers, contactor conflict 370071, coil voltage low, AF26Z kit mismatch"
verify: "Fit the correct contactor aux kit, remove the 370→284 jumper, cold start: K2 pulls in solidly, no contactor conflict, jog and AUTO available. 来源…"
provenance:
  issue: "#7204"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Have a problem getting the K2 contactor to pull in. K2 only flickers but doesn't pull in. Contactor conflict error. Everything has been replaced. Can jump wire 370 around to wire 284 (bypass board transistors) and it pulls in and robot jogs. Idle: 18V to chassis on wire 284; holding deadman only drops to 4V. Coil 3V idle / 7V holding deadman.

## Root Cause

K2 coil never gets a proper 24VDC pull-in from the run chain; final finding was bad contacts / wrong contact kit. ABB AF26Z-30-00-21 does not work for S4C+ K1/K2; those need the original 4-pole aux contact block (1-NC + 3-NO) as on CA5-31M style.

## Fix

Fit correct 4-pole aux contact block for S4C+ K1/K2 (AF26Z-30-00-21 does not work)

## Verification

Fit the correct contactor aux kit, remove the 370→284 jumper, cold start: K2 pulls in solidly, no contactor conflict, jog and AUTO available.

来源: https://www.robot-forum.com/robotforum/thread/56156-contactor-conflict-370071/
去重: misakanet_search "ABB contactor conflict 370071 K2 flickers S4C+ IRC5" no_match

Correct 4-pole contact kit fitted, jumper removed: K2 pulls in, no 370071, robot jogs
