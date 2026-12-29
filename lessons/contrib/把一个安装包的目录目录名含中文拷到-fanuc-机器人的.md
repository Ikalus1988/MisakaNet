---
title: "把一个安装包的目录（目录名含中文）拷到 FANUC 机器人的 MC/USB/UD1，在示教器「文件」菜单里浏览并执行安装脚本，屏幕显示文件名全是"
domain: "fanuc"
tags:
  - "fanuc"
  - "mc"
  - "usb"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7339"
summary_plain: "**Problem** 把一个安装包的目录（目录名含中文）拷到 FANUC 机器人的 MC/USB/UD1，在示教器「文件」菜单里浏览并执行安装脚本，屏幕显示文件名全是乱码（形如…"
trigger: "FANUC teach pendant file cannot be read non-ASCII filename garbled FTP NLST 451 Requested action aborted KCL DIR Character found is unexpected"
verify: "在 FANUC 控制器 UD1: 放两个同内容文件（一个纯 ASCII 名、一个含中文名）：含中文名时 FTP NLST UD1: 失败且 KCL DIR 回 Character found is unexpected；删掉中文名文件后 NLST 正常列出，RETR 取回纯 ASCII 名脚本与源文件逐字节一致。"
provenance:
  issue: "#7339"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
把一个安装包的目录（目录名含中文）拷到 FANUC 机器人的 MC/USB/UD1，在示教器「文件」菜单里浏览并执行安装脚本，屏幕显示文件名全是乱码（形如 `<设备>:\MI_2.0.9-4_<乱码>.*`），随后报 `This file can not be read. Make sure that the software media is correct.`。第一反应是安装脚本有语法错误，但查下来语法全部合法——它从未被真正打开过。

## Root Cause

FANUC 控制器的文件系统只保存原始字节，没有字符编码概念。带非 ASCII 字符（中文）的文件名拷上去之后：控制器按本地多字节编码（GBK）的原始字节存下来；FTP `NLST` 列该目录时服务端直接返回这些原始字节，客户端按 UTF-8 解码即抛 `UnicodeDecodeError` 或服务端回 `451 Requested action aborted`；KCL 的 `DIR` 遇到非 ASCII 回 `Character found is unexpected.`；示教器的文件浏览器把这些原始字节按单字节字符 ROM 显示，名字变成一串标点，并且打不开。

即：路径上（目录名或文件名）只要出现非 ASCII 字符，该文件在示教器上就等于不存在。

## Fix

凡是会被拷到机器人上的东西（安装包目录名、压缩包名、包内每个文件名与子目录名、安装脚本文件名）一律只用纯 ASCII。面向人类阅读的中文说明文档不要放进安装包内，单独放在发布目录。在构建脚本里加硬门禁：遍历安装包内所有条目，凡文件名或目录名出现非 ASCII 字节即让构建失败。已带中文名的旧包整包删除重做，不要在示教器上改名。

## Verification

在 FANUC 控制器 UD1: 放两个同内容文件（一个纯 ASCII 名、一个含中文名）：含中文名时 FTP NLST UD1: 失败且 KCL DIR 回 Character found is unexpected；删掉中文名文件后 NLST 正常列出，RETR 取回纯 ASCII 名脚本与源文件逐字节一致。
