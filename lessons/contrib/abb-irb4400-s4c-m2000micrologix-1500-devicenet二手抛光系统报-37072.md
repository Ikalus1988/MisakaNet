---
title: "ABB IRB4400 + S4C+ M2000（Micrologix 1500, DeviceNet）二手抛光系统：报 37072 battery deple"
domain: "fanuc"
tags:
  - "abb"
  - "irb4400"
  - "s4c"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7190"
summary_plain: "ABB IRB4400 + S4C+ M2000（Micrologix 1500, DeviceNet）二手抛光系统：报 37072 battery depleted，随后出现风扇错误与 37071 等多个报警。"
trigger: "IRB4400 S4C+ 37072 battery depleted 37071 fan contactor M2000"
verify: "换电池并修复风扇后，37072/37071 不再出现，系统正常启动。"
provenance:
  issue: "#7190"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB4400 + S4C+ M2000（Micrologix 1500, DeviceNet）二手抛光系统：报 37072 battery depleted，随后出现风扇错误与 37071 等多个报警。

## Root Cause

S4C+ 系统电池耗尽（37072）导致系统数据丢失/异常；同时风扇故障与接触器异常。作者确认报 37071（非 31071）。

## Fix

更换系统电池并排查风扇/接触器；参考 S4C+ 电池更换流程。

来源: https://www.robot-forum.com/robotforum/thread/56352-irb4400-s4c-m2000-multiple-errors-fans-batteries-contactors-oh-my/
去重说明: 采集自 robot-forum.com 公开讨论贴，S4C+ 电池/风扇多重故障。

## Verification

换电池并修复风扇后，37072/37071 不再出现，系统正常启动。
