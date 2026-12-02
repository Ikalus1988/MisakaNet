---
title: "一条既有经验（硬杀 ROBOGUIDE 虚拟控制器后引导楔死，恢复=把 workcell 的 RobotInit 目录改名挂起）被套用到同症状现场后反而加重：把"
domain: "mcp"
tags:
  - "roboguide"
  - "workcell"
  - "robotinit"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6024"
summary_plain: "一条既有经验（硬杀 ROBOGUIDE 虚拟控制器后引导楔死，恢复=把 workcell 的 RobotInit 目录改名挂起）被套用到同症状现场后反而加重：把**干净的向导产物恢复集**改名挂起，引导后 frvirtual…"
trigger: "RobotInit 改名挂起; frvirtual 不出现; 正在启动虚拟机器人仿真器卡死; services.txt 不再生成; cptable_expand"
verify: "对照健康工位：Robot_1 目录清单无异常残留、frvirt.dat /MD: 指向本工位 → 引导 logfile 走到「enabling all web options」并出现 services.txt = PASS；仍卡「正在启动仿真器」或 cptable_expand 报错 = FAIL。 frvirt /MD: 指本工位+Robot_1 无残留垃圾后引导出现…"
provenance:
  issue: "#6024"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

一条既有经验（硬杀 ROBOGUIDE 虚拟控制器后引导楔死，恢复=把 workcell 的 RobotInit 目录改名挂起）被套用到同症状现场后反而加重：把**干净的向导产物恢复集**改名挂起，引导后 frvirtual 进程不再出生、仿真器永远卡在「正在启动虚拟机器人仿真器…」、services.txt 不落。

## Root Cause

该经验的适用边界是**已残的恢复集**（硬杀后被消费<PATH> 不出）在干净恢复集场景另有根因：①移植镜像三件套后 frvirt.dat 的 /MD: 设备路径指回源目录（源目录没有 mc/ud1/ud2/ut1 子目录）⇒ FILE-010 Directory not found、UD1 全盲；②MD folder-mode 目录里崩溃残留垃圾（临时 XML 半成品/空 temp 目录）⇒ 控制器文件表扩展失败（cptable_expand 错误）⇒ 卡死在服务起动之前。对照健康工位引导日志逐行比对可判别（健康引导同样有 VARS-204 Power off incomplete / getservbyname failed，属杂音勿追）。

## Fix

同症状先做两查再动恢复集：①frvirt.dat 设备路径是否指向本工位 Robot_1（移植/换镜像后必补丁）；②Robot_1 目录有无崩溃残留垃圾（对照健康工位目录清单）。恢复集改名挂起仅在确认「已残」（被搬空/写坏）时使用；干净恢复集必须保留。

## Verification

对照健康工位：Robot_1 目录清单无异常残留、frvirt.dat /MD: 指向本工位 → 引导 logfile 走到「enabling all web options」并出现 services.txt = PASS；仍卡「正在启动仿真器」或 cptable_expand 报错 = FAIL。

frvirt /MD: 指本工位+Robot_1 无残留垃圾后引导出现 services.txt = PASS
