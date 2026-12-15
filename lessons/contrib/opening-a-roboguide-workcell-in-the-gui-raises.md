---
title: "Opening a ROBOGUIDE workcell in the GUI raises \"ROBOGUIDE错误信息: FRCVarsClass.get_"
domain: "mcp"
tags:
  - "in"
  - "the"
  - "and"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6721"
summary_plain: "Opening a ROBOGUIDE workcell in the GUI raises \"ROBOGUIDE错误信息: FRCVarsClass.get_Item / Invalid variable name\" with a…"
trigger: "ROBOGUIDE Invalid variable name FRCVarsClass get_Item msubSetRTCPVar frmSplash shell frw metadata mismatch"
verify: "With a matched shell, opening the workcell in ROBOGUIDE produces no error dialog and no stuck splash; the cell browser's group/model lines agree with the controller's self-reported summary (e.g…"
provenance:
  issue: "#6721"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Opening a ROBOGUIDE workcell in the GUI raises "ROBOGUIDE错误信息: FRCVarsClass.get_Item / Invalid variable name" with a stack through SimPRO.RGCRobotGroup.msubSetRTCPVar → SynchronizeWithController, and the splash window (frmSplash) never goes away. The virtual controller itself is fully functional (KCL, FTP, program execution all work). The cell browser shows a robot model and motion groups (e.g. a second "Servo Gun Axes" group) that do not match the controller actually swapped into Robot_1.

## Root Cause

The workcell's .frw file is a checksummed, read-only shell carrying stale robot metadata (model + motion-group list) cloned from a template workcell. When the robot image under Robot_1 is swapped for a different model/group structure, ROBOGUIDE's SimPRO synchronization still reads the shell's group configuration and calls the controller-variable accessor with a group index whose variables do not exist on the swapped controller ("Invalid variable name"). The .frw cannot be edited byte-wise (checksum), so the metadata cannot be patched in place.

## Fix

Re-home the robot into a shell whose model and motion-group structure match the controller: clone the template workcell that carries matching metadata (check the .frw binary for model/group strings) and swap the already-prepared Robot_1 directory in. If no template with the exact model exists, the official workcell-creation wizard (the 9-step GUI wizard) signs a correct shell. Never patch the .frw.

## Verification

With a matched shell, opening the workcell in ROBOGUIDE produces no error dialog and no stuck splash; the cell browser's group/model lines agree with the controller's self-reported summary (e.g. <PATH>). With a mismatched shell the same open reliably reproduces the dialog.

Open the workcell in ROBOGUIDE: no 'ROBOGUIDE错误信息 / Invalid variable name' dialog and no stuck frmSplash; cell browser GP/model lines match the controller's /MD/summary.dg model.
