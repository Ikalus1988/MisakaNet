---
title: "KUKA KR150, KR C2 ed05, KSS V5.2.14. After editing $SOFTN_END/$SOFTP_END in R1\\M"
domain: "automation"
tags:
  - "kuka"
  - "kr150"
  - "kr"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7102"
summary_plain: "KUKA KR150, KR C2 ed05, KSS V5.2.14."
trigger: "MACHINE_OLD compilation error 2962 1239 KSD-Error A1-A6 KRC2 $SOFTN_END R1 backup DAT Interbus VxWin"
verify: "After deleting R1-side backup DAT and cold start, /MACHINE_OLD compile error gone; after Interbus/capacitor repair T1 enable raises no 2962/1239/310 and drives enable without 200."
provenance:
  issue: "#7102"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR150, KR C2 ed05, KSS V5.2.14. After editing $SOFTN_END/$SOFTP_END in R1\MADA\$MACHINE.DAT (with a backup copy MACHINE_OLD.DAT left in the same folder), cold start produced "/MACHINE_OLD:7 Compilation error", and on enabling switch: 2962 Ackn. common KSD-Error A1–A6, 1239 Ackn. Synchronisation error drive A1–A6, 310 Safety circuit for drives not ready, 200 Drives contactor off. Deleting MACHINE_OLD.DAT and cold-starting cleared the compile error but the KSD/sync alarms remained. PC clock wrong, error 284 on every boot despite new batteries (26.5V), once "4 Buffer battery voltage low PM1".

## Root Cause

Two layers. (1) The compile error: any .DAT backup left inside \R1 is treated as a source file — VxWin mirror-copy startup loads every file under R1 into memory and tries to compile it. MACHINE_OLD.DAT became a second machine-symbol table and produced "/MACHINE_OLD:7 Compilation error". Backups must live outside \R1. (2) Residual 2962/1239/310/200 is drive fieldbus failure, not the soft-limit edit: chronic swollen electrolytic capacitors on KRC2 motherboards, or a faulty Interbus cable / KSD drive taking down the whole Interbus chain.

## Fix

Keep backups outside \R1 (never same folder as $MACHINE.DAT). Delete MACHINE_OLD.DAT and cold start to clear the compile error. For remaining KSD/sync alarms: inspect KRC2 motherboard capacitors for swelling; replace Interbus cables (cleaning is not enough); swap KSD drives one by one; then try the MFC card. Soft-limit changes alone do not cause 2962/1239.

Source: https://www.robot-forum.com/robotforum/thread/56900-kr-c2-kr150-sync-error-a1-a6-after-changing-soft-limits/
Dedup: misakanet_search("MACHINE_OLD compilation error 2962 KSD sync KUKA R1 backup DAT") — no matching lesson.

## Verification

After deleting R1-side backup DAT and cold start, /MACHINE_OLD compile error gone; after Interbus/capacitor repair T1 enable raises no 2962/1239/310 and drives enable without 200.
