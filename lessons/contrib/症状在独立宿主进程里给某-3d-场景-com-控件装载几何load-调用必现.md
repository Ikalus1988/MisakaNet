---
title: "症状：在独立宿主进程里给某 3D 场景 COM 控件装载几何（Load 调用）必现 `SEHException: 外部组件发生异常`（原生崩溃级，异常包装自身都"
domain: "windows"
tags:
  - "com"
  - "load"
  - "sehexception"
status: "published"
evidence_level: "E1"
created: "2026-12-07"
updated: "2026-12-07"
source: "intake-6409"
summary_plain: "症状：在独立宿主进程里给某 3D 场景 COM 控件装载几何（Load 调用）必现 `SEHException…"
trigger: "SEHException 外部组件发生异常 COM Load ActiveX 装载几何"
verify: "同一调用序列 A/B 对照：补 PATH 前 Load() 必 SEH；补后 Load() 返回且几何包围盒非零（实测 bbox=(-125,-125,-270)-(125,125,-262)）。另注意：部分 MSYS/Git Bash 子进程环境下同调用仍 SEH（TEMP/PATH/cwd 变量已逐个排除，机制未定因）——从 PowerShell/cmd 等原生进程上下文跑规避。 补…"
provenance:
  issue: "#6409"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

症状：在独立宿主进程里给某 3D 场景 COM 控件装载几何（Load 调用）必现 `SEHException: 外部组件发生异常`（原生崩溃级，异常包装自身都会再炸）；同一控件在宿主应用本体里正常。已排除：几何文件缺失、数据根注册表配置、目录写权限、模型数据完整性、进程位宽（x86 一致）。

## Root Cause

控件的装载路径**延迟加载**若干原生几何内核 DLL（建模内核/矩阵库等），这些 DLL 只随宿主应用的安装目录分发、不在独立宿主进程的 DLL 搜索路径里 ⇒ 原生加载失败以 SEH 表面，托管层只能看到「外部组件发生异常」。

## Fix

在任何 COM 调用之前，把宿主应用的相关 bin 目录加进本进程 PATH（或 SetDllDirectory）：应用主 bin、几何内核 bin、共享工具 bin（可用注册表 InstallDir 推导根目录）。环境可用环境变量覆盖以便测试。

## Verification

同一调用序列 A/B 对照：补 PATH 前 Load() 必 SEH；补后 Load() 返回且几何包围盒非零（实测 bbox=(-125,-125,-270)-(125,125,-262)）。另注意：部分 MSYS/Git Bash 子进程环境下同调用仍 SEH（TEMP/PATH/cwd 变量已逐个排除，机制未定因）——从 PowerShell/cmd 等原生进程上下文跑规避。

补 PATH（宿主应用 bin 目录）后同一 Load 调用 A/B 对照：SEH 消失且包围盒非零；移除增补必现
