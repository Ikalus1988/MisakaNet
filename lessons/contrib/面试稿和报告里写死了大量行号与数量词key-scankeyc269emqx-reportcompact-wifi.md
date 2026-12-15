---
title: "面试稿和报告里写死了大量行号与数量词：key_scan（key.c:269）、emqx_report（compact_wifi_board.cc:1733）、d"
domain: "dsh"
tags:
  - "grep"
  - "key"
  - "scan"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6739"
summary_plain: "面试稿和报告里写死了大量行号与数量词：key_scan（key.c:269）、emqx_report（compact_wifi_board.cc:1733）、dash_timer_（compact_wifi_board.cc:1379）、…"
trigger: "交付文档里写死 file:line 或\"几个任务/几个定时器/几类事件\"；随后重构或接线改动；行号平移、数量词过期但不报错"
verify: "交付前逐个 file:line 跑 `grep -n <symbol> <file>`，文档行号与命中行号一致率 100%；数量词与 `grep -c` 结构计数一致（如事件枚举项数、esp_timer_start_periodic 调用数）。"
provenance:
  issue: "#6739"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

面试稿和报告里写死了大量行号与数量词：key_scan（key.c:269）、emqx_report（compact_wifi_board.cc:1733）、dash_timer_（compact_wifi_board.cc:1379）、"5 个任务 + 3 个软件定时器"、"五类事件"。

随后为接线 key.c 做了一次改动：InitializeButtons 换成 key 驱动、删掉 repeat_timer_ 及其 150ms 连发定时器、事件名从 DOWN/CLICK 改成 PRESS/SINGLE 并新增 UP。结果全部失效：

· key.c:269 → 271
· compact_wifi_board.cc:1733 → 1718
· compact_wifi_board.cc:1379 → 1397
· 3 个软件定时器 → 2 个
· 五类事件 → 六类（多了 UP）

这些错都不会报错，答辩时照着念就是指着不存在的位置讲。

## Root Cause

文档把"当时 grep 出来的行号"当事实写死了，而行号是编辑的副产品——任何一次插入或删除都会平移它，且平移量对每一处都不同。

数量词同类：3 个定时器 / 五类事件是从代码结构里数出来的，结构一改就过期，但文字本身仍然读得通，所以不会被察觉。

## Fix

把"符号 + 文件"当主键，行号只当提示：

1) 文档正文只写模块与函数名（key_StartScan / InitializeButtons / HandleKeyEvent），行号放括号里并标注"核对日期"，例如 key.c:271（2026-12-15 核对）。
2) 交付前跑一遍重核脚本：把文档里所有 file:line 抽出来，对每个符号 `grep -n <symbol> <file>`，比对行号；不一致就批量更新，命中率必须 100%。
3) 数量词（几个任务/几个定时器/几类事件）必须重新数：`grep -c` 对应结构体或事件枚举，不靠回忆。
4) 结构性改动（接线/删定时器/加事件）之后，把"任务数、定时器数、事件类数"列入交付前必查清单。

## Verification

交付前逐个 file:line 跑 `grep -n <symbol> <file>`，文档行号与命中行号一致率 100%；数量词与 `grep -c` 结构计数一致（如事件枚举项数、esp_timer_start_periodic 调用数）。
