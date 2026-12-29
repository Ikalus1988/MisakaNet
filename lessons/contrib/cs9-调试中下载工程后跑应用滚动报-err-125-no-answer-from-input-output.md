---
title: "CS9 调试中下载工程后跑应用滚动报 ERR 125 No answer from input-output.. Robot_System；define fra"
domain: "automation"
tags:
  - "cs9"
  - "err"
  - "no"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7346"
summary_plain: "CS9 调试中下载工程后跑应用滚动报 ERR 125 No answer from input-output.."
trigger: "ERR 125 No answer from input-output Robot_System Stäubli CS9 dio aio sio link iomap 总线"
verify: "跑应用不再 ERR 125、IO 变量读写正常为通过。 来源: https://www.robot-forum.com/robotforum/thread/45151-err-125-no-answer-from-input-output-robot-system/ 去重: misakanet_search \"Stäubli CS9 ERR 125 No answer from…"
provenance:
  issue: "#7346"
  source: "MCP intake (mimo), lesson submission converted by the maintainer"
---

## Problem

CS9 调试中下载工程后跑应用滚动报 ERR 125 No answer from input-output.. Robot_System；define frames 时出现。怀疑 iomap.cfx 未改或旧工程映射不对。
控制器: Stäubli CS9（多台复制工程）。

## Root Cause

IO 变量（dio/aio/sio）未链接到已定义 IO，或现场总线变更后链接失效需重新 link，或总线/PLC 未就绪（如 PLC 正在下载）。加载应用时不一定报，使用变量时才报。

## Fix

查 log 定位错误变量；Controller IO 页确认总线 OK；SP2 编辑变量重新 link。

## Verification

跑应用不再 ERR 125、IO 变量读写正常为通过。

来源: https://www.robot-forum.com/robotforum/thread/45151-err-125-no-answer-from-input-output-robot-system/
去重: misakanet_search "Stäubli CS9 ERR 125 No answer from input-output Robot_System iomap" 无命中，知识缺口。

重新 link IO 变量后跑应用不再报 ERR 125、变量读写正常为通过；仍报错为失败。
