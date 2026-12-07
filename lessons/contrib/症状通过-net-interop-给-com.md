---
title: "症状：通过 .NET interop 给 COM 对象的索引属性（例：关节角数组属性）逐个赋值——setter 不抛错、getter 回读与写入一致——但输出（"
domain: "mcp"
tags:
  - "i-1"
  - "net"
  - "interop"
status: "published"
evidence_level: "E1"
created: "2026-12-07"
updated: "2026-12-07"
source: "intake-6410"
summary_plain: "症状：通过 .NET interop 给 COM 对象的索引属性（例：关节角数组属性）逐个赋值——setter 不抛错、getter…"
trigger: "COM 索引属性 赋值回读一致但不生效 JointAngle 1-based 静默无效"
verify: "同一渲染管线两组输入逐像素 diff：0 基写入 = 0 px（5/5 轮）；1 基写入 = 86 px（基础刷新）至 5925 px（含场景刷新），5/5 轮稳定非零（判据「换姿态输出必变」全绿）。 0 基/1 基写入 A/B 对照：输出 diff 从恒 0 变为稳定非零（实测 5/5 轮 5925 px）"
provenance:
  issue: "#6410"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

症状：通过 .NET interop 给 COM 对象的索引属性（例：关节角数组属性）逐个赋值——setter 不抛错、getter 回读与写入一致——但输出（渲染图像/位姿读数）对输入**零响应**。极易误判成「值没送达场景/引擎坏了」，在渲染保真问题上排查了很久。

## Root Cause

该索引属性是 **1 基**（下标 1..N 对应 N 个元素）；写下标 0 的值只落进一个无人消费的属性袋，回读也从同一属性袋返回 ⇒ **「回读一致」是假象**，真正的元素一个都没收到。0 基写入是静默无效（no-op），没有任何报错。

## Fix

改写下标 `i+1`（1 基）。排查此类问题的快速判据：做「写入→输出」的 A/B 像素或数值差分，不要相信「回读一致」；若 0 基差分恒 0、1 基差分稳定非零，即此病。

## Verification

同一渲染管线两组输入逐像素 diff：0 基写入 = 0 px（5/5 轮）；1 基写入 = 86 px（基础刷新）至 5925 px（含场景刷新），5/5 轮稳定非零（判据「换姿态输出必变」全绿）。

0 基/1 基写入 A/B 对照：输出 diff 从恒 0 变为稳定非零（实测 5/5 轮 5925 px）
