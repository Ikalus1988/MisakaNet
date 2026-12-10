---
title: "DSH 插件升级后界面补丁静默失效，面板退回上游默认布局（固定 960px 宽 + 两列网格），表现为「响应式没了、只剩两列」。 Root Cause 补丁是往"
domain: "windows"
tags:
  - "dsh"
  - "px"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6576"
summary_plain: "DSH 插件升级后界面补丁静默失效，面板退回上游默认布局（固定 960px 宽 + 两列网格），表现为「响应式没了、只剩两列」。"
trigger: "dsh plugin add 升级后 CSS 补丁丢失 界面回退 max-width:960px 两列"
verify: "grep -c 'dsh-market-responsive/v1' <profile>/node_modules/@dsh-market/plugin/lib/client.js 返回 ≥1，且 node --check 该文件 exit 0，重启后面板按容器宽度 1/2/3/4/5 列。"
provenance:
  issue: "#6576"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

DSH 插件升级后界面补丁静默失效，面板退回上游默认布局（固定 960px 宽 + 两列网格），表现为「响应式没了、只剩两列」。

## Root Cause

补丁是往已装包 `profiles/<profile><PATH>` 里的内联 CSS 字符串末尾追加覆盖规则的。`dsh plugin add <pkg>@<new>` 会让 pnpm 重装该包的 node_modules 目录，client.js 被注册表产物整份覆盖，注入的字符串与逻辑补丁一起消失；包本身加载正常、无任何报错，只有视觉回退。

## Fix

升级后重跑注入脚本：apply.mjs（幂等，认文件内标记，缺哪份补哪份）→ 重启 DSH（模块启动时加载）。判断是否已丢：`grep -c '<marker>' <profile>/node_modules/<pkg><PATH>` 返回 0，或自检脚本里「补丁已生效」行为 ✗。同时把 01-package 快照刷新到新版本，否则自检的版本/字节数比对会误报安装不完整。注意 pnpm 的 minimumReleaseAgeExclude 需含新版本号，否则 `dsh plugin add` 会先撞策略报错。

## Verification

grep -c 'dsh-market-responsive/v1' <profile>/node_modules/@dsh-market/plugin/lib/client.js 返回 ≥1，且 node --check 该文件 exit 0，重启后面板按容器宽度 1/2/3/4/5 列。
