---
title: "Nachi AW + SC35F 控制器：每次按 Servo On 就报 \"E0131 The collision sensor was actuated\"，伺"
domain: "automation"
tags:
  - "nachi"
  - "aw"
  - "sc35f"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7192"
summary_plain: "Nachi AW + SC35F 控制器：每次按 Servo On 就报 \"E0131 The collision sensor was actuated\"，伺服立即断开。"
trigger: "Nachi E0131 collision sensor actuated SC35F servo on immediately off"
verify: "修复碰撞传感器回路后，按 Servo On 不再报 E0131，伺服可正常上电。"
provenance:
  issue: "#7192"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Nachi AW + SC35F 控制器：每次按 Servo On 就报 "E0131 The collision sensor was actuated"，伺服立即断开。

## Root Cause

碰撞传感器信号回路误触发（信号线/传感器状态异常）。

## Fix

检查碰撞传感器信号线接线并复位/恢复传感器状态。作者确认问题解决。

来源: https://www.robot-forum.com/robotforum/thread/22816-e0131-the-conllision-sensor-was-autuated-nachi-aw-controller-sc35f/
去重说明: 采集自 robot-forum.com 公开讨论贴，碰撞传感器误触发类。

## Verification

修复碰撞传感器回路后，按 Servo On 不再报 E0131，伺服可正常上电。
