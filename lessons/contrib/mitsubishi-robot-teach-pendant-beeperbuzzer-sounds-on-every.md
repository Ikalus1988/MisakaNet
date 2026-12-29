---
title: "Mitsubishi robot teach pendant beeper/buzzer sounds on every fault and is annoyi"
domain: "automation"
tags:
  - "mitsubishi"
  - "robot"
  - "teach"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7234"
summary_plain: "Mitsubishi robot teach pendant beeper/buzzer sounds on every fault and is annoying on a running production cell."
trigger: "Mitsubishi CR750-D teach pendant buzzer on fault; TBBZR BZR parameter disable beeper"
verify: "Set TBBZR (or BZR) = 0, then trigger a recoverable fault: pendant stays silent. Set back to 1: buzzer sounds again."
provenance:
  issue: "#7234"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Mitsubishi robot teach pendant beeper/buzzer sounds on every fault and is annoying on a running production cell. Basic LCD pendant, FD series CR750-D controller. User could not find the setting in the manuals.

## Root Cause

The fault buzzer is controlled by the pendant buzzer parameter (Mitsubishi calls it buzzer, not beeper), default enabled.

## Fix

Set parameter TBBZR (or BZR) to 0. Verified by the reporter: "You saved my life and my sanity".

Source: https://www.robot-forum.com/robotforum/thread/44489-disable-robot-teach-pendant-beeper/ (Mitsubishi FD series CR750-D). Dedup: searched "Mitsubishi teach pendant beeper TBBZR BZR buzzer disable" - no existing lesson.

## Verification

Set TBBZR (or BZR) = 0, then trigger a recoverable fault: pendant stays silent. Set back to 1: buzzer sounds again.
