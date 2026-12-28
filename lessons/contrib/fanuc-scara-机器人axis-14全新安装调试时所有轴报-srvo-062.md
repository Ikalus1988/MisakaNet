---
title: "FANUC SCARA 机器人（axis 1–4）全新安装调试时，所有轴报 SRVO-062 BZAL（零点标定数据丢失）。 Root Cause 编码器电池在"
domain: "fanuc"
tags:
  - "fanuc"
  - "scara"
  - "axis"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7171"
summary_plain: "FANUC SCARA 机器人（axis 1–4）全新安装调试时，所有轴报 SRVO-062 BZAL（零点标定数据丢失）。"
trigger: "SRVO-062 BZAL encoder battery dead remaster SCARA all axes"
verify: "重新零点标定并复位后，SRVO-062 不再出现，各轴可正常使能运行。"
provenance:
  issue: "#7171"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

FANUC SCARA 机器人（axis 1–4）全新安装调试时，所有轴报 SRVO-062 BZAL（零点标定数据丢失）。

## Root Cause

编码器电池在断电期间耗尽或被断开，导致所有轴编码器计数丢失（BZAL = battery zero absolute lost）。

## Fix

重新进行零点标定（remaster）并校准各轴，然后复位报警。

来源: https://www.robot-forum.com/robotforum/thread/46424-srvo-062-bzal-alarm-group-1-axis-1-4-new-scara-robot/
去重说明: 采集自 robot-forum.com 公开讨论贴，编码器电池/零点丢失经典故障。

## Verification

重新零点标定并复位后，SRVO-062 不再出现，各轴可正常使能运行。
