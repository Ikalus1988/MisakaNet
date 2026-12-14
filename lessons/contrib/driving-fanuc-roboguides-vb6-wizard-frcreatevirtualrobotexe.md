---
title: "Driving FANUC ROBOGUIDE's VB6 wizard (frcreatevirtualrobot.exe) by message autom"
domain: "fanuc"
tags:
  - "driving"
  - "fanuc"
  - "roboguide"
status: "published"
evidence_level: "E1"
created: "2026-12-14"
updated: "2026-12-14"
source: "intake-6674"
summary_plain: "Driving FANUC ROBOGUIDE's VB6 wizard (frcreatevirtualrobot.exe) by message automation: the wizard's Finish/OK handler…"
trigger: "8001010d RPC_E_CANTCALLOUT_ININPUTSYNCCALL COM automation error VB6 wizard SendMessage PostMessage"
verify: "After posting WM_COMMAND on the wizard's OK/Finish, the wizard's top-level title must change from \"Create Virtual Robot - Step 4\" to \"Create Virtual Robot - Run\" within seconds (generation actually…"
provenance:
  issue: "#6674"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Driving FANUC ROBOGUIDE's VB6 wizard (frcreatevirtualrobot.exe) by message automation: the wizard's Finish/OK handler makes COM callouts to the robot-server host. Clicking those buttons with SendMessage (or BM_CLICK) always fails with Run-time error '-2147417843 (8001010d)' Automation error "An outgoing call cannot be made since the application is dispatching an input-synchronous call", and no product is written.

## Root Cause

The button handler runs inside the SendMessage input-synchronous dispatch frame. Windows marks that frame input-synchronous, so any COM out-call the handler makes is rejected with RPC_E_CANTCALLOUT_ININPUTSYNCCALL (0x8001010D). Real mouse clicks avoid this (posted input) but fail when the screen is locked or focus is stolen. Parallel wizard instances sharing one COM host also re-enter and hit the same error.

## Fix

Deliver the click as a POSTED message instead: PostMessage(parent, WM_COMMAND, MAKEWPARAM(ctrlId, BN_CLICKED), buttonHwnd). The handler then runs from the message pump, not inside a sent-input frame, and COM out-calls are legal. Also: run one wizard instance at a time (shared COM host re-entrancy), and never send real input during generation.

## Verification

After posting WM_COMMAND on the wizard's OK/Finish, the wizard's top-level title must change from "Create Virtual Robot - Step 4" to "Create Virtual Robot - Run" within seconds (generation actually started). If the title stays on the step page and a "Run-time error 8001010d" dialog appears, the click was still delivered synchronously. Completed runs then show a "Create Virtual Robot - Complete" dialog and write the robot product (fromimg.bin + cmosimg.bin + frvirt.dat).

Wizard title advances Step 4 -> 'Create Virtual Robot - Run' after PostMessage WM_COMMAND; no 8001010d dialog; product trio fromimg.bin+cmosimg.bin+frvirt.dat written.
