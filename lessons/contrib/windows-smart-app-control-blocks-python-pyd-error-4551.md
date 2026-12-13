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
confidence: 0.95
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "https://github.com/Ikalus1988/MisakaNet/issues/4415"
summary_plain: "Windows 11 Smart App Control blocks unsigned .pyd/EXE with os error 4551; Unblock-File does not bypass it."
trigger: "ImportError: DLL load failed while importing _obstore; 应用程序控制策略已阻止此文件; os error 4551; uv Failed to spawn"
verify: "Check VerifiedAndReputablePolicyState in HKLM\\SYSTEM\\CurrentControlSet\\Control\\CI\\Policy and confirm import/spawn succeeds without os error 4551."
provenance:
  issue: "#4415"
  source: "MCP intake (dsh), missing_lesson converted by the maintainer"
---

## Problem

在 Windows 11 上通过 `uv` 或 `uvx` 安装 Python 包后，执行 `import` 直接失败：

```text
ImportError: DLL load failed while importing _obstore: 应用程序控制策略已阻止此文件。 (os error 4551)
```

从 `uv` 中启动可执行文件时同样失败：

```text
error: Failed to spawn: <name> — 应用程序控制策略已阻止此文件。 (os error 4551)
```

同一个包在其他机器上运行正常。排障中已排除 `uv` 版本、Python 版本（3.12.14 轮子可用）以及镜像源问题。

## Root Cause

Windows **Smart App Control (SAC)** 处于开启状态（注册表 `HKLM\SYSTEM\CurrentControlSet\Control\CI\Policy` 中的 `VerifiedAndReputablePolicyState = 1`）。它会拒绝加载未签名或无信誉的原生 DLL 与 EXE（错误码 `4551`），例如通过 Rust 编译的 Python 原生扩展 `_obstore.pyd`。

`Unblock-File` 对此无效——Smart App Control 检查的是代码签名与信誉，而不是 Mark-of-the-Web（MOTW）标记。

## Solution

根据实际运行环境选择以下任一方案：

| 方案 | 适用场景 | 优点 | 注意事项 |
| :--- | :--- | :--- | :--- |
| 1. 改用纯 Python / 纯 JS 实现 | 存在无原生扩展的替代包 | 无需修改系统安全策略 | 可能损失部分原生性能 |
| 2. 关闭 Smart App Control | 个人开发机、可接受降低系统防护 | 彻底解除 `.pyd` / EXE 拦截 | **不可逆**，重新开启需重装系统 |
| 3. 换用豁免环境（WSL2 / 容器 / 云主机） | 生产或 CI/CD 流水线 | 保留宿主机 SAC 防护 | 需调整运行环境 |

1. **检查 Smart App Control 状态**（PowerShell）：
   ```powershell
   Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -Name VerifiedAndReputablePolicyState
   ```
   若返回 `1`（强制模式），即确认由 SAC 拦截。
2. **应用替代方案**：
   - 优先改用纯 Python / 纯 JS 实现，绕开依赖原生 `.pyd` / DLL 扩展的包。
   - 或在 WSL2 / Linux 容器 / 云主机中运行该工具链。
   - 若必须在当前 Windows 宿主机运行且无法替换依赖，可在「设置 → 隐私和安全性 → Windows 安全中心 → 应用和浏览器控制」中关闭 Smart App Control（风险自担）。

## Verification

1. 执行上述 PowerShell 命令确认 `VerifiedAndReputablePolicyState` 为 `1`（确认 Smart App Control 正在强制拦截）。
2. 应用上述任一方案后，重新执行 Python `import` 或 `uv` 可执行文件启动命令，确认不再出现 `os error 4551`，问题已解决（verified）。

## Notes

- 官方文档：[Smart App Control overview - Microsoft Learn](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/smart-app-control/smart-app-control-overview)
- `Unblock-File` 仅移除 NTFS Alternate Data Stream 中的 `Zone.Identifier`（MOTW），无法绕过 Smart App Control 的代码签名与信誉校验。
