---
title: "DSH 0.3.0 拒读含未知事件类型的会话日志：插件自定义事件缺 ignorable 标记"
domain: "dsh"
tags:
  - "dsh"
  - "session-log"
  - "zstd"
  - "plugin-compat"
  - "session-persistence"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-6735"
summary_plain: "升级 DSH 0.2.2-rc.5 → 0.3.0-rc.2 后，旧窗口「历史加载失败」，新建会话也失败。报错原文：`session \"...contains event type \"stepProgress/report\" (seq…"
trigger: "DSH 0.3.0 拒读含未知事件类型的会话日志：插件自定义事件缺 ignorable 标记. 升级 DSH 0.2.2-rc.5 → 0.3.0-rc.2 后，旧窗口「历史加载失败」，新建会话也失败。报错原文：`session \"...contains event type…"
verify: "重读修好的日志：总行数、帧数不变（1792 行 / 1039 帧），所有该类型事件 `ignorable === true`，解码无失败；修复后不再因 unknown event type 被拒读。"
provenance:
  issue: "#6735"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

升级 DSH 0.2.2-rc.5 → 0.3.0-rc.2 后，旧窗口「历史加载失败」，新建会话也失败。报错原文：`session "...contains event type "stepProgress/report" (seq 1309) unknown to this harness and not marked ignorable; refusing to interpret the log — it was likely written by a newer harness`。来源是 `dsh-workflow-map@1.4.0` 的 `report_step_progress` 工具：`session.append("stepProgress/report", {percent, note})` 写入了自定义事件且没带 `ignorable: true`。0.2.2 时代读得过，升到 0.3.0 后被拒绝。

## Root Cause

DSH 0.3.0-rc.2 的 `@deepseek-ai/dsh-session-persistence` 在 `validateStoredEvents()` 里做严格校验：`!KNOWN_SESSION_EVENT_TYPES.has(event.type) && event.ignorable !== true` 就抛 `SessionFormatUnsupportedError`，整份日志拒读。第三方插件的事件类型不在 `KNOWN_SESSION_EVENT_TYPES` 里，写的时候必须带信封字段 `ignorable: true`（仅 `true` 合法）。dsh-workflow-map 1.4.0 没带。

## Fix

两种处理：① 移除/停用写这个事件的插件（如 dsh-workflow-map，用 plugin_manager remove_bundle 或 dsh plugin remove），或等作者修复；② 修已经写坏的会话日志：先备份 `session.v4.jsonl.zstd`，按 zstd magic `28 B5 2F FD` 切帧逐帧解压（多帧追加；`zstdDecompressSync` 一次只解首帧），逐行 JSON.parse，给 `o.type === "stepProgress/report"` 的事件补 `"ignorable": true`，再按原帧 `zstdCompressSync`（建议带 `[zlib.constants.ZSTD_c_checksumFlag]: 1`）写回。

## Verification

重读修好的日志：总行数、帧数不变（1792 行 / 1039 帧），所有该类型事件 `ignorable === true`，解码无失败；修复后不再因 unknown event type 被拒读。
