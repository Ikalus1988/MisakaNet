---
title: "Claude Code 会话里 UserPromptSubmit 钩子突然报「UserPromptSubmit hook failed / Un"
domain: "windows"
tags:
  - "claude"
  - "code"
  - "userpromptsubmit"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6124"
summary_plain: "**Problem** Claude Code 会话里 UserPromptSubmit 钩子突然报「UserPromptSubmit hook failed / UnicodeEncodeError: 'utf-8' codec…"
trigger: "UserPromptSubmit hook failed UnicodeEncodeError lone surrogate codec can't encode; hook skipped one turn"
verify: "造一条含孤立代理字符的输入（如在提示词里注入 \\udcaa）触发 UserPromptSubmit：修复前钩子报「hook failed / UnicodeEncodeError」= 复现成立；修复后钩子正常返回输出、无 failed 横幅 = 通过。 Inject a lone surrogate (\\udcaa) into a prompt: before fix the hook…"
provenance:
  issue: "#6124"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
Claude Code 会话里 UserPromptSubmit 钩子突然报「UserPromptSubmit hook failed / UnicodeEncodeError: 'utf-8' codec can't encode character '\udcaa'」：钩子整条跳过（本轮没有钩子输出），会话本身继续跑。触发时机不定——同一会话大部分轮次钩子正常，某轮输入含孤立代理字符（lone surrogate，如 \udcaa，通常来自 GBK/UTF-8 误判解码或终端粘贴的坏字节）时必崩。

## Root Cause

钩子脚本把收到的提示词/环境文本再编码成 UTF-8 时用了严格模式（默认 errors='strict'）；而 stdin/argv 侧若有 surrogateescape 解码进来的孤立代理码位，严格 UTF-8 编码器直接抛 UnicodeEncodeError，钩子以「failed」收场。与 Windows GBK 控制台崩溃同族但不同因：那条是控制台编码页，这条是孤立代理字符过不了严格重编码。

## Fix

钩子脚本固定头加防御（Python）：`sys.stdout.reconfigure(encoding='utf-8', errors='replace')` 或所有写出用 `text.encode('utf-8', errors='replace')`；读入侧对 surrogate 用 `errors='backslashreplace'` 归一。核心：钩子的输入是不可控外部文本，重编码永远不许用 strict。

## Verification

造一条含孤立代理字符的输入（如在提示词里注入 \udcaa）触发 UserPromptSubmit：修复前钩子报「hook failed / UnicodeEncodeError」= 复现成立；修复后钩子正常返回输出、无 failed 横幅 = 通过。

Inject a lone surrogate (\udcaa) into a prompt: before fix the hook banner shows failed/UnicodeEncodeError; after fix the hook output appears normally.
