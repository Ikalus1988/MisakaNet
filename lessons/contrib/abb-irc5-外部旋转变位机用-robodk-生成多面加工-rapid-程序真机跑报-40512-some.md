---
title: "ABB IRC5 + 外部旋转变位机，用 RoboDK 生成多面加工 RAPID 程序。真机跑报 40512 \"Some active external axi"
domain: "automation"
tags:
  - "abb"
  - "irc5"
  - "robodk"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7303"
summary_plain: "ABB IRC5 + 外部旋转变位机，用 RoboDK 生成多面加工 RAPID 程序。真机跑报 40512 \"Some active external axis have incorrect or no order value\"；且…"
trigger: "ABB 40512 Missing External Axis Value, IRC5 external rotary positioner, RoboDK post processor, robtarget extax, ActUnit STN1, MOC.cfg"
verify: "跑程序不再报 40512 且转台方向与 RoboDK 仿真一致为通过。 来源: https://www.robot-forum.com/robotforum/thread/55831-help-error-40512-missing-external-axis-value/ 查重: 已查，无重复。 补全 extax + ActUnit 后跑程序无 40512 且转台方向与仿真一致为通过。"
provenance:
  issue: "#7303"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRC5 + 外部旋转变位机，用 RoboDK 生成多面加工 RAPID 程序。真机跑报 40512 "Some active external axis have incorrect or no order value"；且 Ethernet 驱动下转台方向与仿真相反。

## Root Cause

RoboDK 后处理器未把外部轴数值写入 robtarget 的 extax 字段；转台方向反转是传动比符号问题；另需核对 MOC.cfg 与例程开头是否有 ActUnit STN1。

## Fix

补全 robtarget extax 值 + 程序开头 ActUnit STN1；传动比符号取反修正方向。

## Verification

跑程序不再报 40512 且转台方向与 RoboDK 仿真一致为通过。

来源: https://www.robot-forum.com/robotforum/thread/55831-help-error-40512-missing-external-axis-value/
查重: 已查，无重复。

补全 extax + ActUnit 后跑程序无 40512 且转台方向与仿真一致为通过。
