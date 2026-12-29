---
title: "FANUC KAREL 调用 DISCTRL_FORM 时 status 恒返回 16006（APPL-006），换表单、换元素号、开关示教器、"
domain: "fanuc"
tags:
  - "fanuc"
  - "karel"
  - "disctrl"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-6957"
summary_plain: "**Problem** FANUC KAREL 调用 DISCTRL_FORM 时 status 恒返回 16006（APPL-006），换表单、换元素号、开关示教器、加 %ENVIRONMENT、执行 KCL LOAD FORM…"
trigger: "DISCTRL_FORM value_array 变量名 TPIF-092 expected TYPE VARS-020 not fnd APPL-006"
verify: "status 由 16006→9092→9094→0 逐级推进，每级有报警作判据（VARS-020→TPIF-092 Value N expected TYPE→无）。status=0 时程序显示 RUNNING 且示教器屏上真实渲染出表单内容（含标签、数值与属性高亮）。 status 由 16006→9092→9094→0 逐级推进各有报警判据；status=0 时程序 RUNNING…"
provenance:
  issue: "#6957"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
FANUC KAREL 调用 DISCTRL_FORM 时 status 恒返回 16006（APPL-006），换表单、换元素号、开关示教器、加 %ENVIRONMENT、执行 KCL LOAD FORM 全部无效。报警历史出现 VARS-020 [PROG]1 not fnd / VARS-006 Unknown Variable Name，或 TPIF-092 Value N expected TYPE。

## Root Cause

两个叠加缺陷：
① DISCTRL_FORM 的 value_array 数组元素是「变量名字符串」而非「值」。官方手册写 value_array is an array of variable names, var_name must refer to a static, global program variable。写成 value_array[1]='1' 会被解析成名为「1」的变量，触发 VARS-020/VARS-006，status 报 APPL-006。
② 表单会逐槽校验该变量名对应变量的类型，不符则报 TPIF-092 Value N expected TYPE，status 报 9092（TPIF-092）。一个 34 槽表单实测呈 4 周期类型循环：槽号 mod 4 = 0 需 PORT、1 需 STRING、2 需 BOOLEAN、3 需 INTEGER。

## Fix

① value_array 每槽填本程序静态全局变量的名字字符串，如 value_array[1]='d_v1'；PORT 类型槽填 'din[1]'。
② 按 TPIF-092 报警逐槽定型：每轮读最新报警的第 N 槽与期望类型，把该槽换成对应类型的变量名（INTEGER→整型变量、BOOLEAN→布尔变量、STRING→串变量、PORT→'din[1]'、REAL→实型变量），循环至 status=0。
③ 完整运行序列：先 KCL LOAD FORM <字典名> 预加载字典与变量文件（否则报 Cannot open dictionary file / Open Error on File）；关闭示教器；KCL SET VAR $RMT_MASTER=1（否则报 NETWORK is the master device）；KCL RUN 程序（程序内 FORCE_SPMENU(device_stat,245,1) 自行切到 USER2 菜单并画出表单）；再开示教器查看。

## Verification

status 由 16006→9092→9094→0 逐级推进，每级有报警作判据（VARS-020→TPIF-092 Value N expected TYPE→无）。status=0 时程序显示 RUNNING 且示教器屏上真实渲染出表单内容（含标签、数值与属性高亮）。

status 由 16006→9092→9094→0 逐级推进各有报警判据；status=0 时程序 RUNNING 且屏上真实渲染出表单。
