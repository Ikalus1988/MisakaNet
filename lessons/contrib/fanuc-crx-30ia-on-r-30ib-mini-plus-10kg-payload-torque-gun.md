---
title: "FANUC CRX-30iA on R-30iB Mini Plus, 10kg payload (torque gun), HandlingTool. Pus"
domain: "fanuc"
tags:
  - "fanuc"
  - "crx"
  - "ia"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7118"
summary_plain: "FANUC CRX-30iA on R-30iB Mini Plus, 10kg payload (torque gun), HandlingTool."
trigger: "CRX push to escape SYST-320 SYST-348 SYST-329 MCTL-003 error table abort contact stop force threshold payload warning"
verify: "With contact stop back to default and thresholds 210N/300N, Push to Escape completes (SYST-329) and the robot actually moves without SYST-348/MCTL-003."
provenance:
  issue: "#7118"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC CRX-30iA on R-30iB Mini Plus, 10kg payload (torque gun), HandlingTool. Push to Escape configured via payload estimator (CoG X 5.63 Y -4.89 Z 7.73; Ixx/Iyy/Izz came out zero). Pushing on J1/link2 gives SYST-320 contact stop then SYST-348 payload (force) warning every time. Occasionally SYST-329 push-to-escape done appears but the robot does not move, paired with MCTL-003 system in error. Same on wrist/J4. Estimator re-run and manual weighing match ±0.1kg.

## Root Cause

The contact-stop signal had been added to the error table as an ABORT condition (so a macro could move home on contact stop). That abort cancelled Push to Escape as soon as it started, producing the red fault light, MCTL-003 and the misleading payload/force warnings. Force thresholds were also too low (~100N) so hard presses would not escape correctly.

## Fix

Restore the contact-stop entry in the error table to its default (not abort). Raise force thresholds to ~210N (contact) and ~300N (escape). Payload values themselves were fine.

Source: https://www.robot-forum.com/robotforum/thread/57005-crx-push-to-escape-giving-payload-error/
Dedup: misakanet_search("CRX push to escape SYST-320 SYST-348 payload MCTL-003 error table abort") — no matching lesson.

## Verification

With contact stop back to default and thresholds 210N/300N, Push to Escape completes (SYST-329) and the robot actually moves without SYST-348/MCTL-003.
