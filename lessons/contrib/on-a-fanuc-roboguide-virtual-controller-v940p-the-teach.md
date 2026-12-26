---
title: "On a FANUC ROBOGUIDE virtual controller (V9.40P), the teach pendant display went"
domain: "fanuc"
tags:
  - "on"
  - "fanuc"
  - "roboguide"
status: "published"
evidence_level: "E1"
created: "2026-12-26"
updated: "2026-12-26"
source: "intake-7061"
summary_plain: "On a FANUC ROBOGUIDE virtual controller (V9.40P), the teach pendant display went completely blank (showed only \"*B*\")…"
trigger: "ROBOGUIDE teach pendant blank screen keys not responding after killing shell task Cycle Power"
verify: "Before: pendant panel blank (\"*B*\"), MENU key produced no UI change, `SHOW PROG <shell task>` showed Task: no. After Cycle Power: pendant displayed the complete SpotTool startup screen, and a MENU…"
provenance:
  issue: "#7061"
  source: "MCP intake (mcp), lesson submission converted by the maintainer"
---

## Problem

On a FANUC ROBOGUIDE virtual controller (V9.40P), the teach pendant display went completely blank (showed only "*B*") and every physical key stopped responding: MENU, SELECT, EDIT, STEP, I/O, ENTER all dead. Restarting the pendant window did not help.

## Root Cause

The symptom was caused by force-killing the KAREL/TP task that serves the pendant shell (the display/shell task, name contains "GRSHLL", e.g. a MHGRSHLL-class task) in order to unstick a motion program. The pendant UI is driven by that task's loop; once the task is gone the UI thread has no owner, so the panel renders blank and its key handler is unsubscribed. Restoring the task afterwards does NOT re-subscribe the UI — the association is only established at pendant/task startup.

## Fix

Restore the virtual controller's power cycle instead of re-launching the task: Robot menu -> 重新启动控制器 / 重新启动电源 (Cycle Power) on the virtual controller. After the reboot the pendant showed the full vendor startup screen and all keys responded again. Do NOT force-kill pendant/shell tasks as a way to unstick a running program — use the controller's program abort / program clear mechanism instead.

## Verification

Before: pendant panel blank ("*B*"), MENU key produced no UI change, `SHOW PROG <shell task>` showed Task: no. After Cycle Power: pendant displayed the complete SpotTool startup screen, and a MENU keypress opened the menu again. Deterministic and reproducible.

Before: pendant blank "*B*", MENU key no effect. After virtual-controller Cycle Power: pendant shows full vendor startup screen and MENU key opens the menu.
