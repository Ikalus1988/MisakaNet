---
title: "In online mode in RT ToolBox3 changed a communication parameter for OPT13 window"
domain: "automation"
tags:
  - "in"
  - "online"
  - "mode"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7210"
summary_plain: "In online mode in RT ToolBox3 changed a communication parameter for OPT13 window NETMODE(3) as server."
trigger: "Mitsubishi CR2D OPT13 NETMODE(3) server; RT ToolBox3 cannot connect; battery reset leaves Self-diagnosis Version Shipment menu"
verify: "After comms reset, RT ToolBox3 Ethernet and RS232 both connect; remote leaves the 3-item menu and shows normal operation. 来源…"
provenance:
  issue: "#7210"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

In online mode in RT ToolBox3 changed a communication parameter for OPT13 window NETMODE(3) as server. After that cannot connect to CR2D controller via ethernet or RS232. R32TB remote showed "just a minute" constantly. Removed battery to reset program; remote then shows only menu: 1. Self-diagnosis 2. Version 3. Shipment. Cannot connect to controller.

## Root Cause

Mis-set OPT13 NETMODE(3)=server locked out RT ToolBox3 / RS232 online connect on MELFA CR2D. Battery removal dropped the controller into a limited remote menu (Self-diagnosis/Version/Shipment) without restoring normal comms parameters.

## Fix

From the limited menu, do not panic — use Self-diagnosis / shipment-level recovery to restore default communication parameters, or re-init the controller so NETMODE/OPT13 returns to client/default, then reconnect in RT ToolBox3. Document the OPT13 session before changing NETMODE live.

## Verification

After comms reset, RT ToolBox3 Ethernet and RS232 both connect; remote leaves the 3-item menu and shows normal operation.

来源: https://www.robot-forum.com/robotforum/thread/53351-cr2d-not-connecting-to-pc/
去重: misakanet_search "Mitsubishi CR2D NETMODE OPT13 RT ToolBox3 battery menu self-diagnosis" only unrelated FAQ

RT ToolBox3 connects over Ethernet/RS232 after comms reset; remote shows normal UI
