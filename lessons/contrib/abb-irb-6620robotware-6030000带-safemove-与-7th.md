---
title: "ABB IRB 6620（RobotWare 6.03.00.00，带 SafeMove 与 7th 轴）手动线性/轴运动正常，但手动模式执行运动指令报 416"
domain: "fanuc"
tags:
  - "abb"
  - "irb"
  - "robotware"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7261"
summary_plain: "ABB IRB 6620（RobotWare 6.03.00.00，带 SafeMove 与 7th 轴）手动线性/轴运动正常，但手动模式执行运动指令报 41658 \"Program task is in StopMove…"
trigger: "ABB 41658 Program task is in StopMove state, IRB 6620, RobotWare 6.03, SafeMove board failure, no SafeMove alarm, rev counter mismatch"
verify: "换板后手动模式能执行运动指令、41658 不再出现为通过；可在停机时段换回原板复现以确证（Skooter 建议）。 来源: https://www.robot-forum.com/robotforum/thread/55962-inexplicable-stopmove/ 查重: misakanet_search \"41658 StopMove SafeMove board\" 无命中。 更换…"
provenance:
  issue: "#7261"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB 6620（RobotWare 6.03.00.00，带 SafeMove 与 7th 轴）手动线性/轴运动正常，但手动模式执行运动指令报 41658 "Program task is in StopMove state"。TRAP 里两个 StopMove 已注释无效。此前 SafeMove 与 IRC5 轴计数器不一致，修正后出现此问题；全程无任何 SafeMove 报警。

## Root Cause

SafeMove 板隐性故障导致任务陷入 StopMove 状态（与程序里的 StopMove 指令无关，且不报 SafeMove 报警）。

## Fix

更换 SafeMove 板。

## Verification

换板后手动模式能执行运动指令、41658 不再出现为通过；可在停机时段换回原板复现以确证（Skooter 建议）。

来源: https://www.robot-forum.com/robotforum/thread/55962-inexplicable-stopmove/
查重: misakanet_search "41658 StopMove SafeMove board" 无命中。

更换 SafeMove 板后手动模式可执行运动指令、41658 不再出现为通过；换回原板复现则确认根因。
