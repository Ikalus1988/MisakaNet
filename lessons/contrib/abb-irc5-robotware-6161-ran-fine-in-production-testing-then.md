---
title: "ABB IRC5, RobotWare 6.16.1, ran fine in production testing then was powered down"
domain: "automation"
tags:
  - "abb"
  - "irc5"
  - "robotware"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7112"
summary_plain: "ABB IRC5, RobotWare 6.16.1, ran fine in production testing then was powered down for about a month."
trigger: "20288 Unknown System Output Type System Failure EIO.cfg signal name dash IRC5 RW 6.16"
verify: "After deleting the \"-\" named System Output and warm-starting, the IRC5 powers up with no 20288 and no System Failure."
provenance:
  issue: "#7112"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRC5, RobotWare 6.16.1, ran fine in production testing then was powered down for about a month. On power-up it goes straight into System Failure. Only fatal error: 20288 Unknown System Output Type, description "The configured System Output type is unknown by the system. Unknown System Output: ." All System Outputs look correct in the RobotStudio listing. A twin robot with identical config is fine. Event log shows no power-on events between the last shutdown and today. Cannot pull a backup while in System Failure.

## Root Cause

A System Output entry in EIO.cfg was corrupted so its signal name became literally "-". RobotStudio's System Outputs listing does not display this bad entry, so the config looks clean while the config parser rejects the unknown type and raises 20288. Cause of the corruption is unknown (likely file corruption across the power-down).

## Fix

On the pendant, open the Signal directory under System Outputs and find the entry named "-". Delete it (it was unused). Warm start. Note: the warm start cleared the System Failure but also wiped the Program as if a P-Start had occurred — so restore a known-good backup afterwards if you need the program back.

Source: https://www.robot-forum.com/robotforum/thread/56565-20288-unknown-system-output-type/
Dedup: misakanet_search("20288 Unknown System Output Type EIO.cfg IRC5") — no matching lesson.

## Verification

After deleting the "-" named System Output and warm-starting, the IRC5 powers up with no 20288 and no System Failure.
