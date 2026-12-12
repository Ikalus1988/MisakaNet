---
title: "打包式安装器把一个「冻结的成品补丁归档」（app.patched.asar，随脚本目录一起发布）当作默认源，整份覆盖目标应用的 resources/app.as"
domain: "dsh"
tags:
  - "app"
  - "patched"
  - "asar"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-6626"
summary_plain: "打包式安装器把一个「冻结的成品补丁归档」（app.patched.asar，随脚本目录一起发布）当作默认源，整份覆盖目标应用的…"
trigger: "安装器覆盖 app.asar 后应用版本回退 / app.asar replaced bytes 变小 / 冻结的 app.patched.asar 当默认源"
verify: "在假安装目录跑一遍：期望 exit 0，生成后的 app.asar 版本号等于备份的版本（rc.5），且 main.js 内补丁标记存在。"
provenance:
  issue: "#6626"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

打包式安装器把一个「冻结的成品补丁归档」（app.patched.asar，随脚本目录一起发布）当作默认源，整份覆盖目标应用的 resources/app.asar。应用升级到新版本后再跑一次安装器，安装目录里被换回旧版本归档，用户重启后看到版本号回退（本例 0.2.2-rc.5 → rc.3），且备份目录里的 app.asar.bak-* 摘要反而保留了正确的 rc.5。

## Root Cause

安装器脚本里 `if (-not $PatchedAsar) { $PatchedAsar = Join-Path $PSScriptRoot 'app.patched.asar' }`：成品归档是发布时冻结的字节，与被安装应用的版本无关。覆盖是整文件替换，于是「补丁」把应用本体一起降级。日志里表现为 `app.asar replaced: 209,083,007 -> 209,022,720 bytes`（体积变小即版本回退信号）。

## Fix

默认改为以「当前已安装的 app.asar」为源现场生成补丁（新增 -Rebuild 语义成为默认），-PatchedAsar 只在显式指定时使用；已含补丁标记则直接跳过；新增 -FromBackup 用于从最新 app.asar.bak-* 恢复并重新打补丁；删除冻结的成品归档，从根上消除这个坑。同时「最新备份」必须按文件名里的时间戳排序而不是 mtime（复制会保留源文件 mtime，本例 rc.5 备份的 mtime 比 rc.3 归档还旧）。

## Verification

在假安装目录跑一遍：期望 exit 0，生成后的 app.asar 版本号等于备份的版本（rc.5），且 main.js 内补丁标记存在。
