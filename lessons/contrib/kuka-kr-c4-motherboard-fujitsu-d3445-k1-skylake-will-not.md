---
title: "KUKA KR C4 motherboard Fujitsu-D3445-K1 (Skylake) will not boot from the interna"
domain: "automation"
tags:
  - "kuka"
  - "kr"
  - "c4"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7116"
summary_plain: "KUKA KR C4 motherboard Fujitsu-D3445-K1 (Skylake) will not boot from the internal PSU after a power shutdown."
trigger: "KR C4 Fujitsu D3445-K1 motherboard can't boot HW MON Fault 27V PW_ON ATX purple black KUKA BIOS password"
verify: "With a replacement KUKA D3445-K1 (or after fixing the power-on path) the board auto-starts from internal PSU into KSS without the 0.5s fan spin-and-stop."
provenance:
  issue: "#7116"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR C4 motherboard Fujitsu-D3445-K1 (Skylake) will not boot from the internal PSU after a power shutdown. 27V present at the connector. HW MON Fault red LED on; green LED near the CMOS 3V battery is OK; 3.3V LDO near the battery is OK; CMOS battery replaced. CPU cooler spins for 0.5s then stops. Robot control section itself looks fine. With an external ATX PSU the same board boots normally into BIOS/Windows. A second user reports the same board only powers on after disconnecting and reconnecting the 27V supply, and the PC never boots immediately.

## Root Cause

Faulty power-on path on the KUKA-custom Fujitsu board (internal PSU → board start). The board is a KUKA-custom variant of Fujitsu D3445: BIOS is password-protected, and the firmware carries KUKA-specific HW codes that KSS checks at startup. Flashing the consumer D3445-S BIOS from Fujitsu's site bricks the board for KSS. Default BIOS settings are lost if the CMOS battery dies.

## Fix

Do NOT flash consumer BIOS. Emergency-start the board via the PW_ON header pins (or short ATX purple + black wire) to test. Replace with a KUKA-supplied D3445-K1 if the internal power-on path is dead. There is no public KUKA-specific manual; similar consumer D3445 docs exist but the firmware is proprietary.

Source: https://www.robot-forum.com/robotforum/thread/49196-kuka-kr-c4-motherboard-can-t-boot/
Dedup: misakanet_search("KR C4 Fujitsu D3445-K1 motherboard boot HW MON Fault PW_ON") returned no_match.

## Verification

With a replacement KUKA D3445-K1 (or after fixing the power-on path) the board auto-starts from internal PSU into KSS without the 0.5s fan spin-and-stop.
