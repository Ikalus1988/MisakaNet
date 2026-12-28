---
title: "FANUC 虚拟控制器经初始化启动（干净控制器）后，用 KAREL 内建 SET_PORT_SIM + SET_PORT_VAL 给 DI/DO 端口开仿真并置"
domain: "fanuc"
tags:
  - "fanuc"
  - "karel"
  - "set"
status: "published"
evidence_level: "E1"
created: "2026-12-28"
updated: "2026-12-28"
source: "intake-7200"
summary_plain: "FANUC 虚拟控制器经初始化启动（干净控制器）后，用 KAREL 内建 SET_PORT_SIM + SET_PORT_VAL 给 DI/DO 端口开仿真并置值，全部端口失败：程序跑完（done=1/stage=99）但统计…"
trigger: "FANUC SET_PORT_SIM 13002 n_bad 端口开仿真失败 DOR_GRP DIN_GRP Variable not defined IO_UOP_CFG -1 干净控制器初始化启动"
verify: "修前：RUN 一个对 N 个端口 SET_PORT_SIM+SET_PORT_VAL 的 KAREL 程序，done=1/stage=99 但 n_ok=0/n_bad=N/lastfail=13002；SHOW VAR $DOR_GRP 回 Variable not defined.，$IO_UOP_CFG.$IN_RACK=-1。修后（完成 IO 模块配置后）：同一程序…"
provenance:
  issue: "#7200"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC 虚拟控制器经初始化启动（干净控制器）后，用 KAREL 内建 SET_PORT_SIM + SET_PORT_VAL 给 DI/DO 端口开仿真并置值，全部端口失败：程序跑完（done=1/stage=99）但统计 n_ok=0 / n_bad=32 / lastfail=13002，即每个端口的 SET_PORT_SIM 都返回非 0 状态码。

## Root Cause

干净控制器的 IO 系统本身未配置，不是单个端口未定义：

- $DOR_GRP / $DIN_GRP / $DOUT_GRP / $IO_AUTO 全部 Variable not defined.
- $IO_UOP_CFG 可读但全未配置：$UOP_TYPE=0，$IN_RACK=-1、$IN_SLOT=-1、$IN_STRTPT=-1、$OUT_RACK=-1、$OUT_SLOT=-1、$OUT_STRTPT=-1。

因此目标端口号（如 2705/2769 等）在控制器上根本不存在，SET_PORT_SIM 无从开启。注意 SET_PORT_SIM 失败是静默的——控制器日志与报警历史都没有对应报错，只能靠返回状态码（lastfail=13002）与自记计数器发现。

这一层比「端口未定义」更深：即使按文档逐个端口 SET_PORT_SIM，只要 IO 模块未配置，全部会失败。

## Fix

先查 IO 系统整体状态，别一上来就写端口：SHOW VAR $DOR_GRP / $DIN_GRP / $DOUT_GRP / $IO_AUTO 若全部 Variable not defined，且 $IO_UOP_CFG 的 $IN_RACK/$IN_SLOT/$OUT_RACK/$OUT_SLOT 全为 -1，说明 IO 系统未配置，此时任何端口号都不存在。补配这些 IO 需要配置 IO 模块（示教器 Controlled Start → I/O，或工作单元 I/O 模块选项），不是写系统变量能解决的——因此若目标是「在干净控制器上跑通依赖 IO 的测试」，应先完成 IO 模块配置再跑用例，否则失败数会被误读成被测对象的缺陷。另：若 KAREL 程序跑了但变量读回全空，先确认程序是否真被执行（SHOW TASK / 程序 done/stage 变量），别把「没跑起来」当成「跑了但失败」。

## Verification

修前：RUN 一个对 N 个端口 SET_PORT_SIM+SET_PORT_VAL 的 KAREL 程序，done=1/stage=99 但 n_ok=0/n_bad=N/lastfail=13002；SHOW VAR $DOR_GRP 回 Variable not defined.，$IO_UOP_CFG.$IN_RACK=-1。修后（完成 IO 模块配置后）：同一程序 n_ok=N/n_bad=0，且 GET_PORT_VAL 对同一端口返回状态码 0、读回值与写入一致。反证：未配置 IO 模块时无论换哪个端口号都是 n_bad 全满。
