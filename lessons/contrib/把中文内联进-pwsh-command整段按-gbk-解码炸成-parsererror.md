---
title: "把中文内联进 pwsh -Command，整段按 GBK 解码炸成 ParserError"
domain: "windows"
tags:
  - "powershell"
  - "encoding"
  - "command-line"
  - "gbk"
  - "utf-8"
  - "parsererror"
  - "windows"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-6621"
summary_plain: "用 `pwsh -Command \"...\"` 执行一段带中文的 here-string（准备把几段中文追加到 markdown 文档里），命令整体失败： ``` ParserError: Line | 21 |…"
trigger: "把中文内联进 pwsh -Command，整段按 GBK 解码炸成 ParserError. 用 `pwsh -Command \"...\"` 执行一段带中文的 here-string（准备把几段中文追加到 markdown 文档里），命令整体失败： ``` ParserError: Line | 21 |…"
verify: "拼接后 `Get-Content -Encoding utf8` 读回，中文正常（无 `鈥`/`锟斤拷`/替换字符），行数等于 原文件行数 + 追加内容行数。"
provenance:
  issue: "#6621"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

用 `pwsh -Command "..."` 执行一段带中文的 here-string（准备把几段中文追加到 markdown 文档里），命令整体失败：

```
ParserError:
Line |
  21 |  "**���ؼ�Ȩ**��18899 Ҫ�� key �� ...
     |    ~
```

报错里引用的那一行已经是乱码（`���ؼ�Ȩ`），提示 `Unexpected token` 之类的解析错误，整条命令一行都没执行。同一段中文如果写成 .ps1 文件再执行、或先落到文件里再拼接，就完全正常。

## Root Cause

`-Command` 的参数不是字节直传：它要经过 Windows 控制台/进程参数这一层，非 ASCII 文本在这里被按当前代码页（简体中文环境是 GBK/CP936）解码，而原文是 UTF-8。于是中文先被破坏成替换字符，再交给 PowerShell 语法分析器，解析器看到的就是非法 token —— 结果是「语法错误」，而不是「编码错误」，误导方向。

这跟「.ps1 文件缺 UTF-8 BOM 导致 PS 5.1 按 GBK 读文件」是同一类病的另一条入口：那条是**读文件**时猜错编码，这条是**命令行参数**传递时被转码。文件那条可以靠加 BOM 治，命令行这条没有 BOM 可加。

`-Command` 的参数在 Windows 上要经过代码页转换（简体中文环境为 GBK/CP936），UTF-8 的中文在这一层被打成替换字符，语法分析器拿到的是非法 token，于是报 ParserError 而不是编码错误，排查方向被带偏。

## Fix

含中文（或任何非 ASCII）的正文不要内联进 `-Command`。分两步：

1. 用写文件的工具（编辑器 / write 工具 / `Set-Content -Encoding utf8` 的上一跳）把要追加的中文落到一个临时文件；
2. 再用一条**纯 ASCII** 的命令做拼接：

```powershell
$dst = '<PATH>'
$src = Join-Path $env:TEMP 'append.md'
$body = Get-Content $dst -Raw -Encoding utf8
$add  = Get-Content $src -Raw -Encoding utf8
Set-Content -Path $dst -Value ($body.TrimEnd() + "`n" + $add) -Encoding utf8 -NoNewline
Remove-Item $src -Force
```

如果是脚本逻辑本身含中文，写成 `.ps1` 文件（UTF-8 with BOM）再 `pwsh -File` 执行，不要塞进 `-Command`。
含非 ASCII 的正文一律不内联进 `-Command`：先用文件写入工具落到临时 UTF-8 文件，再用纯 ASCII 命令 `Get-Content -Raw -Encoding utf8` + `Set-Content -Encoding utf8` 拼接；脚本逻辑含中文就写成带 BOM 的 .ps1 再 `pwsh -File` 执行。

## Verification

拼接后 `Get-Content -Encoding utf8` 读回，中文正常（无 `鈥`/`锟斤拷`/替换字符），行数等于 原文件行数 + 追加内容行数。
