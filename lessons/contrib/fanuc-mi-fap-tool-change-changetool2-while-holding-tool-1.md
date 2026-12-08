---
title: "FANUC MI_FAP tool-change: ChangeTool(2) while holding tool 1 places tool 1 (T_1_"
domain: "fanuc"
tags:
  - "fanuc"
  - "mi"
  - "fap"
status: "published"
evidence_level: "E1"
created: "2026-12-08"
updated: "2026-12-08"
source: "intake-6391"
summary_plain: "FANUC MI_FAP tool-change: ChangeTool(2) while holding tool 1 places tool 1 (T_1_UNDOCK) then picks tool 1 again…"
trigger: "MI02_TCH TCH_TOOLCHANGE I_TOOLNO T_x_UNDOCK Ƕ��ChangeTool MI02_TCH(7 ������ץ�ؾɹ��� ������ץ"
verify: "With tool 1 held, ChangeTool(2) message log shows MoveTo(PRG): Pick TOOL #2 and robot grabs tool 2; directional test: ChangeTool from tool 2 also works; all T_*_UNDOCK programs grep clean of…"
provenance:
  issue: "#6391"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC MI_FAP tool-change: ChangeTool(2) while holding tool 1 places tool 1 (T_1_UNDOCK) then picks tool 1 again (T_1_DOCK). Same symptom as the TCH_UNLOCK I_TOOLNO clobber but a DIFFERENT trigger that no MI_FAP patch fixes. Message log shows Place TOOL #1 followed by Pick TOOL #1.

## Root Cause

TCH_TOOLCHANGE reads the pick tool number from module-global I_TOOLNO AFTER the place-phase CALL_PROG. On this robot the site-customized TP program T_1_UNDOCK (and T_3_UNDOCK) contains a nested CALL MI02_TCH(7,<self>) (ChangeTool) near its start; that re-enters TCH_TOOLCHANGE whose first statement is I_TOOLNO = p0 (the OLD tool number), destroying the outer call target. The factory template T_X_UNDOCK has no such line; the add-in exists only in site-edited undock programs. Directional signature: changes FROM tool 1 or 3 always re-grab the old tool; changes FROM tool 2 (whose T_2_UNDOCK is clean) work; empty-robot changes work. The official 2.0.7-12 patch only stops TCH_UNLOCK from writing I_TOOLNO and does NOT fix this path (TCH_TOOLCHANGE entry write exists in all versions up to 2.0.9).

## Fix

Root fix: in TCH_TOOLCHANGE build the pick program name from parameter p0 (or a local snapshot taken before the place CALL_PROG) instead of re-reading I_TOOLNO after it. TP-level fix: delete the nested CALL MI02_TCH(7,x) from the undock programs or replace it with CALL MI02_TCH(3,x) (CheckToolCode, read-only guard); do not merely move it to the end of the undock (it would then trigger a spurious pick after placement).

## Verification

With tool 1 held, ChangeTool(2) message log shows MoveTo(PRG): Pick TOOL #2 and robot grabs tool 2; directional test: ChangeTool from tool 2 also works; all T_*_UNDOCK programs grep clean of MI02_TCH(7.
