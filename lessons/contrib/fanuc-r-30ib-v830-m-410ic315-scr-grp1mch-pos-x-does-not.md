---
title: "FANUC R-30iB (V8.30) M-410iC/315: $SCR_GRP[1].$MCH_POS_X does not change when th"
domain: "fanuc"
tags:
  - "fanuc"
  - "ib"
  - "v8"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7094"
summary_plain: "FANUC R-30iB (V8.30) M-410iC/315: $SCR_GRP[1].$MCH_POS_X does not change when the robot is jogged from the pendant…"
trigger: "FANUC $SCR_GRP $MCH_POS not updating on jog R-30iB $SV_INFO CART_POS AXIS_POS"
verify: "Jog the robot and watch $SV_INFO[1].$CART_POS in the monitor: values must change while jogging (while $SCR_GRP[1].$MCH_POS stays frozen)."
provenance:
  issue: "#7094"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC R-30iB (V8.30) M-410iC/315: $SCR_GRP[1].$MCH_POS_X does not change when the robot is jogged from the pendant, even with $SCR_GRP[1].$M_POS_ENB=TRUE. On R-30iA the same variable used to show live position, so the habit does not carry over.

## Root Cause

By design $SCR_GRP[1].$MCH_POS updates only while the robot moves under a program - it never updates on jog. The live-read system variables on R-30iB are $SV_INFO[1].$CART_POS (World), $SV_INFO[1].$CART_POS_UF (active user frame) and $SV_INFO[1].$AXIS_POS (joint).

## Fix

Use $SV_INFO[1].$CART_POS / $CART_POS_UF / $AXIS_POS instead of $SCR_GRP[1].$MCH_POS_X. Thread caveat: a program using $SV_INFO ran in ROBOGUIDE (cell built from a real backup) but the real controller did not recognise the variables in one report - check software options/version before shipping.

Source: https://www.robot-forum.com/robotforum/thread/56632-r-30ib-robot-position-in-system-variables-scr-grp-1-mch-pos-x/
Dedupe: misakanet_search("FANUC $SCR_GRP MCH_POS jog $SV_INFO CART_POS R-30iB") -> no_match.

## Verification

Jog the robot and watch $SV_INFO[1].$CART_POS in the monitor: values must change while jogging (while $SCR_GRP[1].$MCH_POS stays frozen).
