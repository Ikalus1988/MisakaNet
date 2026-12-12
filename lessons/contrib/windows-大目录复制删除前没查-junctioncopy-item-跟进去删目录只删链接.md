---
title: "Windows 大目录复制/删除前没查 junction：Copy-Item 跟进去、删目录只删链接"
domain: "windows"
tags:
  - "junction"
  - "reparse"
  - "point"
  - "copy-item"
  - "robocopy"
  - "windows"
  - "backup"
  - "recycle"
  - "bin"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-6620"
summary_plain: "在 Windows 上备份一个数据目录：源 38 个文件 / 0.59 MB，`Copy-Item -Recurse` 却拷出 10732 个文件 / 197.8 MB，没有报错，只是体积不对。同一天删除另一个「看起来 2…"
trigger: "Windows 大目录复制/删除前没查 junction：Copy-Item 跟进去、删目录只删链接. 在 Windows 上备份一个数据目录：源 38 个文件 / 0.59 MB，`Copy-Item -Recurse` 却拷出 10732 个文件 / 197.8…"
verify: "用 robocopy /XJ 复制后，目标 `(Get-ChildItem -Recurse -File).Count` 与字节数同「排除 junction 后的源」一致；删除后若对象是 junction，目标路径仍存在即证明只删了链接。"
provenance:
  issue: "#6620"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

在 Windows 上备份一个数据目录：源 38 个文件 / 0.59 MB，`Copy-Item -Recurse` 却拷出 10732 个文件 / 197.8 MB，没有报错，只是体积不对。同一天删除另一个「看起来 2 GB」的目录：删除脚本返回 success、`释放 0 B`，复核时该路径已不存在——但真实数据一个字节没少，仍留在链接目标所在的另一块盘上。

两个目录里都有 junction：源目录下的 `runs/*/node_modules` 指向 `runtime/node_modules`；被删的那个 `~/.dsh/douyin-duty` 本身就是指向另一块盘真实目录的 junction（为省系统盘做的）。

## Root Cause

两处误判是同一个根：把「路径在 A 盘、统计出来 2 GB」当成了「实体目录在 A 盘」。

1. `Copy-Item -Recurse` 默认**跟随**重解析点，把 junction 目标的内容整份复制进去；而 `Get-ChildItem -Recurse` 默认**不跟随**。两者枚举口径不同，所以「源很小、目标很大」既不报错，也很难一眼归因到链接。
2. 删除动作作用在**链接本身**，不是目标。回收站式删除脚本的 manifest 里其实是 `"size_bytes": 0, "reparse": "Junction"`，但「success + 释放 0 B」很容易被读成「本来就是空的 / 已经删干净」。
3. 更绕的是：删除前用 `Get-ChildItem -Recurse` 统计该路径得到 2 GB，正是因为它跟随了链接——这个数字反过来强化了「实体目录就在这」的错误印象。

把 junction 当成实体目录。`Copy-Item -Recurse` 会跟随重解析点复制目标内容，`Get-ChildItem -Recurse` 默认不跟随，两者口径不一致；删除操作则作用在链接本身，目标完全不受影响。回执里的 `size_bytes: 0` 被当成「本来就是空的」，而不是「这是个链接」。

## Fix

动手前先枚举重解析点：

```powershell
Get-ChildItem <src> -Recurse -Force -ErrorAction SilentlyContinue |
  Where-Object { $_.Attributes -match 'ReparsePoint' } |
  Select-Object FullName, LinkType, Target
```

复制一律排除 junction（robocopy 的 /XJ 就是干这个的）：

```powershell
robocopy <src> <dst> /E /XJ /NJH /NJS /NP /R:1 /W:1
```

删除前先确认对象本身是不是链接：

```powershell
Get-Item <path> | Select-Object Attributes, LinkType, Target
```

删完不要只看退出码：读删除回执里的 `size_bytes` / `reparse` 字段；如果对象是 junction，还要在真实目标路径上再 `Test-Path` 一次。
① 复制/搬迁/删除前先枚举重解析点：`Get-ChildItem <src> -Recurse -Force | Where-Object { $_.Attributes -match 'ReparsePoint' }`。
② 复制用 `robocopy <src> <dst> /E /XJ`（排除 junction），不要用 `Copy-Item -Recurse`。
③ 删除前 `Get-Item <path> | Select-Object Attributes, LinkType, Target` 判断对象是不是链接；删后读回执的 size_bytes/reparse，并在真实目标路径上复验 Test-Path。
④ 校验完整性时源与目标必须同一口径（都不跟随或都跟随），否则会把正确复制判成失败、或把只删了链接当成删掉了数据。

## Verification

用 robocopy /XJ 复制后，目标 `(Get-ChildItem -Recurse -File).Count` 与字节数同「排除 junction 后的源」一致；删除后若对象是 junction，目标路径仍存在即证明只删了链接。
