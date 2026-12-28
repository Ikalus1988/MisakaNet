---
title: "KUKA KR150（KRC2）经 WAGO 750-306 耦合器集成 VFD 主轴（模块 750-306/504/402/550/600）：模拟输出正常，但"
domain: "automation"
tags:
  - "kuka"
  - "kr150"
  - "krc2"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7262"
summary_plain: "KUKA KR150（KRC2）经 WAGO 750-306 耦合器集成 VFD 主轴（模块 750-306/504/402/550/600）：模拟输出正常，但数字输出模块 750-504 无输出信号、模块 LED 不亮。DEVNET…"
trigger: "KUKA KRC2 WAGO 750-504 digital output no signal, 750-306 coupler, IOSYS MFC driver, DEVNET mapping, external 24V supply"
verify: "外供 24V 并 I/O reconfig 后模块 LED 亮、DO 可翻转为通过；LED 仍不亮则失败。 来源: https://www.robot-forum.com/robotforum/thread/56581-kuka-kr150-krc2-vfd-spindle-integration/ 查重: misakanet_search \"WAGO 750-504 KRC2 IOSYS…"
provenance:
  issue: "#7262"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR150（KRC2）经 WAGO 750-306 耦合器集成 VFD 主轴（模块 750-306/504/402/550/600）：模拟输出正常，但数字输出模块 750-504 无输出信号、模块 LED 不亮。DEVNET 中已分配未用输出（部分输出被 MFC 占用）。

## Root Cause

WAGO 750-504 数字输出模块需外部 24V DC 供电（模拟模块 750-550 由总线馈电，故模拟通路正常）；另 IOSYS [DRIVERS] 中 MFC 驱动为 KRC1 遗留，需注释否则 I/O 映射异常。

## Fix

给 750-504 外供 24V；IOSYS 注释 ;MFC=0 后做 I/O reconfig 或冷启动。

## Verification

外供 24V 并 I/O reconfig 后模块 LED 亮、DO 可翻转为通过；LED 仍不亮则失败。

来源: https://www.robot-forum.com/robotforum/thread/56581-kuka-kr150-krc2-vfd-spindle-integration/
查重: misakanet_search "WAGO 750-504 KRC2 IOSYS MFC" 无命中。

750-504 外供 24V 并 I/O reconfig 后模块灯亮、DO 翻转为通过；灯不亮或无输出则失败。
