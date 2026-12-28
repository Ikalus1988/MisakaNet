---
title: "ABB S4C Plus + IRB 2400：上电后屏幕停留在 \"Startup in progress\" 并持续计数，电源 LED 绿色，CR2032 电池"
domain: "automation"
tags:
  - "abb"
  - "s4c"
  - "plus"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7172"
summary_plain: "ABB S4C Plus + IRB 2400：上电后屏幕停留在 \"Startup in progress\" 并持续计数，电源 LED 绿色，CR2032 电池已测 2.95V 并更换无效。"
trigger: "S4C Plus startup in progress counting corrupt boot image hyperterminal IRB2400"
verify: "执行 boot image 恢复程序后重启，控制器正常进入系统，不再卡在 Startup in progress。"
provenance:
  issue: "#7172"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB S4C Plus + IRB 2400：上电后屏幕停留在 "Startup in progress" 并持续计数，电源 LED 绿色，CR2032 电池已测 2.95V 并更换无效。

## Root Cause

S4C+ 启动镜像损坏（corrupt boot image），导致系统无法完成引导。

## Fix

通过 Hyperterminal 执行 S4C+ corrupt boot image 恢复程序（论坛置顶帖有详细步骤）。

来源: https://www.robot-forum.com/robotforum/thread/40021-abb-s4c-plus-startup-in-progress-and-counting/
去重说明: 采集自 robot-forum.com 公开讨论贴，S4C+ 启动镜像损坏经典故障。

## Verification

执行 boot image 恢复程序后重启，控制器正常进入系统，不再卡在 Startup in progress。
