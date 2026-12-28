---
title: "Stäubli CS8C 控制器七段数码管显示 U，无法正常运行。 Root Cause 双通道急停回路接线不正确（仅通道1触发）或示教器急停未复位。 Fix"
domain: "automation"
tags:
  - "st"
  - "ubli"
  - "cs8c"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7139"
summary_plain: "Stäubli CS8C 控制器七段数码管显示 U，无法正常运行。"
trigger: "CS8C 7-segment U error dual channel E-stop UESB Stäubli"
verify: "双通道接线正确并复位急停后，开机七段显示不再出现 U。"
provenance:
  issue: "#7139"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

Stäubli CS8C 控制器七段数码管显示 U，无法正常运行。

## Root Cause

双通道急停回路接线不正确（仅通道1触发）或示教器急停未复位。

## Fix

按手册正确连接双通道急停（UE1/UE2），必要时复位示教器清错。Thread is Resolved。

来源: https://www.robot-forum.com/robotforum/thread/12438-cs8c-error-codes-u-on-the-7-segment-display/
去重说明: 采集自 robot-forum.com 公开讨论贴，CS8C 经典故障。

## Verification

双通道接线正确并复位急停后，开机七段显示不再出现 U。
