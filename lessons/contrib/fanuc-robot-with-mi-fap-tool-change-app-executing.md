---
title: "FANUC robot with MI_FAP tool-change app: executing ChangeTool (CALL MI02_TCH(7,n"
domain: "fanuc"
tags:
  - "fanuc"
  - "robot"
  - "mi"
status: "published"
evidence_level: "E1"
created: "2026-12-07"
updated: "2026-12-07"
source: "intake-6389"
summary_plain: "FANUC robot with MI_FAP tool-change app: executing ChangeTool (CALL MI02_TCH(7,n)) while holding tool 1 places tool 1…"
trigger: "MI02_TCH ChangeTool TCH_TOOLCHANGE I_TOOLNO Pick TOOL Place TOOL T_1_DOCK ������ץ��"
verify: "After fix, message log shows MoveTo(PRG): Pick TOOL #<target> (not #<old>) and tool code GI on robot matches target after change; empty-robot and holding-robot changes both pick the requested tool."
provenance:
  issue: "#6389"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC robot with MI_FAP tool-change app: executing ChangeTool (CALL MI02_TCH(7,n)) while holding tool 1 places tool 1 back (T_m_UNDOCK) but then picks tool 1 again (T_1_DOCK) instead of tool 2. Message history shows MoveTo(PRG): Place TOOL #1 followed by MoveTo(PRG): Pick TOOL #1.

## Root Cause

MI02_TCH_ROUT.TCH_TOOLCHANGE stores the target tool number in module-global I_TOOLNO, then builds the pick program name from I_TOOLNO re-read AFTER the place-phase CALL_PROG(T_<cur>_UNDOCK). The nested TP program calls MI02_TCH(5,<cur>) which dispatches to TCH_UNLOCK(<cur>), and TCH_UNLOCK writes I_TOOLNO = p0 (its tool arg, reused by its CONDITION/AUTO_LOCK handler). The global now holds the OLD tool number so PROG_NAME becomes T_<old>_DOCK and the robot re-grabs the tool it just put down. Same pattern in MI_FAP v2.0.2-13 and v2.0.9. Only occurs when robot already holds a tool (empty-robot change works because the place phase is skipped).

## Fix

In TCH_TOOLCHANGE build the pick program name from the routine parameter p0, or snapshot the target into a local BEFORE CALL_PROG of the place phase, instead of re-reading the shared global after the call. Workaround without KAREL source: replace the ChangeTool call with explicit TP sequence CALL T_<cur>_UNDOCK then CALL T_<target>_DOCK.

## Verification

After fix, message log shows MoveTo(PRG): Pick TOOL #<target> (not #<old>) and tool code GI on robot matches target after change; empty-robot and holding-robot changes both pick the requested tool.
