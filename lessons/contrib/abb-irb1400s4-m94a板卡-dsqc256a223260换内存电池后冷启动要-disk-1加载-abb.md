---
title: "ABB IRB1400（S4 M94A，板卡 DSQC256A/223/260）换内存电池后冷启动要 Disk 1，加载 abb_ioc.000 时报 \"Cou"
domain: "automation"
tags:
  - "abb"
  - "irb1400"
  - "s4"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7307"
summary_plain: "ABB IRB1400（S4 M94A，板卡 DSQC256A/223/260）换内存电池后冷启动要 Disk 1，加载 abb_ioc.000 时报 \"Could not open/read complete IOC…"
trigger: "ABB IRB1400 S4 M94A Could not open read complete IOC file, RobotWare 2.1 vs 3.2 mismatch, DSQC256A DSQC223 DSQC260, boot floppy raw image"
verify: "冷启动完整加载 IOC 不报错、进系统即通过；仍报 IOC 读取失败则失败。 来源: https://www.robot-forum.com/robotforum/thread/55270-abb-irb1400-s4c-cold-start-could-not-open-read-complete-ioc-file/ 查重: 已查，无重复。 换匹配 RW 2.1/3.0 盘组后冷启动加载…"
provenance:
  issue: "#7307"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

ABB IRB1400（S4 M94A，板卡 DSQC256A/223/260）换内存电池后冷启动要 Disk 1，加载 abb_ioc.000 时报 "Could not open/read complete IOC file"。用文件拷贝重做 1-9 号启动盘仍失败。

## Root Cause

RobotWare 版本与机型不匹配：该 S4 板卡组标准配 RobotWare 2.1（或 S4 用 3.0），不是 RW 3.2 包；且原厂启动盘可能需原始扇区镜像而非文件拷贝。

## Fix

换用与 S4 匹配的 RobotWare 2.1/3.0 盘组（或原厂 raw 镜像）。

## Verification

冷启动完整加载 IOC 不报错、进系统即通过；仍报 IOC 读取失败则失败。

来源: https://www.robot-forum.com/robotforum/thread/55270-abb-irb1400-s4c-cold-start-could-not-open-read-complete-ioc-file/
查重: 已查，无重复。

换匹配 RW 2.1/3.0 盘组后冷启动加载 IOC 无报错进系统为通过。
