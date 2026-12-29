---
title: "FANUC R-J2 robot throws SRVO-073 CMAL alarm on axis J2 during operation (not at"
domain: "fanuc"
tags:
  - "fanuc"
  - "j2"
  - "robot"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7325"
summary_plain: "FANUC R-J2 robot throws SRVO-073 CMAL alarm on axis J2 during operation (not at startup)."
trigger: "FANUC SRVO-073 CMAL pulse coder RES_PCA MASTER_CAL R-J2 J2 axis mastering loss"
verify: "After RES_PCA and single-axis mastering of J2, robot runs with no SRVO-073 recurrence and no forced re-calibration at next power-up."
provenance:
  issue: "#7325"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC R-J2 robot throws SRVO-073 CMAL alarm on axis J2 during operation (not at startup). Cold start does not clear it. After RES_PCA (PulseCoder Alarm reset) the alarm clears but the robot demands calibration/zero-mastering, even though the encoder cable was never removed and no SRVO-050 appears.

## Root Cause

SRVO-073 CMAL = PulseCoder fault or noise-induced malfunction (manual cause). The CMAL alarm itself is what forces the mastering loss, not RES_PCA. Community checklist: ribbon cables seated at Main CPU board and E-Stop board, JRF3/JRF4 ground wires, base ground wires, RP1 connector/cable integrity, J2 PulseCoder cable/connector cleanliness.

## Fix

MENU>SYSTEM>MASTER_CAL → F3 RES_PCA → F4 Yes to clear PulseCoder alarms; single-axis master J2 only (not whole robot); set $DMR_GRP.$MASTER_DONE=TRUE if reloading an image with different position. If CMAL recurs: improve shielding / replace PulseCoder then master.

Source: https://www.robot-forum.com/robotforum/thread/33126-srvo-073/ (robot-forum.com public). Dedup: searched 'FANUC SRVO-073 CMAL RES_PCA R-J2' — no match.

## Verification

After RES_PCA and single-axis mastering of J2, robot runs with no SRVO-073 recurrence and no forced re-calibration at next power-up.
