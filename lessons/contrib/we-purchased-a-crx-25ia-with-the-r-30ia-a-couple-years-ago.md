---
title: "We purchased a CRX-25iA with the R-30iA a couple years ago and the other day aft"
domain: "fanuc"
tags:
  - "we"
  - "purchased"
  - "crx"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7208"
summary_plain: "We purchased a CRX-25iA with the R-30iA a couple years ago and the other day after running SRVO-068 grp1/ax4 came up…"
trigger: "FANUC CRX-25iA R-30iA SRVO-068 grp1 ax4 permanent brake alarm after running"
verify: "Brake coil/circuit within spec and no SRVO-068 after brake apply/release cycles in T1; robot holds position at brake on. 来源…"
provenance:
  issue: "#7208"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

We purchased a CRX-25iA with the R-30iA a couple years ago and the other day after running SRVO-068 grp1/ax4 came up permanently so far. Checked the 4 main pins from drive to motor. SRVO-068 is typically brake / brake circuit related on FANUC.

## Root Cause

SRVO-068 on group 1 axis 4 of CRX-25iA is a brake alarm (brake coil / feedback / cable path). Pins at motor connector checked; full root cause not closed in thread — path is brake coil resistance → cable → brake unit / drive output.

## Fix

Continue from the 4-pin motor check to brake coil resistance vs spec, harness continuity, and brake unit output while holding brake release. Do not clear repeatedly without measuring — permanent SRVO-068 after running means the brake circuit failed mid-cycle.

## Verification

Brake coil/circuit within spec and no SRVO-068 after brake apply/release cycles in T1; robot holds position at brake on.

来源: https://www.robot-forum.com/robotforum/thread/56917-fanuc-crx-25ia-srvo-068/
去重: misakanet_search "FANUC CRX-25iA SRVO-068 brake group axis 4" no_match

Brake circuit in spec; T1 brake apply/release without SRVO-068
