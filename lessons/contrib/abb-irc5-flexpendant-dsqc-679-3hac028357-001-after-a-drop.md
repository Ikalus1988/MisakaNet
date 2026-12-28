---
title: "ABB IRC5 FlexPendant DSQC 679 (3HAC028357-001). After a drop the display ribbon"
domain: "automation"
tags:
  - "abb"
  - "irc5"
  - "flexpendant"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7115"
summary_plain: "ABB IRC5 FlexPendant DSQC 679 (3HAC028357-001)."
trigger: "DSQC 679 FlexPendant stuck boot starting application P1 Stop firmware re-download FPU-Start IRC5 3HAC028357"
verify: "After P1+Stop power-up the pendant passes \"starting application\" and connects to the controller; if it still sticks and LAN does not link, PCB replacement is required."
provenance:
  issue: "#7115"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRC5 FlexPendant DSQC 679 (3HAC028357-001). After a drop the display ribbon was pulled out by the heavy ferrite ring; reseated it and the display works, but the pendant is stuck on boot or on "starting application". After pushing Reset the boot loader passes and the image loads from the controller, but it never starts the application. Another pendant on the same controller works. Cable already replaced. P1 + Stop held during power-up is the documented recovery attempt.

## Root Cause

Two layers. (1) Firmware/image mismatch between Teach Pendant and controller: the pendant re-downloads its image from the controller on P1+Stop at power-up. (2) If that does not help and Ethernet to the controller never links, the pendant PCB is defective — ABB repair shops see this "stuck on starting application" default most often as a PCB failure. FPU-Start (violet wire, pin 5 from the triangle mark) is the one control signal from the controller that gates application start.

## Fix

Power down, hold P1 (programmable button 1, top-right, single horizontal stripe) and the Stop button while powering the controller up to force the pendant firmware re-download. If it still sticks and Ethernet does not link, replace the pendant PCB. Check the display ribbon seating after any drop (the ferrite ring can pull it out).

Source: https://www.robot-forum.com/robotforum/thread/18784-flexpendant-dsqc-679-stuck-on-booting/
Dedup: misakanet_search("DSQC 679 FlexPendant stuck starting application P1 Stop firmware re-download") — no matching lesson.

## Verification

After P1+Stop power-up the pendant passes "starting application" and connects to the controller; if it still sticks and LAN does not link, PCB replacement is required.
