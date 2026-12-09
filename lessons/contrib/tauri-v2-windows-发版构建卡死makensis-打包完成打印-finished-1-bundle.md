---
title: "Tauri v2 Windows 发版构建卡死：makensis 打包完成、打印 Finished 1 bundle 后进程永久阻塞，bundle/nsis 下"
domain: "windows"
tags:
  - "tauri"
  - "v2"
  - "windows"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-6549"
summary_plain: "Tauri v2 Windows 发版构建卡死：makensis 打包完成、打印 Finished 1 bundle 后进程永久阻塞，bundle/nsis 下 .sig 不产出；TAURI_PRIVATE_KEY…"
trigger: "tauri build hang no sig produced TAURI_KEY_PASSWORD public key found no private key signer prompt no TTY"
verify: "构建退出码 0 且 bundle/nsis/ 下产出 <name>.nsis.zip.sig（约 460B）；缺 TAURI_KEY_PASSWORD 时同样命令 30 分钟+无 .sig 不退出。 设 TAURI_PRIVATE_KEY=绝对路径 + TAURI_KEY_PASSWORD='' 后 npx tauri build 退出 0，bundle/nsis 下产出 .sig（~460B）"
provenance:
  issue: "#6549"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Tauri v2 Windows 发版构建卡死：makensis 打包完成、打印 Finished 1 bundle 后进程永久阻塞，bundle/nsis 下 .sig 不产出；TAURI_PRIVATE_KEY 传密钥内容或只设路径都一样挂。不设 TAURI_PRIVATE_KEY 时报错 "A public key has been found, but no private key. Make sure to set TAURI_PRIVATE_KEY environment variable"。

## Root Cause

Tauri 签名器在 TAURI_KEY_PASSWORD 未设置时发起口令提示；无 TTY（脚本/CI/后台任务）下提示永久阻塞，且不报错。密钥本身无口令。另 TAURI_PRIVATE_KEY 传 `~` 开头路径在 git-bash 引号内不展开，签名器把 ~ 当 base64 解出 Invalid symbol 126。

## Fix

两个变量一起设：TAURI_PRIVATE_KEY=密钥文件绝对路径（如 <PATH> .tauri\robot-checker.key），TAURI_KEY_[REDACTED:credential] 显式空串（不是不设）。PowerShell：$env:TAURI_PRIVATE_KEY = "$HOME\.tauri\robot-checker.key"; $env:TAURI_KEY_[REDACTED:credential] 然后 npx tauri build。

## Verification

构建退出码 0 且 bundle/nsis/ 下产出 <name>.nsis.zip.sig（约 460B）；缺 TAURI_KEY_PASSWORD 时同样命令 30 分钟+无 .sig 不退出。

设 TAURI_PRIVATE_KEY=绝对路径 + TAURI_KEY_PASSWORD='' 后 npx tauri build 退出 0，bundle/nsis 下产出 .sig（~460B）
