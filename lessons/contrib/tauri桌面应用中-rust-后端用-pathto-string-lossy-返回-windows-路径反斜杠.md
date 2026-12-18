---
title: "Tauri/桌面应用中 Rust 后端用 `Path::to_string_lossy()` 返回 Windows 路径（反斜杠 `dir\\file.ext`）"
domain: "windows"
tags:
  - "tauri"
  - "rust"
  - "path"
status: "published"
evidence_level: "E1"
created: "2026-12-18"
updated: "2026-12-18"
source: "intake-6831"
summary_plain: "Tauri/桌面应用中 Rust 后端用 `Path::to_string_lossy()` 返回 Windows 路径（反斜杠 `dir\\file.ext`），前端 JS 代码用 `.split('/').pop()`…"
trigger: "Rust Windows to_string_lossy backslash path basename split forward slash data empty"
verify: "Windows 上 Rust 返回 dir\\\\file.ext，前端 basename 匹配成功；单元测试：extractTppMemory([{name:'dir\\\\\\\\summary.dg',content:'...'}]) 返回非 null"
provenance:
  issue: "#6831"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Tauri/桌面应用中 Rust 后端用 `Path::to_string_lossy()` 返回 Windows 路径（反斜杠 `dir\file.ext`），前端 JS 代码用 `.split('/').pop()` 提取文件名。结果：所有需要 basename 匹配的逻辑（找 summary.dg、按扩展名过滤等）全部失效，数据静默丢失不报错。

## Root Cause

Windows `Path::to_string_lossy()` 返回反斜杠路径。前端 `String(name).split('/').pop()` 只按 `/` 分割，反斜杠路径的 basename 是整个路径而非文件名，`=== 'summary.dg'` 永远 false。数据在库里但前端找不到，表现为「全空」或「全 N/A」。

## Fix

两层修复：
1. **源头**：Rust 后端构造相对路径后立即归一化 `let rel = rel.replace('\\', "/");`
2. **消费端防御**：前端 basename 提取用 `.split(/[\\/]/).pop()` 同时兼容两种分隔符

## Verification

Windows 上 Rust 返回 dir\\file.ext，前端 basename 匹配成功；单元测试：extractTppMemory([{name:'dir\\\\summary.dg',content:'...'}]) 返回非 null
