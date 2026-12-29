---
title: "Old Kuka KR3 DSE initialisation error, DSE 1 Does not start. Two old orange KR3"
domain: "automation"
tags:
  - "old"
  - "kuka"
  - "kr3"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7316"
summary_plain: "Old Kuka KR3 DSE initialisation error, DSE 1 Does not start."
trigger: "KUKA KR3 DSE_IO_DRV 6503 55 101 310 safety circuit drives not ready Harting connector"
verify: "After reseating/repairing the Harting connector, robot boots with no DSE 6503/55/101/310 alarms and drives enable/move in T1."
provenance:
  issue: "#7316"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Old Kuka KR3 DSE initialisation error, DSE 1 Does not start. Two old orange KR3 robots moved to a new cell (cables removed/labeled). After move one robot boots but reports: 6503 configuration fault for IO-driver DSE_IO_DRV, 55 DSE initialisation, 101 DSE 1 does not start, 310 Safety circuit for drives not ready. Robot will not move; the other robot works fine.

## Root Cause

A Harting connector had a bent pin and was not making connection after the cell move. Physical connector damage, not a software/config fault.

## Fix

Bent the pin back carefully; robot booted normally and all is well. Old Harting connectors are fragile with age — inspect pins after any cable rework.

Source: https://www.robot-forum.com/robotforum/thread/56121-old-kuka-kr3-dse-initialisation-error-dse-1-does-not-start/ (robot-forum.com public). Dedup: searched 'KUKA KR3 DSE_IO_DRV 6503 Harting' — no match.

## Verification

After reseating/repairing the Harting connector, robot boots with no DSE 6503/55/101/310 alarms and drives enable/move in T1.
