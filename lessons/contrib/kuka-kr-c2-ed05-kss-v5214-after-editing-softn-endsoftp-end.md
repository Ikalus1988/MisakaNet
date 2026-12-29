---
title: "KUKA KR C2 ed05, KSS V5.2.14. After editing $SOFTN_END/$SOFTP_END in R1\\MADA\\$MA"
domain: "automation"
tags:
  - "kuka"
  - "kr"
  - "c2"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7093"
summary_plain: "KUKA KR C2 ed05, KSS V5.2.14."
trigger: "KRC2 KSS MACHINE_OLD compilation error .DAT backup inside R1 MADA cold start 2962"
verify: "Move/delete the backup .DAT from R1\\MADA and cold start: KSL no longer shows /MACHINE_OLD:7 compilation error."
provenance:
  issue: "#7093"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR C2 ed05, KSS V5.2.14. After editing $SOFTN_END/$SOFTP_END in R1\MADA\$MACHINE.DAT (backup saved as MACHINE_OLD.DAT in the same folder), the next cold start shows "/MACHINE_OLD:7 Compilation error" in KSL. Pressing the enabling switch then raises 2962 KSD error A1-A6, 1239 synchronisation error drives A1-A6, 310 safety circuit for drives not ready, 200 drives contactor off.

## Root Cause

On KRC2 the \R1 tree is a mirror of the VxWin filesystem: every file in it is copied into memory and compiled at boot. A backup .DAT left inside R1\MADA is therefore compiled like real machine data - its numbering breaks the compile (/MACHINE_OLD:7). Backups must never live under \R1. (Drive errors that outlive deleting the backup are a separate chronic KRC2 topic in the same thread: swollen motherboard capacitors / Interbus cables.)

## Fix

Move all backups outside the \R1 tree (rename to .BAK or store on USB/another path). Remove the stray .DAT from R1\MADA, cold start.

Source: https://www.robot-forum.com/robotforum/thread/56900-kr-c2-kr150-sync-error-a1-a6-after-changing-soft-limits/
Dedupe: misakanet_search("KRC2 MACHINE_OLD compilation error MADA backup .DAT startup") -> only unrelated macOS FAQ hits; no KRC2 MADA lesson.

## Verification

Move/delete the backup .DAT from R1\MADA and cold start: KSL no longer shows /MACHINE_OLD:7 compilation error.
