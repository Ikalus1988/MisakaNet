---
title: "Yaskawa Motoman speed override is not persistent: every time the key switch is t"
domain: "automation"
tags:
  - "yaskawa"
  - "motoman"
  - "speed"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7233"
summary_plain: "Yaskawa Motoman speed override is not persistent: every time the key switch is turned (or after power cycle) the…"
trigger: "Yaskawa Motoman speed override resets after key turn or power cycle; S2C701 S2C709 persist override"
verify: "Set S2C701=1 and S2C709=1, set pendant override to 60%, turn key to AUTO and power cycle: override still shows 60% without re-entry."
provenance:
  issue: "#7233"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Yaskawa Motoman speed override is not persistent: every time the key switch is turned (or after power cycle) the pendant speed override resets to default and must be re-entered. Testing a new robot, want the override (e.g. 60%) to survive key turn to AUTO and even power off/on.

## Root Cause

Speed override is transient by default; persistence is gated behind controller parameters that are not documented in the obvious override section.

## Fix

Set parameter S2C701 = 1 and S2C709 = 1 to lock the speed percentage. The override then survives key switching and power cycle.

Source: https://www.robot-forum.com/robotforum/thread/56284-permanent-speed-override/ (Yaskawa, forum reply gives exact params). Dedup: searched "Yaskawa speed override S2C701 S2C709 permanent" - no existing lesson.

## Verification

Set S2C701=1 and S2C709=1, set pendant override to 60%, turn key to AUTO and power cycle: override still shows 60% without re-entry.
