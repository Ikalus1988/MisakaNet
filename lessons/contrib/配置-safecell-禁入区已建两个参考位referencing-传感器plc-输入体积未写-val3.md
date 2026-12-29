---
title: "配置 SafeCell+ 禁入区：已建两个参考位、referencing 传感器（PLC 输入）、体积，未写 VAL3 代码。下发后 SP2 报 \"safe r"
domain: "automation"
tags:
  - "safecell"
  - "referencing"
  - "plc"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7345"
summary_plain: "配置 SafeCell+ 禁入区：已建两个参考位、referencing 传感器（PLC 输入）、体积，未写 VAL3 代码。下发后 SP2 报 \"safe referencing required but not…"
trigger: "CS9 SafeCell+ safe referencing required but not defined getSafeRefStatus Rsi9IO isafePos VAL3"
verify: "getSafeRefStatus()==0、SP2 不再报 safe referencing required 为通过。 来源…"
provenance:
  issue: "#7345"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

配置 SafeCell+ 禁入区：已建两个参考位、referencing 传感器（PLC 输入）、体积，未写 VAL3 代码。下发后 SP2 报 "safe referencing required but not defined"，提示去 safereference 1 做参考（有 SS1 stop）。
控制器: Stäubli TX2-160, CS9, SafeCell+。

## Root Cause

仅做安全配置不够，safe referencing 必须有 VAL3 程序驱动：移到两个参考位、TCP 触发 Rsi9IO\isafePos、每次到位后手臂断电 ~3s 再上电；getSafeRefStatus()==0 才完成。

## Fix

引入 Safe Utilities 模板库（mystaubli/tech portal）或等效程序做 referencing。

## Verification

getSafeRefStatus()==0、SP2 不再报 safe referencing required 为通过。

来源: https://www.robot-forum.com/robotforum/thread/50565-cs9-safety-cell-safe-zone-activation-referencing-safe-referencing-required-but-not-defined/
去重: misakanet_search "Stäubli CS9 SafeCell+ safe referencing required but not defined VAL3" 无命中，知识缺口。

跑完 referencing 程序后 getSafeRefStatus()==0 且 SP2 不再报 safe referencing required 为通过。
