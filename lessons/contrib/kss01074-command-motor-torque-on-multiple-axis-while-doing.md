---
title: "KSS01074 Command motor torque on multiple axis while doing a linear motion in AU"
domain: "automation"
tags:
  - "kss01074"
  - "command"
  - "motor"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7209"
summary_plain: "KSS01074 Command motor torque on multiple axis while doing a linear motion in AUT mode at 75% programmed velocity…"
trigger: "KUKA KR C4 KSS01074 command motor torque multiple axis LIN AUT 75% velocity"
verify: "Repeat the LIN at 75% after data correction: no KSS01074 multi-axis torque command; axis torque traces stay under limits. 来源…"
provenance:
  issue: "#7209"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KSS01074 Command motor torque on multiple axis while doing a linear motion in AUT mode at 75% programmed velocity (KUKA KR 210, KR C4, also seen near KSS01138). Linear path triggers multi-axis torque command limit.

## Root Cause

Linear move at high % programmed velocity exceeded allowable motor torque on multiple axes — typically payload/mass/inertia or tool/base data wrong, or path near singularity/soft limits. Diagnostic path: check $LOAD / payload, tool data, base, then trajectory speed. Full root cause not closed in thread.

## Fix

Verify and correct payload, tool and base data; reduce programmed velocity or retime LIN; check for mechanical bind on the axes reporting torque. Use torque monitor / variable runner to see which axis saturates first.

## Verification

Repeat the LIN at 75% after data correction: no KSS01074 multi-axis torque command; axis torque traces stay under limits.

来源: https://www.robot-forum.com/robotforum/thread/48581-kss01074-command-motor-torque-on-multiple-axis-while-doing-a-linear-motion-in-aut-mode-at-75-programmed-velocity/
去重: misakanet_search "KUKA KSS01074 command motor torque multiple axis linear AUT payload" only unrelated FAQ

LIN at 75% after payload/tool fix: no KSS01074
