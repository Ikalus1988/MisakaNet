---
title: "Mitsubishi RV-6S + CR2B-547 控制器：CN100 数字 IO 输出无法驱动外部设备。 Root Cause Mitsubishi 机器"
domain: "automation"
tags:
  - "mitsubishi"
  - "rv"
  - "cr2b"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7188"
summary_plain: "Mitsubishi RV-6S + CR2B-547 控制器：CN100 数字 IO 输出无法驱动外部设备。"
trigger: "Mitsubishi CR2B digital IO sink source COM polarity CN100"
verify: "改正极性后，示教器 I/O 监视画面信号位随外部动作 0→1 正确变化。"
provenance:
  issue: "#7188"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Mitsubishi RV-6S + CR2B-547 控制器：CN100 数字 IO 输出无法驱动外部设备。

## Root Cause

Mitsubishi 机器人 I/O 模块分 Sink/Source 两种类型：Sink 型 COM 接 +24V、输入接 0V 导通；Source 型 COM 接 0V、输入接 +24V 导通。极性接反则信号无法识别。0V 是电源负极而非保护地。

## Fix

核对模块型号与接线图确认 Sink/Source 类型，改正 COM/信号极性；用示教器 I/O 监视画面验证位状态 0→1 变化。

来源: https://www.robot-forum.com/robotforum/thread/55326-io-trouble-with-an-cr2b-574-robot-controller/
去重说明: 采集自 robot-forum.com 公开讨论贴，I/O 模块极性类。

## Verification

改正极性后，示教器 I/O 监视画面信号位随外部动作 0→1 正确变化。
