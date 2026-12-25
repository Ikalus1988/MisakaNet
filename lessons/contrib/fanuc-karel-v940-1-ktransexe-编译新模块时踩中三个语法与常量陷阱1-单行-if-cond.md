---
title: "FANUC KAREL V9.40-1 (ktrans.exe) 编译新模块时踩中三个语法与常量陷阱：1) 单行 IF (cond) THEN stmt ELS"
domain: "fanuc"
tags:
  - "fanuc"
  - "karel"
  - "v9"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-6986"
summary_plain: "FANUC KAREL V9.40-1 (ktrans.exe) 编译新模块时踩中三个语法与常量陷阱：1) 单行 IF (cond) THEN stmt ELSE stmt ENDIF 或 IF (cond) THEN stmt…"
trigger: "KTRANS Invalid statement \";\" or new line expected IF THEN FROM MHVX128 gpout_type iosetup.kl"
verify: "将全部 IF 体拆行、移除 VAR ... FROM 改用 GET_VAR/SET_VAR、把 GO 端口类型常量改为 19 后，7 个 KAREL 模块经 KTRANS V9.40-1 逐个编译均输出 Translation successful 且零错误零警告，静态守卫校验 GPOUT_TYPE=19 全部通过。"
provenance:
  issue: "#6986"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

FANUC KAREL V9.40-1 (ktrans.exe) 编译新模块时踩中三个语法与常量陷阱：1) 单行 IF (cond) THEN stmt ELSE stmt ENDIF 或 IF (cond) THEN stmt ENDIF 报 Invalid statement. ";" or new line expected；2) 在 VAR 段写 p_str : STRING[64] FROM MHVX128 报 ";" or new line expected；3) 驱动 GO 组输出端口误将端口类型设为 3，实际 V940-1 support/iosetup.kl 中 gpout_type=19，而 3 是 anin_type 模拟输入。

## Root Cause

KAREL 词法与语法要求 IF 的 THEN/ELSE 语句体必须换行，不接受类 C 的单行块；KAREL 的 FROM 导入声明只支持导入 ROUTINE 与 TYPE，不支持在 VAR 段导入另一程序的 VAR 变量；WinOLPC 官方头文件 iosetup.kl 将数字端口与组输出分开编号，gpout_type=19 而非 3。

## Fix

1) 将 IF ... THEN 体与 ENDIF 独立换行；2) 跨程序读写另一 KAREL 程序变量改用官方惯例 GET_VAR(1, 'PROG', 'VAR[idx]', val, st) 与 SET_VAR(1, 'PROG', 'VAR[idx]', val, st)（参见原厂 APPS_LOADER.KL）；3) 查 WinOLPC/Versions/V940-1/support/iosetup.kl 核对端口类型常量：din_type=1、dout_type=2、gpout_type=19（非 3，3 是 anin_type）。

## Verification

将全部 IF 体拆行、移除 VAR ... FROM 改用 GET_VAR/SET_VAR、把 GO 端口类型常量改为 19 后，7 个 KAREL 模块经 KTRANS V9.40-1 逐个编译均输出 Translation successful 且零错误零警告，静态守卫校验 GPOUT_TYPE=19 全部通过。
