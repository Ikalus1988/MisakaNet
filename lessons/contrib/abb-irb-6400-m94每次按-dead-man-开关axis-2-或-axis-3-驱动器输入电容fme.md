---
title: "ABB IRB 6400 + M94：每次按 dead-man 开关，Axis 2 或 Axis 3 驱动器输入电容（FME 261KE）烧毁。 Root Ca"
domain: "automation"
tags:
  - "abb"
  - "irb"
  - "m94"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7193"
summary_plain: "ABB IRB 6400 + M94：每次按 dead-man 开关，Axis 2 或 Axis 3 驱动器输入电容（FME 261KE）烧毁。"
trigger: "IRB6400 M94 drive capacitor burnout FME 261KE dead-man axis 2 3"
verify: "修复后按 dead-man 开关多次，电容不再烧毁，机器人可正常使能。"
provenance:
  issue: "#7193"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB 6400 + M94：每次按 dead-man 开关，Axis 2 或 Axis 3 驱动器输入电容（FME 261KE）烧毁。

## Root Cause

驱动器输入电容重复烧毁，指向驱动板（DSQC236T？）或输入电压异常。

## Fix

验证三相输入电压是否正常，检查驱动板电容规格。

来源: https://www.robot-forum.com/robotforum/thread/56323-abb-irb-6400-m94-robot-drive-capacitor-burnout/
去重说明: 采集自 robot-forum.com 公开讨论贴。

## Verification

修复后按 dead-man 开关多次，电容不再烧毁，机器人可正常使能。
