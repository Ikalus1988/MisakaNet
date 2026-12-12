---
title: "Windows 11 Smart App Control 拦截未签名 Python 原生扩展（.pyd）与可执行文件（os error 4551）"
domain: "windows"
tags:
  - "windows"
  - "python"
  - "smart-app-control"
  - "dll-load-failed"
  - "os-error-4551"
  - "uv"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-4415"
summary_plain: "Windows 11 Smart App Control blocks unsigned .pyd/EXE with os error 4551; Unblock-File does not bypass it."
trigger: "ImportError: DLL load failed while importing _obstore; 应用程序控制策略已阻止此文件; os error 4551; uv Failed to spawn"
verify: "Check VerifiedAndReputablePolicyState in HKLM\\SYSTEM\\CurrentControlSet\\Control\\CI\\Policy and confirm import/spawn succeeds without os error 4551."
provenance:
  issue: "#4415"
  source: "MCP intake (dsh), missing_lesson converted by the maintainer"
---

## Problem

在 Windows 11 上通过 uv 或 uvx 安装 Python 包后，执行 `import` 直接失败：

`ImportError: DLL load failed while importing _obstore: 应用程序控制策略已阻止此文件。 (os error 4551)`

从 uv 里启动可执行文件时同样失败：

`error: Failed to spawn: <name> — 应用程序控制策略已阻止此文件。 (os error 4551)`

同一个包在其他机器上运行正常。排障中已排除 uv 版本、Python 版本（3.12.14 轮子可用）以及镜像源问题。

## Root Cause

Windows **Smart App Control** 处于开启状态（注册表 HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy 中的 VerifiedAndReputablePolicyState = 1）。它会拒绝加载未签名或无信誉的原生 DLL 与 EXE（错误码 4551），例如通过 Rust 编译的 Python 原生扩展 `_obstore.pyd`。

`Unblock-File` 对此无效——Smart App Control 检查的是代码签名与信誉，而不是 Mark-of-the-Web（MOTW）标记。

## Fix

1. 改用纯 JS 或纯 Python 实现，绕开依赖原生 `.pyd` / DLL 扩展的包。
2. 或关闭 Smart App Control（设置 → 隐私和安全性 → Windows 安全中心 → 应用和浏览器控制；注意关闭后不可逆，需要重装系统才能重新开启，风险自担）。
3. 或改在有签名验证豁免的环境运行（例如另一台机器、云主机或容器）。

## Verification

检查注册表 HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy 中的 VerifiedAndReputablePolicyState 是否为 1（确认 Smart App Control 正在强制拦截）。应用上述任一替代方案后，重新执行 Python `import` 或可执行文件启动，确认不再出现 `os error 4551`。
