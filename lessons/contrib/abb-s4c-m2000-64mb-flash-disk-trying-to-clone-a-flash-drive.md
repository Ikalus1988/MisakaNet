---
title: "ABB S4c+ M2000, 64MB FLASH disk. Trying to clone a flash drive from one robot to"
domain: "automation"
tags:
  - "abb"
  - "s4c"
  - "m2000"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7111"
summary_plain: "ABB S4c+ M2000, 64MB FLASH disk."
trigger: "S4C+ M2000 flash disk clone BOOTROM.SYS VxWorks VxLD bootrom HyperTerminal Macrium System Volume Information 64MB"
verify: "A raw bit-for-bit copy of a known-good flash (never mounted in Windows) boots the S4C+ M2000: pendant passes the counting screen, HDD LED on, red CPU LED off."
provenance:
  issue: "#7111"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB S4c+ M2000, 64MB FLASH disk. Trying to clone a flash drive from one robot to fix another. After cloning, BOTH the original disk and the clone fail to boot the robot: teach pendant shows counting numbers forever, red CPU LED fixed, HDD LED off, RS232/HyperTerminal shows only the American board banner. Files are readable on a Windows PC. After connecting the flash to Windows 7 to image with Macrium Reflect the robot stays on the waiting screen. Multiple robots ended up stopped after the original was mounted in Windows.

## Root Cause

The S4C+ M2000 boot path is VxWorks low-level: a VxLD loader on the boot sector runs before any file system, then loads BOOTROM.SYS which must be the FIRST file on the partition and stored contiguously. Two failure modes: (1) sector-level clone tools that skip the hidden boot/image partition, or that relocate files, produce a non-bootable image; (2) merely mounting the original flash in Windows creates 'System Volume Information' and may write/delete test data, reordering or displacing BOOTROM.SYS so the robot no longer recognises the disk as bootable.

## Fix

Do NOT mount S4C+ flash disks in Windows. Use a raw bit-for-bit copy (HDD Raw Copy Tool / Clonezilla) on a native-IDE old PC or Linux/DOS. If the image is already corrupt, use the S4C+ HyperTerminal Initialization manual on the MC Console port (9600 baud) to delete the corrupt image, or get a replacement flash from ABB with the boot partition/files preloaded. Check sector errors during startup over HyperTerminal.

Source: https://www.robot-forum.com/robotforum/thread/38039-abb-s4c-m2000-flash-disk-64mb-don-t-work-after-clone-the-original-and-the-clone/
Dedup: misakanet_search("S4C+ M2000 flash disk clone BOOTROM.SYS VxWorks boot") — no matching lesson.

## Verification

A raw bit-for-bit copy of a known-good flash (never mounted in Windows) boots the S4C+ M2000: pendant passes the counting screen, HDD LED on, red CPU LED off.
