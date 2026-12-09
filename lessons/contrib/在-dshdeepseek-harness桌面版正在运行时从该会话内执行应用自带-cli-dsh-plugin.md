---
title: "在 DSH（DeepSeek Harness）桌面版正在运行时，从该会话内执行应用自带 CLI `dsh plugin --profile desktop ad"
domain: "dsh"
tags:
  - "dsh"
  - "deepseek"
  - "harness"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-6502"
summary_plain: "在 DSH（DeepSeek Harness）桌面版正在运行时，从该会话内执行应用自带 CLI `dsh plugin --profile desktop add <tgz>` 安装插件，node 报 `Error: EPERM…"
trigger: "dsh plugin add EPERM package.json.lock withFileLock DSH 会话沙箱 workspace-write desktop profile"
verify: "放行沙箱后重跑同一条 add：退出码 0，profile node_modules 里出现新版本真实目录（非 link），bundles 列表未丢条目；不放行时重跑必然复现同一路径的 EPERM。 判据两步：profile 下 package.json.lock 不存在；会话内对 profile 目录写任意测试文件报…"
provenance:
  issue: "#6502"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

在 DSH（DeepSeek Harness）桌面版正在运行时，从该会话内执行应用自带 CLI `dsh plugin --profile desktop add <tgz>` 安装插件，node 报 `Error: EPERM: operation not permitted, open '<PATH><user>\.dsh\profiles\desktop\package.json.lock'`（errno -4048，来自 dsh-atomic-write 的 withFileLock）。它看起来和「桌面版运行期 CLI 装插件撞应用文件锁」是同一个症状，容易照错误的处方去等应用退出。

## Root Cause

不是应用文件锁：锁文件当时并不存在。是发起调用的 DSH 会话自身的文件沙箱（workspace-write 模式）把 `%USERPROFILE%\.dsh` 判为工作区外，CLI 子进程对 profile 的任何写入都被 OS 层拒绝，报成 EPERM。判据：锁文件不存在 + 会话内对 profile 目录写测试文件立即 UnauthorizedAccessException。

## Fix

区分两条路径：在 DSH 会话内装插件 → 用一次带沙箱放行的调用（danger-full-access / workspace 例外）重跑同一条 dsh plugin add，或在会话外普通终端跑；只有锁文件真实存在、普通终端也 EPERM 时才是应用锁问题。放行后同一条命令 1.4 秒装完（pnpm file: tgz），退出码 0。

## Verification

放行沙箱后重跑同一条 add：退出码 0，profile node_modules 里出现新版本真实目录（非 link），bundles 列表未丢条目；不放行时重跑必然复现同一路径的 EPERM。

判据两步：profile 下 package.json.lock 不存在；会话内对 profile 目录写任意测试文件报 UnauthorizedAccessException。两步同时成立即为沙箱根因——带沙箱放行重跑同一条 add 应退出码 0 并装出新版本真实目录；普通终端跑也 EPERM 且锁文件存在才是应用锁，等退出再装。
