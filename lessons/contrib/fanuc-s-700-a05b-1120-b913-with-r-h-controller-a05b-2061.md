---
title: "Fanuc S-700 (A05B-1120-B913) with R-H controller (A05B-2061-B001), CMOS board A1"
domain: "fanuc"
tags:
  - "fanuc"
  - "a05b"
  - "b913"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7317"
summary_plain: "Fanuc S-700 (A05B-1120-B913) with R-H controller (A05B-2061-B001), CMOS board A16B-1211-0860/05A, FW 2.22PA."
trigger: "FANUC S-700 R-H 109 Parity error 38 Storage device 4020 Velocity ready OCF fuse F14 CMOS RAM 100VAC"
verify: "After fixes: ALM stays off at power-up, BMON SYSTEM shows no 109/38, and robot jogs with no 4020 OCF on FAULT RESET."
provenance:
  issue: "#7317"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Fanuc S-700 (A05B-1120-B913) with R-H controller (A05B-2061-B001), CMOS board A16B-1211-0860/05A, FW 2.22PA. After relocation (M1/M2 cables cut, batteries dead since 2004): (1) Control-power ON immediately trips ALM contactor; fuses F1/F2/F3 and T4 OK. (2) After power restored, BMON INIT CM0 succeeds but SYSTEM reports "109 Parity error" then "38 Storage device must be initialized". (3) After KAREL software loaded, alarm "4020 Velocity ready is OFF OCF" cannot be reset via FAULT RESET.

## Root Cause

1) Power source unit fuse F14 (2.0A) blown + shorted +24E power cord → ALM trip. 2) CMOS RAM module failed → parity/init errors in BMON. 3) 100VAC not reaching servo amplifiers from Power Input Unit → 4020 OCF.

## Fix

Replace F14 and repair +24E short; replace CMOS RAM module and load KAREL from floppies; restore 100VAC to servos (T1 terminal positions 3-4). Robot then jogs normally.

Source: https://www.robot-forum.com/robotforum/thread/24638-fanuc-s-700-with-r-h-controller/ (robot-forum.com public). Dedup: searched FANUC S-700 R-H 4020 OCF 100VAC F14 — no matching hardware lesson (only RoboGuide FAQs).

## Verification

After fixes: ALM stays off at power-up, BMON SYSTEM shows no 109/38, and robot jogs with no 4020 OCF on FAULT RESET.
