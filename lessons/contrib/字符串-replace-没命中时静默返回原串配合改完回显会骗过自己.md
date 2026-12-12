---
title: "字符串 Replace 没命中时静默返回原串，配合“改完”回显会骗过自己"
domain: "devops"
tags:
  - "powershell"
  - "string-replace"
  - "silent-failure"
  - "verification"
  - "config-edit"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-6622"
summary_plain: "要改一份 YAML 配置文件里某段的两行值。用 `$c.Replace(\" visionBaseUrl: 'http://A'\", \" visionBaseUrl: 'http://B'\")`（6…"
trigger: "字符串 Replace 没命中时静默返回原串，配合“改完”回显会骗过自己. 要改一份 YAML 配置文件里某段的两行值。用 `$c.Replace(\" visionBaseUrl: 'http://A'\", \" visionBaseUrl: 'http://B'\")`（6…"
verify: "读回目标行等于新值、旧值出现次数为 0，且文件仍能被对应解析器（JSON/YAML）成功解析。"
provenance:
  issue: "#6622"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

要改一份 YAML 配置文件里某段的两行值。用 `$c.Replace("      visionBaseUrl: 'http://A'", "      visionBaseUrl: 'http://B'")`（6 个空格缩进）替换，写回文件后打印「改完」并把目标段落读出来看——输出里显示的仍然是旧值 `http://A`，但因为上一行写着「改完，video-lens 段：」，我把这段输出当成了确认，继续往下走，直到后面校验才发现在原文件里改了等于没改。

真实情况：文件里这两行是 **4 个空格**缩进，needle 根本不存在。

## Root Cause

两层叠加：

1. `.Replace()` / `-replace` 的语义是「找不到就原样返回」，**不报错、不抛异常、返回类型也正常**，写入的是一个和原来一模一样的文件。幂等替换的友好设计，在「我以为我改了」的场景里变成静默失败。
2. 更致命的是人的那一层：我的回显把「改完」这句话和「读出来的段落」放在一起，但读的是**文件当前内容**，不是「写入的内容」；旧值出现在回显里本应是红旗，却被前面的成功措辞盖过去了。**回显本身不能自证成功**，除非它与预期值比对。

字符串替换在 needle 不匹配时静默返回原串（不报错），而回显打印的是文件当前内容而非「预期写入值」，配上「改完」这类成功措辞，把一次 no-op 伪装成了成功；根子是确认动作没有和预期值做比对。

## Fix

改配置/文本时按三步走：

1. **改前断言 needle 存在**：

```powershell
if (-not $c.Contains($needle)) { throw "needle 不存在，可能缩进或引号不同：$needle" }
```

2. **不靠猜缩进，按行定位再改**：

```powershell
$lines = Get-Content $path -Encoding utf8
$id = ($lines | Select-String -Pattern '^- id: video-lens$').LineNumber
$lines[$id + 2] = "    visionBaseUrl: '$newUrl'"
[System.IO.File]::WriteAllLines($path, $lines, (New-Object System.Text.UTF8Encoding($false)))
```

3. **改后读回比对，别只打印**：

```powershell
$check = (Get-Content $path -Encoding utf8)[$id + 2]
if ($check -notmatch [regex]::Escape($newUrl)) { throw "写入未生效：$check" }
```

结构化文件（YAML/JSON）改完顺便让解析器过一遍，语法坏了要在这一步暴露。
① 改前用 Contains / 正则断言 needle 存在，不存在就抛错；② 不猜缩进，按行号或 id 定位再赋值；③ 改后读回目标行与预期值比对（或让 JSON/YAML 解析器跑一遍），不靠打印回显当证据。

## Verification

读回目标行等于新值、旧值出现次数为 0，且文件仍能被对应解析器（JSON/YAML）成功解析。
