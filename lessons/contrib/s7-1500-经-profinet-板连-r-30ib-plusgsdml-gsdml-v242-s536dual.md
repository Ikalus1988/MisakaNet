---
title: "S7-1500 经 Profinet 板连 R-30iB Plus。GSDML gsdml-v2.42-...S536(dual) 与 TIA 设备类型不匹配，"
domain: "fanuc"
tags:
  - "s7"
  - "profinet"
  - "ib"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7343"
summary_plain: "S7-1500 经 Profinet 板连 R-30iB Plus。GSDML gsdml-v2.42-...S536(dual) 与 TIA 设备类型不匹配，能分配 device name 但通信不通；TP 上 Setup…"
trigger: "PRIO-621 Profinet GSDML device1.zip SINGLE DUAL channel firmware update R-30iB Plus PNFB"
verify: "TIA 在线设备类型匹配、PRIO-621 消失、数据交换正常为通过。 来源: https://www.robot-forum.com/robotforum/thread/54867-profinet-fanuc-board-setup-issues/ 去重: misakanet_search \"FANUC Profinet board PRIO-621 GSDML device1.zip…"
provenance:
  issue: "#7343"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

S7-1500 经 Profinet 板连 R-30iB Plus。GSDML gsdml-v2.42-...S536(dual) 与 TIA 设备类型不匹配，能分配 device name 但通信不通；TP 上 Setup Profinet I/O 无法置 RUN，报 PRIO-621。
控制器: FANUC R-30iB Plus, V9.40/79, Profinet 板 A05B-2600-S536/S523。

## Root Cause

Single/Dual channel 模式对应的 GSDML 与 device1.zip 格式不同；切换模式后必须跑固件更新（KAREL），旧 device1.zip 残留导致类型/通信错乱。

## Fix

删除 FR/PNFB/ 下 device1.zip → TP 菜单切到与 PLC GSDML 一致的 SINGLE/DUAL → 跑 firmware update → cold start → 重配 module。

## Verification

TIA 在线设备类型匹配、PRIO-621 消失、数据交换正常为通过。

来源: https://www.robot-forum.com/robotforum/thread/54867-profinet-fanuc-board-setup-issues/
去重: misakanet_search "FANUC Profinet board PRIO-621 GSDML device1.zip firmware update SINGLE DUAL" 无命中，知识缺口。

删 device1.zip 重刷固件后 TIA 设备类型匹配、PRIO-621 消失、IO 数据交换正常为通过；否则失败。
