---
title: "Nachi robot program transfer fails: programs copied from a MZ10 to a MZ12H contr"
domain: "automation"
tags:
  - "nachi"
  - "robot"
  - "program"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7235"
summary_plain: "Nachi robot program transfer fails: programs copied from a MZ10 to a MZ12H controller cannot be opened - the…"
trigger: "Nachi MZ10 to MZ12H program transfer error opening programs; rename MZ10-01-A to MZ12H-01-A and compile"
verify: "After rename + compile in MZ12H, the transferred program opens and runs. Copying without rename/compile reproduces the open error."
provenance:
  issue: "#7235"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Nachi robot program transfer fails: programs copied from a MZ10 to a MZ12H controller cannot be opened - the controller errors saying the program is not being recognized / not compatible. New Nachi user moving production programs between controllers.

## Root Cause

MZ10 programs are stored as robot-language files with MZ10-01-A-** naming/headers; the MZ12H controller refuses them because the format/version tag does not match its own MZ12H-01-A-** expectation.

## Fix

Convert the MZ10 programs to Robot Language (MZ10-01-A-** form), rename them to MZ12H-01-A-**, then compile them inside the MZ12H controller. Make sure the robot version tag matches the target controller.

Source: https://www.robot-forum.com/robotforum/thread/54598-nachi-robot-program-transfer/ (Nachi MZ10 -> MZ12H). Dedup: searched "Nachi MZ10 MZ12H program transfer compile rename" - no existing lesson.

## Verification

After rename + compile in MZ12H, the transferred program opens and runs. Copying without rename/compile reproduces the open error.
