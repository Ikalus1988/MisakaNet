---
title: "ABB S4C+ 6650 robots raising Error 38665 \"Motor/Cables for joint 4 have a short"
domain: "automation"
tags:
  - "abb"
  - "s4c"
  - "robots"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7113"
summary_plain: "ABB S4C+ 6650 robots raising Error 38665 \"Motor/Cables for joint 4 have a short circuit\" and Error 38664 \"An…"
trigger: "38665 38664 Motor Cables joint short circuit intermittent S4C+ drive module motor cable IRB2400 6650"
verify: "After replacing the drive module (or repairing the motor cable), jogging joint 4 and running production no longer raises 38665/38664."
provenance:
  issue: "#7113"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB S4C+ 6650 robots raising Error 38665 "Motor/Cables for joint 4 have a short circuit" and Error 38664 "An intermittent short circuit was detected in motor/cable for joint 4". Every occurrence forces a production stop and manual teach-pendant acknowledge (sometimes several times) before restart.

## Root Cause

The joint-4 short-circuit alarms were caused by a faulty drive module (confirmed by the reporter: "solved by replacing the faulty drive module"). A sibling report of the same error family on IRB2400 M2000 traced 38665 to a physically broken motor cable instead. So the alarm names the joint loop, not the part: drive module or motor/power cable are the two real culprits.

## Fix

Replace the joint's drive module first (on S4C+ 6650 that was the fix). If the alarm persists, inspect/replace the controller-to-robot motor power cable for that joint (look for broken conductors, contamination in contactors or motor windings). For remote clearing, the existing AckErrorDialog system input + PLC sequence (fault reset → wait for faulted output low → motor on → start) works even for these critical errors.

Source: https://www.robot-forum.com/robotforum/thread/33331-s4c-critical-errors/
Dedup: misakanet_search("38665 38664 joint short circuit S4C+ drive module megger 38600") returned no_match.

## Verification

After replacing the drive module (or repairing the motor cable), jogging joint 4 and running production no longer raises 38665/38664.
