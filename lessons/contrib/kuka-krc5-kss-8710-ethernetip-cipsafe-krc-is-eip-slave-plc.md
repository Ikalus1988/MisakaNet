---
title: "KUKA KRC5, KSS 8.7.10, Ethernet/IP + CIPSafe (KRC is EIP slave, PLC owns the cor"
domain: "automation"
tags:
  - "kuka"
  - "krc5"
  - "kss"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7104"
summary_plain: "KUKA KRC5, KSS 8.7.10, Ethernet/IP + CIPSafe (KRC is EIP slave, PLC owns the correct EDS)."
trigger: "WAIT FOR $IN stuck SmartPad I/O stale PLC True Ethernet/IP CIPSafe KSS 8.7 KRC5 $PRO_START wake heartbeat RPI"
verify: "Strip-chart the PLC output and watch SmartPad $IN for several hundred cycles: $IN must track the PLC with no WAIT FOR hang and no need to pulse $PRO_START or change mode."
provenance:
  issue: "#7104"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KRC5, KSS 8.7.10, Ethernet/IP + CIPSafe (KRC is EIP slave, PLC owns the correct EDS). Only TPs: Conveyor Tracking, Gripper/Spot Tech, Load Data Determination. On two identical robots, every ~20 cycles the program sticks at WAIT FOR $IN. SmartPad I/O display shows that $IN as False while the PLC shows the same signal True. No KSS errors; EIP diagnostic shows 0 lost packets. Pulsing $PRO_START or flipping $EXT to $T1 makes the SmartPad I/O display suddenly match the PLC again. Affected signals are used every cycle (Gripper Open feedback). WorkVisual mapping is a plain range of $IN/$OUT to EIP, no double-use or flickering found in PLC logic.

## Root Cause

Stale EIP / $IN system-array refresh (driver-level stall), not a lost packet or PLC logic race. A manual PLC pulse or mode change "wakes up" the KRC I/O path. Related contributors in the field: heavy network load (many robots + CIP Motion on one switch), and COS vs cyclic polling / RPI sizing on the EIP connection.

## Fix

Workaround that held: add a heartbeat bit between PLC and KRC that toggles every cycle so the I/O path is continuously exercised. Network-side: increase RPI of multiple devices and reduce CIP Motion servo coarse update rate to relieve switch/PLC load. Escalate to KUKA Support — the mismatch should not happen.

Source: https://www.robot-forum.com/robotforum/thread/56916-kss-8-7-i-o-not-refreshing-without-being-prodded/
Dedup: misakanet_search("KSS 8.7 I/O not refreshing $IN Ethernet/IP heartbeat WAIT FOR") returned no_match.

## Verification

Strip-chart the PLC output and watch SmartPad $IN for several hundred cycles: $IN must track the PLC with no WAIT FOR hang and no need to pulse $PRO_START or change mode.
