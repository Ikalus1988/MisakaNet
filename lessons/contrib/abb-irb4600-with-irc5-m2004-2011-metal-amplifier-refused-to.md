---
title: "ABB IRB4600 with IRC5 M2004 (2011, metal amplifier) refused to leave Motors Off"
domain: "automation"
tags:
  - "abb"
  - "irb4600"
  - "irc5"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7318"
summary_plain: "ABB IRB4600 with IRC5 M2004 (2011, metal amplifier) refused to leave Motors Off state with event message 34263…"
trigger: "ABB IRC5 34263 Rectifier startup error DSQC663 DSQC639 IRB4600 M2004 amplifier DC-Link"
verify: "After replacing DSQC663, controller leaves Motors Off state with no 34263 at boot and robot runs normal cycles."
provenance:
  issue: "#7318"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB4600 with IRC5 M2004 (2011, metal amplifier) refused to leave Motors Off state with event message 34263 Rectifier startup error. Two power cycles did not clear it. Opening the cabinet revealed a puff of smoke; CPU board (DSQC639) showed discoloration. Power and fuses OK. Replacing the CPU board did NOT fix it — error 34263 persisted.

## Root Cause

Two-layer failure: the DSQC639 computer board's onboard 24V multi-rail PSU section is age-prone (PCB rev 14+ redesigned) and burned, but the actual 34263 was the amplifier/DC-Link rectifier (DSQC663, 3HAC029818-001) failing.

## Fix

Replace the DSQC663 amplifier module (plug-and-play, no calibration). Robot started immediately.

Source: https://www.robot-forum.com/robotforum/thread/54995-event-message-34263/ (robot-forum.com public, Thread is Resolved). Dedup: searched 'ABB 34263 Rectifier DSQC663 IRB4600' — no matching lesson.

## Verification

After replacing DSQC663, controller leaves Motors Off state with no 34263 at boot and robot runs normal cycles.
