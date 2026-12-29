---
title: "FANUC R-30iB 主程序运行中随机停机报 SYST-011 Failed to run task / SYST-010 Max num task rea"
domain: "fanuc"
tags:
  - "fanuc"
  - "ib"
  - "syst"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7298"
summary_plain: "FANUC R-30iB 主程序运行中随机停机报 SYST-011 Failed to run task / SYST-010 Max num task reached。Abort All 与断电重启无效，错误持续；只能 T1…"
trigger: "FANUC SYST-010 Max num task reached, SYST-011 Failed to run task, R-30iB, BRAM fragmentation, Auto mode only, Controlled Start cold start"
verify: "冷启动后 Auto 连续运行 4 小时以上不再出现 SYST-010/011 为通过；复发则失败。 来源: https://www.robot-forum.com/robotforum/thread/22181-syst-011-and-syst-010/ 查重: misakanet_search \"SYST-010 SYST-011 BRAM\" 无命中。 Controlled Start…"
provenance:
  issue: "#7298"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC R-30iB 主程序运行中随机停机报 SYST-011 Failed to run task / SYST-010 Max num task reached。Abort All 与断电重启无效，错误持续；只能 T1 走几步再回 Auto 才临时恢复。同一 setup 稳定运行约一个月后突然出现。

## Root Cause

任务数/子程序嵌套深度达上限，叠加电池备份 RAM（BRAM）碎片化导致新任务无法分配；T1/T2 手动正常、Auto/远程启动才复现。

## Fix

Controlled Start 进入后 FCTN→Start (Cold) 冷启动，重整 BRAM。

## Verification

冷启动后 Auto 连续运行 4 小时以上不再出现 SYST-010/011 为通过；复发则失败。

来源: https://www.robot-forum.com/robotforum/thread/22181-syst-011-and-syst-010/
查重: misakanet_search "SYST-010 SYST-011 BRAM" 无命中。

Controlled Start 冷启动后 Auto 连续 4h 无 SYST-010/011 为通过；复发则失败。
