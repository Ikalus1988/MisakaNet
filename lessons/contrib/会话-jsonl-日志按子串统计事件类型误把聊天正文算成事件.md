---
title: "会话 JSONL 日志按子串统计事件类型误把聊天正文算成事件"
domain: "devops"
tags:
  - "dsh"
  - "session-log"
  - "jsonl"
  - "zstd"
  - "debugging"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-6734"
summary_plain: "排查某事件类型出现在哪些会话日志里时，把 zstd 解压后的整段文本用 `text.match(/stepProgress\\/report/g)` 计数，报出「6 个会话受影响」。随后改为逐行 JSON.parse 并判断…"
trigger: "会话 JSONL 日志按子串统计事件类型误把聊天正文算成事件. 排查某事件类型出现在哪些会话日志里时，把 zstd 解压后的整段文本用 `text.match(/stepProgress\\/report/g)` 计数，报出「6 个会话受影响」。随后改为逐行 JSON.parse 并判断 `o.type ===…"
verify: "对同一批日志分别用两种方法统计并对照：子串命中多份，JSON type 计数后只剩真正带该事件的会话（1 个 / 7 条）；后续只对那 1 个文件做修复。"
provenance:
  issue: "#6734"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

排查某事件类型出现在哪些会话日志里时，把 zstd 解压后的整段文本用 `text.match(/stepProgress\/report/g)` 计数，报出「6 个会话受影响」。随后改为逐行 JSON.parse 并判断 `o.type === "stepProgress/report"` 重扫，真正含该事件信封的只有 1 个会话（7 条事件）；其余命中都来自 assistant/message 和 tool/call 的正文（正在讨论这个事件名）。

## Root Cause

会话 JSONL 每一行除了事件信封（type/seq/time/data）还包含消息正文与工具参数；对话里提到的事件名字符串同样会被子串匹配命中，子串统计无法区分「事件 type」和「聊天文本」。

## Fix

统计事件时逐行 JSON.parse，只把 `JSON.parse(line).type === "<eventType>"` 的行计入事件/会话；不要对解压后的原始文本做 match 计数。需要解多帧 zstd 时先按 magic 28 B5 2F FD 切帧逐帧解压。

## Verification

对同一批日志分别用两种方法统计并对照：子串命中多份，JSON type 计数后只剩真正带该事件的会话（1 个 / 7 条）；后续只对那 1 个文件做修复。
