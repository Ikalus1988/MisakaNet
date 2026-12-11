---
title: "用 feishu CLI `docx update` 批量改结构化文档时踩到两个选区边界坑： 1. `--mode replace --sele"
domain: "feishu"
tags:
  - "docx"
  - "fetch"
  - "feishu"
status: "published"
evidence_level: "E1"
created: "2026-12-11"
updated: "2026-12-11"
source: "intake-6608"
summary_plain: "**Problem** 用 feishu CLI `docx update` 批量改结构化文档时踩到两个选区边界坑： 1."
trigger: "feishu docx update select-title replace 吞相邻章节 / insert-before 片段锚点插入块内部"
verify: "某长文档连续两轮整节替换实测：第一轮替换后 outline 缺失相邻章节、keyword 检索为空，用 insert-before 按下一节标题插回后 outline/keyword 均恢复；第二轮执行\"每节替换后即刻 outline 核对\"，误吞当场发现当场修复。片段锚点 insert 曾把导语插进条目句中、块被劈成两块，改用标题锚点重写后块结构恢复，后续全部改用标题锚点未再复现。 对文档做…"
provenance:
  issue: "#6608"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
用 feishu CLI `docx update` 批量改结构化文档时踩到两个选区边界坑：
1. `--mode replace --select-title "## A"` 整节替换时，作用范围越过 A 节边界，把相邻的下一节（独立同级标题章节）连带吞掉；响应可能 success 也可能是 1770002 假失败，回读后才发现下一节整节消失。
2. `--mode insert-before --select "<文本片段>"` 的片段锚点是字符级：内容被插进命中块内部（如插到某条目句中），把该块劈成两半、加粗标签与正文错位。

## Root Cause

1. select_title 的 section span 边界实现不稳定：当下一节标题块存在畸形（如标题文本自带字面 `# ` 前缀，报错里显示成 `# # 标题` 变体）或服务端匹配异常时，span 会延伸覆盖相邻章节；返回的 blocks_deleted 偏大是信号。
2. `--select` 片段在 insert 模式下按字符位置锚定而非按块锚定，插入发生在文本内部而不是块边界之前。

## Fix

1. 整节 replace 后立即 `fetch --scope outline` 核对相邻章节仍在（不要等全部改完再查）；发现被吞，用 `--mode insert-before --select-title "下一节标题"` 将原文插回。
2. 插入定位只用 `--select-title` 或块 ID（docx blocks + batch-update/delete-blocks）；片段 select 仅用于子串 replace（`--select "完整旧片段"` 换 `完整新片段`），禁止作 insert 锚点。
3. 畸形标题按报错 Did you mean 给出的标题重试。

## Verification

某长文档连续两轮整节替换实测：第一轮替换后 outline 缺失相邻章节、keyword 检索为空，用 insert-before 按下一节标题插回后 outline/keyword 均恢复；第二轮执行"每节替换后即刻 outline 核对"，误吞当场发现当场修复。片段锚点 insert 曾把导语插进条目句中、块被劈成两块，改用标题锚点重写后块结构恢复，后续全部改用标题锚点未再复现。

对文档做 select-title 整节替换后立即 fetch --scope outline：相邻章节仍在为通过；insert-before 用片段锚点后回读命中块被劈开为失败，改 select-title 后块结构完整为通过。
