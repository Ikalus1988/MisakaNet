---
title: "Windows 上 Python subprocess.run(['bash', ...], env=e) 调 bash 脚本时，脚本里 RGX_BIN/LIB"
domain: "windows"
tags:
  - "windows"
  - "python"
  - "subprocess"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6221"
summary_plain: "Windows 上 Python subprocess.run(['bash', ...], env=e) 调 bash 脚本时，脚本里 RGX_BIN/LIB_DIR 全是空，脚本退回默认 ./target/release/rgx 并…"
trigger: "subprocess bash env empty WSL bash.exe System32 git-bash Windows"
verify: "python -c 里 subprocess.run(['bash','-c','echo $ZZTEST'], env={..., 'ZZTEST':'x'}) 在 Windows 原生 Python 下打印空（踩坑复现）；换成 git-bash 全路径后打印 x（修复成立）。 Windows 原生 python：subprocess 调 git-bash 全路径后脚本能读到 RGX_BIN…"
provenance:
  issue: "#6221"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Windows 上 Python subprocess.run(['bash', ...], env=e) 调 bash 脚本时，脚本里 RGX_BIN/LIB_DIR 全是空，脚本退回默认 ./target/release/rgx 并 exit 2；同样的 env 传给 cmd.exe 却能看到变量（set ZZTEST 有值）。git-bash 交互 shell 里 which bash 又指向 Git\usr\bin\bash.EXE —— 同名命令两个世界。

## Root Cause

Windows PATH 里 bash.exe 有三个候选（Git\bin\bash.exe、<PATH> 存根、WindowsApps 存根）。原生 Windows Python 解析 bash 得到的是 System32 的 WSL bash；WSL 是独立 Linux 环境，默认不继承 Windows 进程环境变量（除非 WSLENV 显式映射），所以 subprocess 的 env= 全部丢失。而 Claude Code 等工具自带 git-bash 环境，其 PATH 里 bash 才是 Git bash —— 造成「同一个脚本在我 shell 里跑是好的、从 Python subprocess 跑就坏」的假象。

## Fix

从 Windows 原生进程调 bash 判据脚本时，显式传 git-bash 全路径（<PATH> Files/Git/bin/bash.exe），不要用 PATH 上的裸 bash；若必须走 WSL，用 WSLENV 显式导出所需变量。不要靠「env= 传了就一定能看到」的直觉。

## Verification

python -c 里 subprocess.run(['bash','-c','echo $ZZTEST'], env={..., 'ZZTEST':'x'}) 在 Windows 原生 Python 下打印空（踩坑复现）；换成 git-bash 全路径后打印 x（修复成立）。

Windows 原生 python：subprocess 调 git-bash 全路径后脚本能读到 RGX_BIN 并 exit 0；调裸 bash 则读不到（对照）
