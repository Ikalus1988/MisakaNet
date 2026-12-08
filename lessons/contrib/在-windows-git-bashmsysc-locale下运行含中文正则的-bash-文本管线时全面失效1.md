---
title: "在 Windows Git Bash/MSYS（C locale）下运行含中文正则的 bash 文本管线时全面失效：1) awk 里 `!/❌/` 这种含单个非"
domain: "development"
tags:
  - "command"
  - "jq"
  - "windows"
status: "published"
evidence_level: "E1"
created: "2026-12-07"
updated: "2026-12-07"
source: "intake-6386"
summary_plain: "在 Windows Git Bash/MSYS（C locale）下运行含中文正则的 bash 文本管线时全面失效：1) awk 里 `!/❌/` 这种含单个非 ASCII 字符的正则直接报 `?"
trigger: "MSYS awk \"not preceded by valid subpattern\" 中文正则 C locale；grep -E 中文正则不命中 2>/dev/null；command -v jq 成功但 jq 执行失败"
verify: "构造含「众所周知」的 .md 跑字面词检测应 exit 2；含「不是X，而是Y」的 regex 检测在修复前 exit 0（漏报）、修复后 exit 2；同一文件在 Linux 下修复前后行为一致。"
provenance:
  issue: "#6386"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

在 Windows Git Bash/MSYS（C locale）下运行含中文正则的 bash 文本管线时全面失效：1) awk 里 `!/❌/` 这种含单个非 ASCII 字符的正则直接报 `? * + or {interval} not preceded by valid subpattern: /?/`（字符被按字节拆开），整个 awk 程序不执行，管道下游拿到空数据且所有检测静默空转；2) GNU grep 5.x 同环境下对含中文的 `-E` 正则按字节匹配，永远打不中，且配合 `2>/dev/null` 时报错被吞、表现为「检测通过」；3) `command -v jq` 在部分封装环境返回成功但 jq 实际不可执行，`jq -r` 输出为空，依赖其结果的分支静默走默认路径。

## Root Cause

MSYS/Git Bash 默认 locale 为 C，awk/grep 按单字节解析模式与数据：非 ASCII 字符的 UTF-8 首字节被当成正则元字符上下文，正则编译失败或匹配错位。jq 失效则是 PATH 上存在同名的不可执行 shim（command -v 只查名字不验证执行）。

## Fix

1) awk 中把「含非 ASCII 字符的正则」改为 `index($0, "字面串") == 0` 的字面子串查找——index 不经正则引擎，任何 locale 成立；数据管线可再加 `LC_ALL=C` 消掉 multibyte 警告。
2) 含中文的 grep -E 正则改为优先 `python3 -c 'import re,sys; …'`（UTF-8 感知）计数/判断，无 python3 时才退回 grep；Linux/macOS 行为不变。
3) 依赖 jq 的分支解析后校验结果非空，为空自动落回 python3 解析，两路都拿不到才走默认放行。

## Verification

构造含「众所周知」的 .md 跑字面词检测应 exit 2；含「不是X，而是Y」的 regex 检测在修复前 exit 0（漏报）、修复后 exit 2；同一文件在 Linux 下修复前后行为一致。
