---
title: "JavaScript/TypeScript 中 `for...of` 循环内调用 async 函数（如 IPC/文件转换），若循环体抛异常且未包 try-cat"
domain: "mcp"
tags:
  - "for...of"
  - "console.log"
  - "setstate"
status: "published"
evidence_level: "E1"
created: "2026-12-22"
updated: "2026-12-22"
source: "intake-6888"
summary_plain: "JavaScript/TypeScript 中 `for...of` 循环内调用 async 函数（如 IPC/文件转换），若循环体抛异常且未包 try-catch，循环**静默中断**——后续项不处理，循环后的代码（如…"
trigger: "async for of loop exception silent stop partial results empty table no error"
verify: "构造含 1 条脏数据的数组跑循环，try-catch 版本返回其余 N-1 条结果且无未捕获异常；无 try-catch 版本返回空结果"
provenance:
  issue: "#6888"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

JavaScript/TypeScript 中 `for...of` 循环内调用 async 函数（如 IPC/文件转换），若循环体抛异常且未包 try-catch，循环**静默中断**——后续项不处理，循环后的代码（如 `console.log`/`setState`）永不执行。表现为「部分数据加载后表格为空」，无任何错误提示。

## Root Cause

`for (const x of items) { await process(x) }` 中 `process(x)` 抛异常时，异常向上传播出循环，循环后的代码被跳过。若外层有 `try...finally`（如 `setLoading(false)`），finally 仍执行，但「加载完成」的 setState 不会调用 → UI 显示空表但加载指示器已消失，用户以为「没数据」而非「出错」。

## Fix

循环体内包 try-catch，单条失败不中断整批：
```js
for (const item of items) {
  try { await process(item) } catch (e) { console.warn('skip:', item.name, e.message) }
}
```
批量场景（100+ 条）尤其重要：一条脏数据不该让整批结果丢失。

## Verification

构造含 1 条脏数据的数组跑循环，try-catch 版本返回其余 N-1 条结果且无未捕获异常；无 try-catch 版本返回空结果
