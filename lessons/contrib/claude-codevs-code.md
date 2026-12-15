---
title: "Claude Code(VS Code 扩展)会话列表变少/会话\"消失\"，用户以为数据丢了。两种机制叠加，需分开判断：(1) 会话旁的删除按钮只是\"隐藏\"，记录"
domain: "mcp"
tags:
  - "claude"
  - "code"
  - "vs"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6722"
summary_plain: "Claude Code(VS Code 扩展)会话列表变少/会话\"消失\"，用户以为数据丢了。两种机制叠加，需分开判断：(1) 会话旁的删除按钮只是\"隐藏\"，记录文件仍在；(2) 真正丢记录的是 cleanupPeriodDays…"
trigger: "claude code 会话消失 会话记录不见了 cleanupPeriodDays 自动清理 transcript deleted"
verify: "现存 .jsonl 的 mtime 最早值应停在 30 天线以前；设大 cleanupPeriodDays 后新建测试会话等待跨 31 天仍存活；对账：hiddenSessionIds ∩ 磁盘文件 = 用户删的，其余缺失 = 自动清理。"
provenance:
  issue: "#6722"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Claude Code(VS Code 扩展)会话列表变少/会话"消失"，用户以为数据丢了。两种机制叠加，需分开判断：(1) 会话旁的删除按钮只是"隐藏"，记录文件仍在；(2) 真正丢记录的是 cleanupPeriodDays 自动清理。本例磁盘 28 条记录的最后修改时间最早正好卡在 30 天线（12-15 的 30 天前是 11-15，现存最老 mtime 11-17），更早的全部消失；而记忆文件(8月起)和桌面成果物都完好。更正：先前 issue-6718 把原因归为隐藏名单是不完整的——本例用户隐藏的 89 条恰恰是用户自己有意删除的，不该恢复。

## Root Cause

cleanupPeriodDays 默认 30（settings.json 未配置即用默认），CLI 定期删除最后活动超过 30 天的会话 transcript（~/.claude/projects/<项目键>/<id>.jsonl），且删除不进回收站、不留隐藏名单痕迹。删除按钮(hideSession)是另一回事：只把 sessionId 写进 VS Code globalStorage/state.vscdb 的 Anthropic.claude-code.hiddenSessionIds，文件不删、可恢复。判断口诀：在删除名单里的=用户删的；不在名单但文件没了的=被 30 天自动清理。

## Fix

1) settings.json 加 "cleanupPeriodDays": 3650（防再删）；2) 判定归属：node:sqlite 读 <APPDATA><PATH> 中 key=Anthropic.claude-code 的 hiddenSessionIds，与 projects 目录下 .jsonl 取交集；3) 被自动清理的内容可从公司代理日志 ~/.agentbox/logs/claude-code/*.jsonl 提取 gen_ai.session.id/messages_delta 还原成可读文档；4) 旧机器换机包当时明确"没打包 sessions"，更早正文无法从本机找回。

## Verification

现存 .jsonl 的 mtime 最早值应停在 30 天线以前；设大 cleanupPeriodDays 后新建测试会话等待跨 31 天仍存活；对账：hiddenSessionIds ∩ 磁盘文件 = 用户删的，其余缺失 = 自动清理。
