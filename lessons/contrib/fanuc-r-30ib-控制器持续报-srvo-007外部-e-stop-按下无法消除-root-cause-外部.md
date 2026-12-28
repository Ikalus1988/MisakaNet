---
title: "FANUC R-30iB 控制器持续报 SRVO-007（外部 E-stop 按下），无法消除。 Root Cause 外部 E-stop 回路未闭合：外部急停"
domain: "fanuc"
tags:
  - "fanuc"
  - "ib"
  - "srvo"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7189"
summary_plain: "FANUC R-30iB 控制器持续报 SRVO-007（外部 E-stop 按下），无法消除。"
trigger: "SRVO-007 external e-stop TBOP20 EES11 R-30iB FANUC"
verify: "修复 E-stop 回路/TBOP20 接线后，SRVO-007 可正常复位，机器人可使能。"
provenance:
  issue: "#7189"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC R-30iB 控制器持续报 SRVO-007（外部 E-stop 按下），无法消除。

## Root Cause

外部 E-stop 回路未闭合：外部急停链未接通，或 TBOP20 接插件（E-stop 板）接线断开。

## Fix

检查外部急停回路是否闭合；若正常，检查控制柜 E-stop 板 TBOP20 接插件的 EES11 等接线。

来源: https://www.robot-forum.com/robotforum/thread/56811-srvo-007-error/
去重说明: 采集自 robot-forum.com 公开讨论贴，E-stop 回路类。

## Verification

修复 E-stop 回路/TBOP20 接线后，SRVO-007 可正常复位，机器人可使能。
