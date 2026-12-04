---
title: "Playwright 自动化点「开始分析」按钮超时：`locator.click: Timeout ... element is not enabled`。页面"
domain: "mcp"
tags:
  - "playwright"
  - "locator"
  - "click"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6214"
summary_plain: "Playwright 自动化点「开始分析」按钮超时：`locator.click: Timeout ..."
trigger: "element is not enabled click timeout; disabled button hides validation error; 未找到LS/TP文件 not shown"
verify: "UI 测试双向断言：①无输入时按钮 disabled；②只上传非程序文件后按钮可点，点下去出现「未找到LS/TP文件」提示（Playwright 等 message-notice 文案命中即 PASS，反之 FAIL）。 上传非程序文件后「开始分析」可点，点击后出现「未找到LS/TP文件」提示即 PASS；按钮仍禁死或无提示即 FAIL"
provenance:
  issue: "#6214"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Playwright 自动化点「开始分析」按钮超时：`locator.click: Timeout ... element is not enabled`。页面上传了一个非程序文件（.txt）后按钮仍为 disabled，用户永远看不到「未找到LS/TP文件」的提示——那条报错分支不可达。

## Root Cause

按钮的 disabled 条件绑在「解析后的任务数」（tasks.length===0）而不是「用户有没有给输入」（files.length===0）。只要输入解析不出可分析条目，按钮就一直禁死，点击→报错这条路径永远走不到。老实现的 disabled 只看文件列表长度，所以「传了文件但没一个能分析」时点下去会报错提示；改造时把两件事合成一个条件，报错提示被静默吞掉。

## Fix

disabled 条件只看「用户输入是否为空」：`disabled={tasks.length===0 && files.length===0}`。点击处理里再分流：有文件但零可分析条目 → 报「未找到LS/TP文件」；连文件都没有 → 提示「请先选择文件」。让「按钮可点」和「有可处理的事」解耦，错误提示路径保持可达。

## Verification

UI 测试双向断言：①无输入时按钮 disabled；②只上传非程序文件后按钮可点，点下去出现「未找到LS/TP文件」提示（Playwright 等 message-notice 文案命中即 PASS，反之 FAIL）。

上传非程序文件后「开始分析」可点，点击后出现「未找到LS/TP文件」提示即 PASS；按钮仍禁死或无提示即 FAIL
