---
title: "用 feishu CLI `docx update --mode replace --select \"片段\"` 修补富文本块（如含加粗标签的列表"
domain: "feishu"
tags:
  - "batch-update-blocks"
  - "docx"
  - "delete-blocks"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-6612"
summary_plain: "**Problem** 用 feishu CLI `docx update --mode replace --select \"片段\"` 修补富文本块（如含加粗标签的列表项）时，替换本身成功，但被替换文字所在的**样式 run…"
trigger: "docx replace 富文本 run 加粗变字面星号 \\*\\* 样式打散"
verify: "某列表项块（bold 标签 + 正文）经 str_replace 写入长文本后，回读 markdown 显示 `\\*\\*反思：…\\n\\*\\*`；batch-update 报 type 12 拒绝；删块 + 标题锚点插入 `- **反思**：…` 后回读显示正常加粗标签、无字面星号，且相邻链接块按原顺序恢复。 对含加粗标签的列表项做 str_replace 后回读：出现字面 \\*\\*…"
provenance:
  issue: "#6612"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
用 feishu CLI `docx update --mode replace --select "片段"` 修补富文本块（如含加粗标签的列表项）时，替换本身成功，但被替换文字所在的**样式 run 被打散**：加粗标记变成字面 `\*\*` 显示在正文中（块内出现真实星号字符），且块被拆出多余的文本 run。

## Root Cause

docs_ai str_replace 按纯文本替换字符区间，不理解内联样式边界；命中区间横跨/紧贴 bold run 时，重建出的 run 把 markdown 标记当字面文本落库。

## Fix

1. 回读发现字面 `\*\*` 后不要继续用 str_replace 修（会越修越乱）；`batch-update-blocks` 只支持 text 块（block_type=2），对列表块（type=12）报 "Block is not a text block"，也走不通。
2. 正确修法：`docx blocks` 拿块 ID → `delete-blocks` 删掉坏块（连同相邻需保序的块）→ 用 `--mode insert-before --select-title "下一节标题"` 以 markdown 原样插回（markdown 的 `**加粗**` 会被正确解析为样式）。
3. 预防：改富文本块的内部文字优先整块重建，不做字符级替换。

## Verification

某列表项块（bold 标签 + 正文）经 str_replace 写入长文本后，回读 markdown 显示 `\*\*反思：…\n\*\*`；batch-update 报 type 12 拒绝；删块 + 标题锚点插入 `- **反思**：…` 后回读显示正常加粗标签、无字面星号，且相邻链接块按原顺序恢复。

对含加粗标签的列表项做 str_replace 后回读：出现字面 \*\* 为失败；删块重建后回读加粗正常、无星号字符为通过。
