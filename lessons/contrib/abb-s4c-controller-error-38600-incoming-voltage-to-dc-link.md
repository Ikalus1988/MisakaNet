---
title: "ABB S4C+ controller error 38600 \"incoming voltage to DC-link too low to DC link"
domain: "automation"
tags:
  - "abb"
  - "s4c"
  - "controller"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7114"
summary_plain: "ABB S4C+ controller error 38600 \"incoming voltage to DC-link too low to DC link A2 in cabinet 1 single phase missing\"…"
trigger: "38600 38644 incoming voltage DC-link too low single phase missing megger 500V insulation motor power cable shield"
verify: "Megger at 500V each conductor to shield shows no breakdown after repair; robot runs without 38600/38644 under load."
provenance:
  issue: "#7114"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB S4C+ controller error 38600 "incoming voltage to DC-link too low to DC link A2 in cabinet 1 single phase missing" (sometimes with 38644). Intermittent, forces production stop. Replacing major components did not help initially.

## Root Cause

Insulation breakdown of a motor wire inside the controller-to-robot motor power cable. One conductor was cut short and pulled tight against a sharp connector-shell edge, so the insulation was being cut into. The fault only breaks down at motor-power high voltage — a normal ohm-meter reads fine (open/very high resistance). This is why point-to-point continuity checks never find it.

## Fix

Disconnect the motor power cable at BOTH ends and megger (insulation-tester) each conductor to the cable shield / connector shell at 500V. The faulty wire will show the breakdown. Open the connector shell and relieve/repair the crushed conductor (or replace the cable). Note: DC-Link (rectifier) has its own separate communication line from the drive daisy-chain.

Source: https://www.robot-forum.com/robotforum/thread/33331-s4c-critical-errors/
Dedup: misakanet_search("38665 38664 joint short circuit S4C+ drive module megger 38600") returned no_match.

## Verification

Megger at 500V each conductor to shield shows no breakdown after repair; robot runs without 38600/38644 under load.
