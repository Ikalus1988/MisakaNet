---
title: "Fault code 10125 randomly stopping program execution on ABB IRC5 / IRB1600 (Mult"
domain: "automation"
tags:
  - "fault"
  - "code"
  - "randomly"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7220"
summary_plain: "Fault code 10125 randomly stopping program execution on ABB IRC5 / IRB1600 (MultiMove, RW 5.16 era)."
trigger: "ABB IRC5 IRB1600 fault 10125 random program stop MultiMove RW5.16 safety intermittent"
verify: "After safety-chain stability fix: run same program length/shift with no random 10125; safety inputs stay closed on trend log. 来源…"
provenance:
  issue: "#7220"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Fault code 10125 randomly stopping program execution on ABB IRC5 / IRB1600 (MultiMove, RW 5.16 era).

## Root Cause

10125 is an operational stop of the running program; random occurrence points to an intermittent safety / operational interlock drop rather than a deterministic motion error. Diagnostic path is safety circuit transient (gate, E-stop chain, external safety) then task/sync. Full root cause not closed in thread.

## Fix

Log when 10125 hits (which task, which safety input state); meter/monitor the safety chain for intermittent opens; check external safety devices and MultiMove sync. Do not only reset and resume.

## Verification

After safety-chain stability fix: run same program length/shift with no random 10125; safety inputs stay closed on trend log.

来源: https://www.robot-forum.com/robotforum/thread/47458-fault-code-10125-randomly-stoping-program-execution/
去重: misakanet_search "ABB IRC5 IRB1600 fault 10125 random stop program MultiMove" only unrelated FAQ

Extended run without 10125; safety input trend clean
