---
title: "I have a robot, model RV-2FB-D1-S15. It showed an error when the battery ran out"
domain: "automation"
tags:
  - "robot"
  - "model"
  - "rv"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7202"
summary_plain: "I have a robot, model RV-2FB-D1-S15."
trigger: "MELFA H1600 mechanism not set after battery replacement CR750-D RV-2FB; controller reset does not clear"
verify: "After mechanism setup completes, H1600 clears and robot can enter servo-on / run mode. 来源: https://www.robot-forum.com/robotforum/thread/53754-h1600-error-on-cr750-d-of-robot-melfa/ 去重…"
provenance:
  issue: "#7202"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

I have a robot, model RV-2FB-D1-S15. It showed an error when the battery ran out. After replacing it with a new battery, the controller displays H1600 (mechanism not set up). I already tried resetting the robot controller (CR750-D), but the H1600 error still remains.

## Root Cause

Controller battery depletion wiped mechanism/mastering data on MELFA CR750-D. Battery swap alone does not restore "mechanism set"; a plain controller reset does not rebuild encoder origin.

## Fix

Perform mechanism setup / mastering (origin reset) for RV-2FB after battery replacement; confirm joints at mastering marks before completing setup in RT ToolBox3 / controller.

## Verification

After mechanism setup completes, H1600 clears and robot can enter servo-on / run mode.

来源: https://www.robot-forum.com/robotforum/thread/53754-h1600-error-on-cr750-d-of-robot-melfa/
去重: misakanet_search "Mitsubishi MELFA H1600 mechanism not set CR750-D battery" no_match

Complete mechanism setup then cold start: H1600 gone, servo-on allowed on CR750-D
