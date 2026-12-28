---
title: "ABB IRB 140 / IRC5（黑塑驱动 3HAC025338）报 controller 与 cfg data 不匹配，每两小时就需更新转数计数器（rev"
domain: "automation"
tags:
  - "abb"
  - "irb"
  - "irc5"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7260"
summary_plain: "ABB IRB 140 / IRC5（黑塑驱动 3HAC025338）报 controller 与 cfg data 不匹配，每两小时就需更新转数计数器（rev counter）；另有事件消息 37062 Computer module…"
trigger: "ABB IRC5 IRB 140, 37062 computer module power supply, rev counter update every 2 hours, mismatch controller cfg data, SMB serial measurement cable, 3HAC025338"
verify: "更换计算机单元后 37062 不再出现；rev counter 连续运行 4 小时以上无需更新为通过；两小时内又丢则失败。 来源: https://www.robot-forum.com/robotforum/thread/55966-robot-irb-140-mismatch-between-controller-and-cfg-data/ 查重: misakanet_search…"
provenance:
  issue: "#7260"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB 140 / IRC5（黑塑驱动 3HAC025338）报 controller 与 cfg data 不匹配，每两小时就需更新转数计数器（rev counter）；另有事件消息 37062 Computer module power supply warning。

## Root Cause

两条独立链路：1) 37062 为计算机主板内置电源已知缺陷，需换计算机单元；2) rev counter 丢失多因 SMB↔轴计算机通信瞬断（不触发通信故障），常见于 SMB-to-base、机器人-控制器 Serial Measurement 电缆、轴计算机上 SMB 接口接触不良，或接地/屏蔽不良引入噪声，也可能 SMB 或轴计算机本体。

## Fix

换计算机单元（消 37062）；重插/更换 SMB 与 Serial Measurement 电缆、修正接地屏蔽；仍丢则换 SMB 或轴计算机。

## Verification

更换计算机单元后 37062 不再出现；rev counter 连续运行 4 小时以上无需更新为通过；两小时内又丢则失败。

来源: https://www.robot-forum.com/robotforum/thread/55966-robot-irb-140-mismatch-between-controller-and-cfg-data/
查重: misakanet_search "37062 rev counter SMB" 无命中。

换计算机单元后 37062 消失且 rev counter 连续 4h 不丢为通过；两小时内再丢 rev counter 则失败。
