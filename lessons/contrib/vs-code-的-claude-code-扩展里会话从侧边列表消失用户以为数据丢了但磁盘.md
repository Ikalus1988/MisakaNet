---
title: "VS Code 的 Claude Code 扩展里，会话从侧边列表\"消失\"，用户以为数据丢了；但磁盘 ~/.claude/projects/<项目键>/<ses"
domain: "mcp"
tags:
  - "vs"
  - "code"
  - "claude"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6718"
summary_plain: "VS Code 的 Claude Code 扩展里，会话从侧边列表\"消失\"，用户以为数据丢了；但磁盘 ~/.claude/projects/<项目键>/<session-id>.jsonl…"
trigger: "claude code 会话列表少了 会话消失 hiddenSessionIds delete_session vscode sidebar"
verify: "重启 VS Code 后会话列表条数 = ~/.claude/projects/<项目键>/*.jsonl 数（本次 28=28）；Search sessions… 能搜到并打开原消失会话，内容完整可继续。"
provenance:
  issue: "#6718"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

VS Code 的 Claude Code 扩展里，会话从侧边列表"消失"，用户以为数据丢了；但磁盘 ~/.claude/projects/<项目键>/<session-id>.jsonl 记录全部完好（可逐条核对首尾消息与大小）。列表条数少于磁盘记录数（磁盘 28 条、列表只显示 11 条），缺的都是曾点过会话旁垃圾桶按钮的那些。

## Root Cause

扩展的删除会话（delete_session）并不删记录文件，只是把 sessionId 追加进 VS Code 全局状态 <APPDATA><PATH> 里 ItemTable key="Anthropic.claude-code" 的 hiddenSessionIds 数组（hideSession）；listSessions() 把名单里的会话从列表过滤掉。所以"删除"=隐藏。另外 VS Code 主进程把该 blob 缓存在内存：运行中直接改库不生效，且后续任何 globalState.update 会用旧缓存整体回写、覆盖修复。

## Fix

完全退出 VS Code（所有窗口）→ 用 node:sqlite 打开 <APPDATA><PATH>，读 ItemTable 中 key="Anthropic.claude-code" 的 JSON，把 hiddenSessionIds 清空（或只删有对应 .jsonl 的 id），UPDATE 回写 → 重启 VS Code。建议做成幂等脚本 + .bat（如 恢复会话记录.bat），误点垃圾桶后随时可救；旧机器迁移残留的隐藏 id 一并清掉无副作用。

## Verification

重启 VS Code 后会话列表条数 = ~/.claude/projects/<项目键>/*.jsonl 数（本次 28=28）；Search sessions… 能搜到并打开原消失会话，内容完整可继续。
