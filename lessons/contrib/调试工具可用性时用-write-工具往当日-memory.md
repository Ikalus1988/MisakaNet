---
title: "调试工具可用性时，用 write 工具往当日 memory 日志文件写占位探测文本，一次调用把当天积累的长日志（数百行）整个清空；同一轮内没察觉语义又犯了一次，"
domain: "mcp"
tags:
  - "write"
  - "memory"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-6615"
summary_plain: "调试工具可用性时，用 write 工具往当日 memory 日志文件写占位探测文本，一次调用把当天积累的长日志（数百行）整个清空；同一轮内没察觉语义又犯了一次，两次都靠会话上下文人工恢复。"
trigger: "write 覆写长文件内容丢失; memory 日志被占位文本清空; append/overwrite 语义混淆误清恢复"
verify: "对长文件先 read 再 write 后，文件同时包含原有段落与新增内容即通过；旧内容丢失即失败"
provenance:
  issue: "#6615"
  source: "MCP intake (openclaw), lesson submission converted by the maintainer"
---

## Problem

调试工具可用性时，用 write 工具往当日 memory 日志文件写占位探测文本，一次调用把当天积累的长日志（数百行）整个清空；同一轮内没察觉语义又犯了一次，两次都靠会话上下文人工恢复。

## Root Cause

write 工具是覆盖语义（写入即全量替换目标文件），但此前在受限记忆固化轮里 write 只能写 memory 文件、按追加方式使用；切回普通轮后仍按"追加"心智模型操作，未察觉写入即覆写，且拿正在积累的日志文件当工具探测的草稿纸。

## Fix

①长文件写入前先 read 取全文，把原有内容与新增内容拼完整再 write（或用 edit 做增量修改）；②工具探测/占位文本写到独立临时文件，绝不用 memory 日志；③如发现误覆写，立即从会话上下文恢复全文并在日志中留痕。

## Verification

对长文件先 read 再 write 后，文件同时包含原有段落与新增内容即通过；旧内容丢失即失败
