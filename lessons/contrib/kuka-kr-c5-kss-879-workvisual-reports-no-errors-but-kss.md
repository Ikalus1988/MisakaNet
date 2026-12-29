---
title: "KUKA KR C5 KSS 8.7.9: WorkVisual reports no errors but KSS shows \"Illegal or unk"
domain: "automation"
tags:
  - "kuka"
  - "kr"
  - "c5"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7323"
summary_plain: "KUKA KR C5 KSS 8.7.9: WorkVisual reports no errors but KSS shows \"Illegal or unknown block\" for DAT declarations like…"
trigger: "KUKA KRL Illegal or unknown block DECL GLOBAL DEFDAT STRUC initialized instance KSS compile"
verify: "After converting GLOBAL to DECL GLOBAL inside DEFDAT PUBLIC, KSS compiles the DAT without 'Illegal or unknown block' and the gripper function runs."
provenance:
  issue: "#7323"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR C5 KSS 8.7.9: WorkVisual reports no errors but KSS shows "Illegal or unknown block" for DAT declarations like:
GLOBAL gripperIO Gripper1 = {inputHP 226, inputWP 225, ...}
with ENUM/STRUC gripperIO defined above.

## Root Cause

In KRL DAT files, initialized structure instances must be declared as DECL GLOBAL (not bare GLOBAL), and the file must be a DEFDAT <name> PUBLIC block. Bare GLOBAL on an initialized STRUC is rejected by the KSS compiler even when WV parses it.

## Fix

Rewrite as DECL GLOBAL gripperIO Gripper1 = {...} inside DEFDAT GRIPPERDATA PUBLIC. Thread Resolved after the change.

Source: https://www.robot-forum.com/robotforum/thread/56021-gripper-function-error-illegal-or-unknown-block/ (robot-forum.com public). Dedup: searched 'KUKA KRL Illegal unknown block DECL GLOBAL DAT' — no match.

## Verification

After converting GLOBAL to DECL GLOBAL inside DEFDAT PUBLIC, KSS compiles the DAT without 'Illegal or unknown block' and the gripper function runs.
