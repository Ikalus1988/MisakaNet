---
title: "Nachi FD11 Controller External Start Issue: brand-new install, robot communicate"
domain: "automation"
tags:
  - "nachi"
  - "fd11"
  - "controller"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7232"
summary_plain: "Nachi FD11 Controller External Start Issue: brand-new install, robot communicates with PLC and base programs written…"
trigger: "Nachi FD11 external start fail after mapping PLC tags; program pointer resumes after interrupt despite new program strobe"
verify: "Unmap unused PLC tags and repeat the external-start timing chart: robot enters auto and runs. After an interrupt, External Reset + FN81 homing returns pointer to main loop instead of resuming the…"
provenance:
  issue: "#7232"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Nachi FD11 Controller External Start Issue: brand-new install, robot communicates with PLC and base programs written, but auto-mode start fails when following the timing chart (Motors On, External HOLD, Program Sel bits, Ext Play start, Program Strobe). Second symptom: after an interrupt the robot always resumes where it left off even when Program Strobe selects a new program.

## Root Cause

Mapping a PLC variable makes the controller expect that variable to be used. Mapping many unnecessary tags (hold etc.) blocked external start. Also, the program pointer is not cleared by Program Strobe alone.

## Fix

Unmap the unused hold/other PLC variables; external start then works. For restart after interrupt: use External Reset input (pointer to step 0), at step 1 call homing via FN81, then jump to main loop.

Source: https://www.robot-forum.com/robotforum/thread/39624-nachi-fd11-controller-external-start-issue/ (Nachi FD11). Dedup: searched "Nachi FD11 external start PLC variable mapped" - no existing lesson.

## Verification

Unmap unused PLC tags and repeat the external-start timing chart: robot enters auto and runs. After an interrupt, External Reset + FN81 homing returns pointer to main loop instead of resuming the old step.
