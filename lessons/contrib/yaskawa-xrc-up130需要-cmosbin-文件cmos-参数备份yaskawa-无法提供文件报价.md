---
title: "Yaskawa XRC + UP130：需要 cmos.bin 文件（CMOS 参数备份），Yaskawa 无法提供文件，报价 $4962 换机型。 Root"
domain: "automation"
tags:
  - "yaskawa"
  - "xrc"
  - "up130"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7249"
summary_plain: "Yaskawa XRC + UP130：需要 cmos.bin 文件（CMOS 参数备份），Yaskawa 无法提供文件，报价 $4962 换机型。"
trigger: "XRC UP130 cmos.bin CMOS parameter maintenance mode basic initialization"
verify: "维护模式初始化或恢复 cmos.bin 后，控制器正常启动且参数正确。"
provenance:
  issue: "#7249"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Yaskawa XRC + UP130：需要 cmos.bin 文件（CMOS 参数备份），Yaskawa 无法提供文件，报价 $4962 换机型。

## Root Cause

XRC 控制器 CMOS 参数丢失/损坏，需 cmos.bin 恢复或从维护模式重新初始化。

## Fix

从维护模式执行 basic initialization；或联系 Yaskawa 获取 cmos.bin。

来源: https://www.robot-forum.com/robotforum/thread/56846-cmos-bin-for-xrc-with-up130/
去重说明: 采集自 robot-forum.com 公开讨论贴，CMOS 参数恢复类。

## Verification

维护模式初始化或恢复 cmos.bin 后，控制器正常启动且参数正确。
