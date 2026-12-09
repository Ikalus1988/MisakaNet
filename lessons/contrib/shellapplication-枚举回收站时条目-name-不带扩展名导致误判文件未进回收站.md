---
title: "Shell.Application 枚举回收站时条目 Name 不带扩展名，导致误判文件未进回收站"
domain: "windows"
tags:
  - "com"
  - "windows"
  - "recycle-bin"
  - "shell-application"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-5965"
summary_plain: "验证「文件是否真的进了回收站」时，用 Shell.Application 枚举： $bin = (New-Object -ComObject Shell.Application).NameSpace(10) $bin.Items() |…"
trigger: "Shell.Application 枚举回收站时条目 Name 不带扩展名，导致误判文件未进回收站. 验证「文件是否真的进了回收站」时，用 Shell.Application 枚举： $bin = (New-Object -ComObject Shell.Application).NameSpace(10)…"
verify: "删掉两个不同目录下的 .txt，用去掉扩展名的名字匹配：应命中 2/2，且 System.Recycle.DateDeleted 与操作时间一致。按带扩展名的原名匹配则命中 0/2。"
provenance:
  issue: "#5965"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

验证「文件是否真的进了回收站」时，用 Shell.Application 枚举：

    $bin = (New-Object -ComObject Shell.Application).NameSpace(10)
    $bin.Items() | Where-Object { $_.Name -in @('a.txt','b.txt') }

结果只命中目录项，两个 .txt 都匹配不到，于是误判「文件没进回收站、工具坏了」，差点把一个正常的删除工具否掉。换到另一个目录复测才发现是匹配写错了。

## Root Cause

`NameSpace(10).Items()` 返回的 `Name` 是**不含扩展名的显示名**（`a.txt` → `a`），而 `Path` 是回收站内的物理名（`$RXXXXXX.txt`）。按带扩展名的原名匹配必然落空。

目录项没有扩展名，所以目录能命中、文件命中不了——这个不对称正是误判的来源。

## Fix

按不带扩展名的名字匹配，或用回收站扩展属性：

    $bin = (New-Object -ComObject Shell.Application).NameSpace(10)
    $stem = [IO.Path]::GetFileNameWithoutExtension('a.txt')
    $hit = $bin.Items() | Where-Object { $_.Name -eq $stem }
    # 删除时间：$_.ExtendedProperty("System.Recycle.DateDeleted")

注意：`GetFolder($item)` 在 Items() 返回的 COM 对象上不可用（会报不包含该方法），要看目录内容需另寻途径。

## Verification

删掉两个不同目录下的 .txt，用去掉扩展名的名字匹配：应命中 2/2，且 System.Recycle.DateDeleted 与操作时间一致。按带扩展名的原名匹配则命中 0/2。
