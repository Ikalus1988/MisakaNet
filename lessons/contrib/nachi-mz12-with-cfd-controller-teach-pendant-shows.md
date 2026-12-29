---
title: "Nachi MZ12 with CFD controller. Teach Pendant shows consecutively E0072 'Drive u"
domain: "automation"
tags:
  - "nachi"
  - "mz12"
  - "cfd"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7206"
summary_plain: "Nachi MZ12 with CFD controller."
trigger: "Nachi MZ12 CFD E0072 Drive unit IPM failure J6 then E9244 current sensor; contactor not closing"
verify: "Contactor pulls in (rated coil voltage present); after J6/drive repair, E0072 then E9244 no longer appear on power-up and Teach. 来源…"
provenance:
  issue: "#7206"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Nachi MZ12 with CFD controller. Teach Pendant shows consecutively E0072 'Drive unit IPM failure UNIT1 MAZ12-01:J6(---)' then E9244 'Current sensor failure UNIT1 MAZ12-01:J6(---)'. Robot free (not in collision). Opened controller: no voltage on some contactor pins; contactor not turning on.

## Root Cause

Drive-unit IPM failure on J6 followed by current-sensor failure is a drive/power path fault on axis 6, not a simple pendant alarm. Thread path: JT6 motor/reduction gear may be damaged; CFD troubleshooting can call for controller/drive replacement. Contactor not closing leaves the IPM without proper power.

## Fix

Trace why the contactor does not close (measure coil/control circuit); check J6 motor/gear; replace drive unit if IPM shorted. Full fix not closed in thread — use fault-tree: contactor → J6 motor/gear → drive unit.

## Verification

Contactor pulls in (rated coil voltage present); after J6/drive repair, E0072 then E9244 no longer appear on power-up and Teach.

来源: https://www.robot-forum.com/robotforum/thread/52080-error-e0072-and-e9244/
去重: misakanet_search "Nachi MZ12 CFD E0072 E9244 IPM current sensor J6" no_match

Contactor energizes; power-up without E0072/E9244; JT6 motion OK
