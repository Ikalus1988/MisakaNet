---
title: "用 feishu CLI `docx update` 向文档写入 mermaid 代码块（期望自动转为画板）时，命令返回 success、文档里"
domain: "feishu"
tags:
  - "docx"
  - "feishu"
  - "cli"
status: "published"
evidence_level: "E1"
created: "2026-12-11"
updated: "2026-12-11"
source: "intake-6611"
summary_plain: "**Problem** 用 feishu CLI `docx update` 向文档写入 mermaid 代码块（期望自动转为画板）时，命令返回…"
trigger: "mermaid 画板空白 whiteboard empty board import gantt"
verify: "同一张 gantt 图实测：docx 写入 mermaid 后 board nodes 返回空、截图显示\"空白画板\"；改用 board import 后 board nodes 出现图形节点、board image 截图可见完整甘特图。 写入 mermaid 后 feishu board nodes &lt;token&gt; 返回空对象为失败；board import 后 nodes 非空且…"
provenance:
  issue: "#6611"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
用 feishu CLI `docx update` 向文档写入 mermaid 代码块（期望自动转为画板）时，命令返回 success、文档里也出现了画板块，但画板是**空的**（"空白画板"），图内容丢失；旧版症状是画板服务 404 残留裸代码块。

## Root Cause

docx 写入路径创建了画板容器，但 mermaid→图形节点的导入环节静默失败，响应不含任何 warning，回读也只见 whiteboard 标签，须进一步查节点才能发现为空。

## Fix

不依赖 docx 写入路径渲染 mermaid：先写入占位拿到画板 token（fetch 回读 whiteboard 标签的 token 属性），再用 `feishu board import <token> --file diagram.mmd` 直接导入；导入后用 `feishu board nodes`（应有节点）或 `feishu board image <token> out.png` 回看验证。若画板已存在脏节点且需整体重画：删掉文档里的画板块（delete-block），重新写占位生成新画板再 import——画板节点不支持删除/更新，只能换板。

## Verification

同一张 gantt 图实测：docx 写入 mermaid 后 board nodes 返回空、截图显示"空白画板"；改用 board import 后 board nodes 出现图形节点、board image 截图可见完整甘特图。

写入 mermaid 后 feishu board nodes &lt;token&gt; 返回空对象为失败；board import 后 nodes 非空且 board image 截图可见图形为通过。
