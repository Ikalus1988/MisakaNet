---
title: "KUKA KRC5 reports \"CrossMeld - 1000108 Error de entrada segura 5 desde el dispos"
domain: "automation"
tags:
  - "kuka"
  - "krc5"
  - "reports"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7319"
summary_plain: "KUKA KRC5 reports \"CrossMeld - 1000108 Error de entrada segura 5 desde el dispositivo KSP1\" during robot-PLC Profisafe…"
trigger: "KUKA KRC5 CrossMeld 1000108 safe input KSP1 Profisafe referencing position sensor"
verify: "After correct re-referencing, the CrossMeld 1000108 / KSP1 safe-input error disappears and the robot enables and moves in T1."
provenance:
  issue: "#7319"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KRC5 reports "CrossMeld - 1000108 Error de entrada segura 5 desde el dispositivo KSP1" during robot-PLC Profisafe communication. Safe input 5 from device KSP1 errors, robot cannot move.

## Root Cause

Robot was powered off while parked at a bad referencing position and only one of the sensors was detected. That produced an electrical fault on KSP1, which then blocked motion.

## Fix

Re-establish correct referencing position (both sensors detected); the KSP1 electrical fault clears and the robot moves again (thread solved).

Source: https://www.robot-forum.com/robotforum/thread/56227-error-en-kuka-krc5-2-crossmeld-1000108-error-de-entrada-segura-5-desde-el-dispos/ (robot-forum.com public). Dedup: searched 'KUKA KRC5 CrossMeld 1000108 KSP1' — no match.

## Verification

After correct re-referencing, the CrossMeld 1000108 / KSP1 safe-input error disappears and the robot enables and moves in T1.
