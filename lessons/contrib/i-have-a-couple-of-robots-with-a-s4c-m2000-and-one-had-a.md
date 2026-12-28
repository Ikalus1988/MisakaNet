---
title: "I have a couple of robots with a S4c+ M2000 and one had a problem with the disk"
domain: "automation"
tags:
  - "couple"
  - "of"
  - "robots"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7222"
summary_plain: "I have a couple of robots with a S4c+ M2000 and one had a problem with the disk and I try to clone a Flash drive from…"
trigger: "ABB S4C+ M2000 64MB flash disk clone both disks no boot; pendant counting; red CPU LED; Macrium Reflect"
verify: "After RobInstall reinstall (or complete flash restore), S4C+ M2000 boots past the counting screen without red CPU LED lock. 来源…"
provenance:
  issue: "#7222"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

I have a couple of robots with a S4c+ M2000 and one had a problem with the disk and I try to clone a Flash drive from another to resolve it. After I cloned, the original disk and the clone disk don't boot the robot. Now I have the two robots that don't boot. I can read the files in the PC but the robot can't boot. The teach pendant shows counting numbers. After connecting the flash disk to a Windows 7 PC to perform a backup with Macrium Reflect the robot is on the waiting screen and the red CPU LED fixed.

## Root Cause

Cloning the S4C+ M2000 64MB flash disk left a corrupt/incomplete system on both the original and the clone (2-3 files missing / not transferred as the robot expects). Byte-level PC clone is not a valid ABB system restore.

## Fix

Find the missing system files or take a known-good full flash copy; at startup delete system and reinstall with RobInstall. For future, use ABB backup/restore (or verified image procedure), not Macrium sector clone alone.

## Verification

After RobInstall reinstall (or complete flash restore), S4C+ M2000 boots past the counting screen without red CPU LED lock.

来源: https://www.robot-forum.com/robotforum/thread/38039-abb-s4c-m2000-flash-disk-64mb-don-t-work-after-clone-the-original-and-the-clone/
去重: misakanet_search earlier only unrelated FAQ; no S4C+ flash-clone lesson

RobInstall reinstall: controller boots past counting, no red CPU LED lock
