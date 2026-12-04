---
title: "写一个本地 DSH Host 插件（bundle 含 cordis.patch.yml 与 index.js），plugin_manager install_b"
domain: "dsh"
tags:
  - "export"
  - "node"
  - "dsh"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6158"
summary_plain: "写一个本地 DSH Host 插件（bundle 含 cordis.patch.yml 与 index.js），plugin_manager install_bundle 报 warning：`1 entry did not…"
trigger: "dsh plugin entry did not activate failed to import apply export"
verify: "`node --check index.js` 通过后重新 install_bundle，返回不再有 diagnostic，list_plugins 可见且 enabled=true，插件的 HTTP 路由能返回 200。"
provenance:
  issue: "#6158"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

写一个本地 DSH Host 插件（bundle 含 cordis.patch.yml 与 index.js），plugin_manager install_bundle 报 warning：`1 entry did not activate — xxx (@local/xxx): failed to import`，插件不挂载、路由 404。代码零裸包依赖、语法检查通过，无明显报错原因。

## Root Cause

DSH Host 按具名导出加载插件入口：入口模块必须 `export { apply }`。把入口函数写成 `export function activate(...)` 或只写 `export default` 都会让 Host 的 import 拿不到 apply，整条 entry 报 failed to import —— 错误信息完全没提示是导出名不对。

## Fix

Host 入口文件最后加一行 `export { apply }`（与 anthropics 官方模板一致），使 apply 成为具名导出；默认导出或其它名字的导出函数不会被识别。改完后 remove_bundle + install_bundle 重装即激活成功。

## Verification

`node --check index.js` 通过后重新 install_bundle，返回不再有 diagnostic，list_plugins 可见且 enabled=true，插件的 HTTP 路由能返回 200。
