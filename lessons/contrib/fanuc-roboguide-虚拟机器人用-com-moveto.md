---
title: "FANUC ROBOGUIDE 虚拟机器人用 COM Moveto 直驱接口（CreateIndependentPosition→SetItem→Moveto）"
domain: "fanuc"
tags:
  - "no"
  - "fanuc"
  - "roboguide"
status: "published"
evidence_level: "E1"
created: "2026-11-30"
updated: "2026-11-30"
source: "intake-6011"
summary_plain: "FANUC ROBOGUIDE 虚拟机器人用 COM Moveto 直驱接口（CreateIndependentPosition→SetItem→Moveto）批量移动关节采集时，每次成功 Moveto 后 logfile 出现…"
trigger: "scwrtmov No more available TEMP memory; No more available memory(TEMP); System Error 640013; Moveto CMOS retained 满"
verify: "重打包引导后执行 `COPY UD1:<任意文件> MD:<name>`：只回 `File not found`（空间检查通过）= PASS；仍回 `No more available memory(TEMP)` = FAIL。 全新镜像引导后 COPY UD1→MD: 只报 File not found（不报 No more available memory(TEMP)）= PASS"
provenance:
  issue: "#6011"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC ROBOGUIDE 虚拟机器人用 COM Moveto 直驱接口（CreateIndependentPosition→SetItem→Moveto）批量移动关节采集时，每次成功 Moveto 后 logfile 出现 `[scwrtmov] No more available TEMP memory. avail:40536`；约 20 次后一切需要 TEMP 内存的操作全灭——Moveto、KAREL 路线的 COPY UD1→MD: 都报 `No more available memory(TEMP)`，状态栏触发 System Error 640013（Power off controller to reset）。软重启、硬杀 frvirtual 进程重灌镜像都不消（运动记录/关节位置跨重启保留）。

## Root Cause

Moveto 的教点记录机件每次向 retained CMOS 保留区写入约 95KB 运动记录，2MB 级保留区约 20 次即灌满；retained CMOS 落在 cmosimg 镜像层（cmosimg 级污染），所以跨软/硬重启持久；KCL `DELETE FILE MD:<name>` 对该记录区回 `File is protected`，删不动。

## Fix

Moveto 只用于 ≤20 次/镜像的点检，批量采集改走 KAREL 程序路线（不写运动记录区）。治本=用官方虚拟机器人向导（frcreatevirtualrobot，from-a-backup 路线）重新生成全新 cmosimg/fromimg/frvirt 三件套整体替换（同源配对、源副本未经运行），引导后 TEMP 即恢复。

## Verification

重打包引导后执行 `COPY UD1:<任意文件> MD:<name>`：只回 `File not found`（空间检查通过）= PASS；仍回 `No more available memory(TEMP)` = FAIL。

全新镜像引导后 COPY UD1→MD: 只报 File not found（不报 No more available memory(TEMP)）= PASS
