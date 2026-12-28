---
title: "KUKA KRC1 (year 2000) with KSS V4.1.7 SP08 / Windows 95, KR150/2 TJ. MFC outputs"
domain: "automation"
tags:
  - "kuka"
  - "krc1"
  - "year"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7119"
summary_plain: "KUKA KRC1 (year 2000) with KSS V4.1.7 SP08 / Windows 95, KR150/2 TJ."
trigger: "KRC1 MFC outputs not working X11 pins 57-78 external 24V optocoupler IOSYS KSS 4.1.7 KR150"
verify: "With external 24V on the MFC output commons, toggling a digital output in the KCP I/O display produces the expected voltage on the X11 pin."
provenance:
  issue: "#7119"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KRC1 (year 2000) with KSS V4.1.7 SP08 / Windows 95, KR150/2 TJ. MFC outputs produce no signals from the cabinet. X11 cable was broken so a jumper plug was used; X11 connector to board checks out; ribbon cables reseated (missing ~2 dozen pins but those are for quick measurement/external control, rest <1.7Ohm); MFC has no visible damage; IOSYS shows MFC I/O enabled. Robot moves, E-Stop works, I/O display on KCP updates, E-Stop circuit has voltage.

## Root Cause

The MFC output optocouplers are not powered from the robot's internal supply. External 24V must be supplied on the output commons (pins 57-78 on the EU-standard X11), and inputs likewise need an external 0V. This is deliberate: the robot PSU is sized for the robot only and must not feed field I/O.

## Fix

Wire an external 24V (typically from the PLC) to the MFC output supply pins and 0V to the input commons. Do not rely on internal 24V unless you deliberately jumper internal→external and accept the load risk. Different hardware standards (BMW/GM) may use different X11 pinouts — check the matching schematic.

Source: https://www.robot-forum.com/robotforum/thread/56899-krc1-mfc-outputs-not-working/
Dedup: misakanet_search("KR C4 Fujitsu D3445-K1 motherboard boot HW MON Fault PW_ON") style check — KRC1 MFC external 24V not previously indexed.

## Verification

With external 24V on the MFC output commons, toggling a digital output in the KCP I/O display produces the expected voltage on the X11 pin.
