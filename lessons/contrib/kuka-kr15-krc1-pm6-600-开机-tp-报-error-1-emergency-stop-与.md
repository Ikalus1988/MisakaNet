---
title: "KUKA KR15 + KRC1 PM6-600 开机 TP 报 Error 1 \"Emergency Stop\" 与 Error 200 \"Unprepare"
domain: "fanuc"
tags:
  - "kuka"
  - "kr15"
  - "krc1"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7134"
summary_plain: "KUKA KR15 + KRC1 PM6-600 开机 TP 报 Error 1 \"Emergency Stop\" 与 Error 200 \"Unprepared Adaptation\"。"
trigger: "KRC1 PM6-600 Error 1 Emergency Stop Error 200 Unprepared Adaptation X11 jumper"
verify: "修正 X11 跳线后冷启动，TP 不再报 Error 1/200，驱动使能正常。"
provenance:
  issue: "#7134"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

KUKA KR15 + KRC1 PM6-600 开机 TP 报 Error 1 "Emergency Stop" 与 Error 200 "Unprepared Adaptation"。

## Root Cause

X11 接线/跳线不正确，导致 E-stop 回路与 Unprepared Adaptation 同时报警。

## Fix

检查并修正 X11 跳线后，Error 1 & 200 消失，驱动可正常上电。

来源: https://www.robot-forum.com/robotforum/thread/54319-kuka-krc1-error-1-200-emergency-stop-unprepared-adaptation/
去重说明: 采集自 robot-forum.com 公开讨论贴，KRC1 老控制器启动故障。

## Verification

修正 X11 跳线后冷启动，TP 不再报 Error 1/200，驱动使能正常。
