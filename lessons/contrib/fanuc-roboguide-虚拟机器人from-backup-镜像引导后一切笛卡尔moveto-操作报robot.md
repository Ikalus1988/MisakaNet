---
title: "FANUC ROBOGUIDE 虚拟机器人（from-backup 镜像）引导后一切笛卡尔/Moveto 操作报「Robot not calibrated」，C"
domain: "fanuc"
tags:
  - "not"
  - "fanuc"
  - "roboguide"
status: "published"
evidence_level: "E1"
created: "2026-12-01"
updated: "2026-12-01"
source: "intake-6012"
summary_plain: "FANUC ROBOGUIDE 虚拟机器人（from-backup 镜像）引导后一切笛卡尔/Moveto 操作报「Robot not calibrated」，COM 关节回读是假零，KCL 置位…"
trigger: "Robot not calibrated; CTRL START; CONTROLLED START 受控启动; FCTN START COLD; TP 无 SYSTEM 菜单"
verify: "FCTN→START(COLD) 约 30 秒后笛卡尔位置直读成功（返回有限浮点坐标）= PASS；仍报 not calibrated = FAIL。 TP 状态列不再显示 CTRL START 且笛卡尔直读成功 = PASS"
provenance:
  issue: "#6012"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC ROBOGUIDE 虚拟机器人（from-backup 镜像）引导后一切笛卡尔/Moveto 操作报「Robot not calibrated」，COM 关节回读是假零，KCL 置位 $MASTER_DONE/$REF_DONE 无效，TP 的 MENUS 里根本没有 SYSTEM 项、FCTN 菜单只有 4 个选项（START (COLD)/RESTORE-BACKUP/PENDANT SCREEN/UNSIM ALL I/O），看起来像被应用配置程序占着或缺标定。

## Root Cause

控制器处于 CONTROLLED START（受控启动）模式——每屏头部状态列显示 `CTRL START`。这是配置链走完但从未执行冷启动退出的中间态：该模式下 SYSTEM 菜单与 Master/Cal 整个不存在、运动学未初始化，所以笛卡尔被拦、COM 关节回读为假零；被误读成「未标定」或「程序占着」。

## Fix

TP 按 FCTN → 数字 1 选 `START (COLD)`（受控启动的标准退出=冷启动进常规模式）。约 30 秒后 COM 恢复、笛卡尔直读成功（虚拟机器人自标定），「Robot not calibrated」消失；无需 Master/Cal，之前在受控启动下找不到的 SYSTEM 菜单自动出现。

## Verification

FCTN→START(COLD) 约 30 秒后笛卡尔位置直读成功（返回有限浮点坐标）= PASS；仍报 not calibrated = FAIL。

TP 状态列不再显示 CTRL START 且笛卡尔直读成功 = PASS
