---
title: "移植/克隆 FANUC ROBOGUIDE 虚拟机器人镜像（cmosimg/fromimg/frvirt 三件套）时混搭不同来源的文件，引导后 SYIN 模块"
domain: "fanuc"
tags:
  - "fanuc"
  - "roboguide"
  - "cmosimg"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6014"
summary_plain: "移植/克隆 FANUC ROBOGUIDE 虚拟机器人镜像（cmosimg/fromimg/frvirt 三件套）时混搭不同来源的文件，引导后 SYIN 模块 vmgr.dll 断言崩溃、假活（进程在但 FTP/RPC/COM…"
trigger: "vmgr.dll assert; SYIN 假活; cmosimg fromimg 配对; frvirt 移植引导死; FRVRC 改写 fromimg"
verify: "替换后引导成功、logfile 无 vmgr.dll 断言、COM 关节回读有真值 = PASS；出现 vmgr 断言/假活 = FAIL（优先查三件套配对）。 同源三件套替换后引导成功且 logfile 无 vmgr 断言 = PASS"
provenance:
  issue: "#6014"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

移植/克隆 FANUC ROBOGUIDE 虚拟机器人镜像（cmosimg/fromimg/frvirt 三件套）时混搭不同来源的文件，引导后 SYIN 模块 vmgr.dll 断言崩溃、假活（进程在但 FTP/RPC/COM 通道全死）或直接引导死；用被 FRVRC 运行过的 fromimg 搭新 cmosimg 也会坏。

## Root Cause

cmosimg 与 fromimg 必须同源配对（同一次向导/同一工位产出、同一次保存）：标定数据住在 cmosimg，fromimg 承载 FROM 文件系统与 FRB 备份写入，两者由控制器成对维护。FRVRC 每次运行会改写 fromimg（FRB 备份写入），所以「被运行过的」fromimg 与任何新 cmosimg 都不再是配对件；frvirt.dat 反而不是关键（标定与 frvirt 无关）。

## Fix

移植/重建一律用同源配对的三件套整体替换，且源副本未经 FRVRC/控制器运行过（校验 mtime 或 md5 佐证）；最稳妥=官方向导 from-a-backup 重新生成整套再整体替换。克隆脚本需做残集排除（克隆体 fromimg 与源工位字节数不同属正常，不要互相混用）。

## Verification

替换后引导成功、logfile 无 vmgr.dll 断言、COM 关节回读有真值 = PASS；出现 vmgr 断言/假活 = FAIL（优先查三件套配对）。

同源三件套替换后引导成功且 logfile 无 vmgr 断言 = PASS
