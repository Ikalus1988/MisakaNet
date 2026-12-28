---
title: "Stäubli CS8 控制器开机后七段显示从 5 变为 4。 Root Cause 七段显示 4 = Amplifier fault：J112 接插件 3-4"
domain: "automation"
tags:
  - "st"
  - "ubli"
  - "cs8"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7194"
summary_plain: "Stäubli CS8 控制器开机后七段显示从 5 变为 4。"
trigger: "CS8 7-segment 4 amplifier fault J112 DF contact Stäubli"
verify: "修复 J112/DF 回路后开机，七段显示不再出现 4，控制器正常进入系统。"
provenance:
  issue: "#7194"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Stäubli CS8 控制器开机后七段显示从 5 变为 4。

## Root Cause

七段显示 4 = Amplifier fault：J112 接插件 3-4 脚 DF 触点断开（放大器故障反馈）。

## Fix

检查放大器与 J112 连接、DF 触点回路；可在示教器 Control Panel → Controller Status 查看段码含义。

来源: https://www.robot-forum.com/robotforum/thread/49313-staubli-cs8-help/
去重说明: 采集自 robot-forum.com 公开讨论贴，CS8 段码诊断。

## Verification

修复 J112/DF 回路后开机，七段显示不再出现 4，控制器正常进入系统。
