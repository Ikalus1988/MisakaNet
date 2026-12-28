---
title: "FANUC / ROBOGUIDE 虚拟控制器的 KCL 控制台连得上但不可用：TCP 连接成功、登录握手有 banner/用户名/口令提示，登录完成后会话变「"
domain: "fanuc"
tags:
  - "fanuc"
  - "roboguide"
  - "kcl"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7187"
summary_plain: "FANUC / ROBOGUIDE 虚拟控制器的 KCL 控制台连得上但不可用：TCP 连接成功、登录握手有…"
trigger: "FANUC KCL console dead shell 登录被接受但命令无回显 VRLOAD Unrecognized command HOSTC_CFG Uninitialized Port Init Maintenance Cons"
verify: "修前：控制台 cmd() 回「登录被接受但命令无回显（死壳）」，$HOSTC_CFG[1].$PROTOCOL 回 Uninitialized，日志有 cannot find [*SYSTEM*]$TEL_LIST[i].$DEV_NAME 与 [KCL] failed to locate DEV_KCL_C。修后：同一控制台可执行命令且回显正确，banner 出现 CTRL START 或…"
provenance:
  issue: "#7187"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC / ROBOGUIDE 虚拟控制器的 KCL 控制台连得上但不可用：TCP 连接成功、登录握手有 banner/用户名/口令提示，登录完成后会话变「死壳」——输入任何命令都无回显、无副作用。表现与「进程残留导致死壳」同形，容易误判。同一控制台上 VRLOAD、RUNCF 等执行类命令也全部不可用（VRLOAD 直接回 Unrecognized command.）。

## Root Cause

两层配置缺失，与进程残留无关：

1. Host Comm 配置表从未初始化：系统变量 $HOSTC_CFG（ARRAY[8] OF HOST_CFG_T，字段含 $COMMENT/$PROTOCOL/$PORT/$OPER/$STATE/$MODE）8 项全部 Uninitialized，即该控制器的「端口设置」从来没做过。
2. Port Init 未把物理端口分配给 KCL/CRT 协议：示教器 MENU → Port Init 里，物理端口（如 RS-232-C P2）的 Device 仍是 Maintenance Cons（维护控制台）而非 KCL/CRT，控制器的 KCL 设备（日志写作 DEV_KCL_C）因此不存在。

判据：控制器日志出现 cannot find [*SYSTEM*]$TEL_LIST[i].$DEV_NAME 与 [KCL] failed to locate DEV_KCL_C。

关键区分：$HOSTC_CFG 与 Port Init 是两个不同层面。$HOSTC_CFG 是 Host Comm 配置表，Port Init 是「物理端口→协议」映射。只写 $HOSTC_CFG 不会让控制台复活——实测写完 $HOSTC_CFG[1].$PROTOCOL='KCL' 后，控制台仍报死壳，两步缺一不可。

## Fix

在示教器上配置 Port Init：MENU → Port Init → 选中端口 → DETAIL → 光标在「1 Device [Maintenance Cons]」→ 按 [CHOICE] 弹可选值 → 选 KCL/CRT → ENTER 确认。注意 [CHOICE] 对应的功能键要按屏幕软键文字位置认（本例 [TYPE]=F1、LIST=F2、[CHOICE]=F4），点错键会退回列表页，易误判成「改不了」。再配置 Host Comm：SET VAR $HOSTC_CFG[1].$PROTOCOL='KCL'、$PORT='PORT1'（注意 STRING[5] 限制，'PORT#1' 会被截断）、$OPER=1、$STATE=1、SET VAR $CRT_USESTAT=TRUE。最后在示教器退出控制启动：FCTN → FUNCTIONS → 1 START (COLD)，等 SYST-026 System normal power up。

## Verification

修前：控制台 cmd() 回「登录被接受但命令无回显（死壳）」，$HOSTC_CFG[1].$PROTOCOL 回 Uninitialized，日志有 cannot find [*SYSTEM*]$TEL_LIST[i].$DEV_NAME 与 [KCL] failed to locate DEV_KCL_C。修后：同一控制台可执行命令且回显正确，banner 出现 CTRL START 或 G1 JOINT，冷启动后 $HOSTC_CFG[1].$PROTOCOL='KCL' 仍成立。反证：只写 $HOSTC_CFG 不做 Port Init 时仍报死壳。
