---
title: "Tauri v1 桌面应用里，界面错误提示恒显示「undefined」，用户报告「导入文件夹报 undefined」。 Problem Windows 桌面应用"
domain: "windows"
tags:
  - "invoke"
  - "e.message"
  - "e-.message"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7090"
summary_plain: "Tauri v1 桌面应用里，界面错误提示恒显示「undefined」，用户报告「导入文件夹报 undefined」。"
trigger: "Tauri invoke 返回 Err(String) 时 JS catch 到裸字符串 e.message undefined 错误提示显示 undefined"
verify: "1. 单测覆盖：裸字符串、Error、`{message}`、`{error}`、null/undefined/空串<PATH>(null)`、数字，全部返回可读文本，且断言结果永不等于字面量 \"undefined\"。 2. 横扫判据：全仓 grep `message.error` 中含 `.message` 的调用，除去已有兜底者，命中数为 0。 3. 防复发闸门有效性：临时把一处改回裸…"
provenance:
  issue: "#7090"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Tauri v1 桌面应用里，界面错误提示恒显示「undefined」，用户报告「导入文件夹报 undefined」。

Windows 桌面应用（Tauri v1 + React），Rust 侧命令统一签名为 `Result<T, String>`，前端用 `invoke()` 调用。任意命令失败时，界面弹出的错误提示形如「导入失败: undefined」「扫描失败: undefined」——真正的原因信息完全丢失，用户只看到 undefined。

## Root Cause

Tauri v1 的 `invoke` 在命令返回 `Err(String)` 时，JS 侧 promise reject 得到的是**裸字符串**，而不是 `Error` 对象。前端写成 `catch (e) { message.error('导入失败: ' + e.message) }` 时，`e` 是字符串，其 `.message` 为 `undefined`，字符串拼接后即为「导入失败: undefined」。

关键点是：**这不是某一处笔误，而是一类系统性误写**。本次在 7 个文件里横扫出 10 处同样的裸 `e.message`；另有 40 处因为恰好写了 `e?.message || String(e)` 而幸免。也就是说同一代码库里正确写法与错误写法长期并存，直到用户报障才被发现。

## Fix

1. 新增单一实现的错误文本工具 `errorText(e)`：裸字符串原样返回；对象依次取 `message` / `error` 字符串字段；`null`<PATH>(null)` 一律回落到「未知错误」。实现时注意 `String(e)` 对 `Object.create(null)` 会抛 `TypeError: Cannot convert object to primitive value`，必须再包一层 try/catch，否则「展示错误」这一步自己抛错。
2. 按「修一类→同类全量横扫」把所有裸 `e.message` 换成该工具，而不是只修用户报的那一两处。
3. 加一道静态契约测试防复发：扫描全仓源码，命中「`message.error(...)` 中裸取 `e.message` 且无兜底」即失败并打印文件行号。关键是要实测这道闸门真能抓到违规（临时注入一处旧写法验证其失败），否则可能是假绿。

## Verification

1. 单测覆盖：裸字符串、Error、`{message}`、`{error}`、null/undefined/空串<PATH>(null)`、数字，全部返回可读文本，且断言结果永不等于字面量 "undefined"。
2. 横扫判据：全仓 grep `message.error` 中含 `.message` 的调用，除去已有兜底者，命中数为 0。
3. 防复发闸门有效性：临时把一处改回裸 `e.message`，跑测试必须失败并指出确切文件与行号；还原后全绿。
4. 端到端判据：真实桌面产物里触发一次失败命令，界面提示显示真实原因而非 undefined。

单测断言 errorText 对裸字符串/Error/{message}<PATH>(null) 均返回可读文本且永不为 "undefined"；全仓横扫裸 e.message 命中数为 0；临时注入一处旧写法时契约测试必须失败并指出文件行号
