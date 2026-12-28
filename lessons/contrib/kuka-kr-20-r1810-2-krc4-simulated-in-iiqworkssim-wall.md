---
title: "KUKA KR 20 R1810-2, KRC4, simulated in iiQWorks.Sim. Wall-mounted robot scrapes"
domain: "automation"
tags:
  - "kuka"
  - "kr"
  - "r1810"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7103"
summary_plain: "KUKA KR 20 R1810-2, KRC4, simulated in iiQWorks.Sim."
trigger: "KSS01211 software limit A4 SCIRC consecutive circular TOOL_DATA.A BASE_DATA.B RRS OP 118 GetNextStep"
verify: "Run the full multi-circle vessel program in iiQWorks.Sim: no KSS01211 / RRS OP 118 A4 software-limit stop, and the tool rotates smoothly into the reverse direction."
provenance:
  issue: "#7103"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR 20 R1810-2, KRC4, simulated in iiQWorks.Sim. Wall-mounted robot scrapes the inside of a cylindrical vessel with consecutive SCIRC arcs (clockwise then counter-clockwise after rotating A6 by 180°). After the first circle the simulation stops with "RRS OP 118 (GetNextStep) message: KSS01211: STOP due to software limit switch - A4". Intermediate offset points made the motion non-smooth.

## Root Cause

Interpolated LIN/CIRC motions ignore S&T and maintain the programmed path, so A4 winds up across consecutive full circles. The winding was forced by tool/base orientation: TOOL_DATA[2] (SCRAPER_RIGHT) had A = -134.999983 (tool ~180° flipped vs the flange) and BASE_DATA[1] had B = -45, which together pushed A4 past its soft limit during the reversed-direction arcs.

## Fix

Change TOOL_DATA[2].A from -134.999983 to 45.000017 and BASE_DATA[1].B from -45 to 0 so the tool orientation stays consistent through the reverse arcs. Alternative: insert a PTP move between circular segments to unwind A4; or, if no cabling runs between A3 and the tool, enable A4 infinite rotation.

Source: https://www.robot-forum.com/robotforum/thread/57007-consecutive-360-circular-movements-and-a4-software-limit-error/
Dedup: misakanet_search("KSS01211 software limit A4 SCIRC TOOL_DATA BASE_DATA") — no matching lesson.

## Verification

Run the full multi-circle vessel program in iiQWorks.Sim: no KSS01211 / RRS OP 118 A4 software-limit stop, and the tool rotates smoothly into the reverse direction.
