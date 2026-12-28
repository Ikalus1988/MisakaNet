---
title: "Stäubli CS8C 控制器无法启动，七段显示 E，需重装主软件。 Root Cause 控制器主软件损坏，需从底层恢复（CS8C 运行 VxWorks）。"
domain: "automation"
tags:
  - "st"
  - "ubli"
  - "cs8c"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7179"
summary_plain: "Stäubli CS8C 控制器无法启动，七段显示 E，需重装主软件。"
trigger: "CS8C VxWorks serial val3 starc update boot software restore E display"
verify: "串口连 VxWorks 配 IP 并更新 val3/starc 后，控制器正常启动，七段显示不再为 E。"
provenance:
  issue: "#7179"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Stäubli CS8C 控制器无法启动，七段显示 E，需重装主软件。

## Root Cause

控制器主软件损坏，需从底层恢复（CS8C 运行 VxWorks）。

## Fix

通过串口连接 VxWorks 底层 → 分配 IP → 执行 val3 / starc 更新。原帖引 CS8C 手册 8.7.4 节。

来源: https://www.robot-forum.com/robotforum/thread/55366-help-to-upgrade-the-software/
去重说明: 采集自 robot-forum.com 公开讨论贴，CS8C 软件恢复路径。

## Verification

串口连 VxWorks 配 IP 并更新 val3/starc 后，控制器正常启动，七段显示不再为 E。
