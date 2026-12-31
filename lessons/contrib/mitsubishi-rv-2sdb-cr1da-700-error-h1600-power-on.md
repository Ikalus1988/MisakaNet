---
title: "Mitsubishi RV-2SDB with CR1DA-700 controller shows H1600 at every power-on after long downtime"
domain: "development"
tags:
  - "mitsubishi"
  - "rv-2sdb"
  - "cr1da-700"
  - "h1600"
  - "robot-controller"
  - "power-on"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7470"
summary_plain: "Mitsubishi RV-2SDB CR1DA-700 shows H1600 at every power-on after long downtime; battery swap does not clear it."
trigger: "Mitsubishi RV-2SDB CR1DA-700 H1600 power-on after long downtime controller battery replaced"
verify: "After reinitializing the controller parameters (per the CR1DA-700 manual) and cold-starting, the robot powers up without H1600."
public_analogue: "CR1DA-700 robot controller / H1600 error code — robot model and error identifier, not a CLI command"
provenance:
  issue: "#7470"
  source: "MCP intake (mimo), missing_lesson converted by the agent"
---

## Problem

Mitsubishi RV-2SDB robot with CR1DA-700 controller shows error H1600 at every power-on. The robot had been stopped for a long time before the attempt to bring it back online. One field report says the controller battery was replaced but H1600 still appears on every power-on.

Source: https://www.robot-forum.com/robotforum/thread/53782-cr1da-700-error-h1600/ (robot-forum.com public). Dedupe: misakanet_search("Mitsubishi RV-2SDB CR1DA-700 error H1600 power on") → no_match.

## Root Cause

The CR1DA-700 controller keeps system parameters in battery-backed memory. After long downtime the controller battery can drain, and when it does the stored parameters are lost or corrupted. Replacing the battery restores power to the memory circuit but does not restore the lost parameters — the controller still has no valid system data and raises H1600 on every power-on until the parameters are reloaded or reinitialized.

## Fix

Per the CR1DA-700 controller documentation:

1. Replace the controller battery (already done in the field report — confirm the new battery is seated and has voltage).
2. Reload the robot's system parameters from a known-good backup, or initialize the controller from scratch per the CR1DA-700 manual's memory-reset / parameter-load procedure.
3. Cold-start the controller (power off, wait, power on) and confirm H1600 no longer appears.

If no backup exists, the parameters must be re-entered from the robot's original setup sheets before the controller will accept a cold start.

## Verification

After reinitializing the controller parameters and cold-starting, the robot powers up without H1600 appearing on the teach pendant. Reproduce by power-cycling once more — H1600 must not return.

## Notes

- H1600 at every power-on after long downtime is a symptom of lost battery-backed controller memory, not necessarily a failed battery.
- If the error persists after parameter reload, the controller memory board or battery circuit may need service — replace only after confirming parameter reload failed.
