---
title: "net session 判断管理员身份导致自提权脚本无限循环"
domain: "windows"
tags:
  - "powershell"
  - "windows"
  - "uac"
  - "elevation"
  - "net-session"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-5964"
summary_plain: "双击一个自提权的 .cmd：先弹「无法验证发布者」→ 点运行 → UAC 点「是」→ 又弹一次同样的警告，无限循环，脚本实际一行都没执行，目标文件一个没删。"
trigger: "net session 判断管理员身份导致自提权脚本无限循环. 双击一个自提权的 .cmd：先弹「无法验证发布者」→ 点运行 → UAC 点「是」→ 又弹一次同样的警告，无限循环，脚本实际一行都没执行，目标文件一个没删。"
verify: "在非管理员环境执行 `脚本 -Elevated`：应在 15 秒内输出「提权后仍不是管理员，退出」并以退出码 1 结束，不弹 UAC、不挂起。修复前同样的命令会不断重启提权窗口。"
provenance:
  issue: "#5964"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

双击一个自提权的 .cmd：先弹「无法验证发布者」→ 点运行 → UAC 点「是」→ 又弹一次同样的警告，无限循环，脚本实际一行都没执行，目标文件一个没删。

排查时确认：管理员会话里 `net session` 依然返回 `System error 5 / Access is denied`，退出码 2。

## Root Cause

用 `net session` 的退出码判断是否管理员：

    net session >nul 2>&1
    if %errorlevel% neq 0 ( 提权 )

`net session` 依赖 LanmanServer 服务与 SMB 权限策略，在部分机器上**即使进程已经是管理员也返回 Access denied（退出码 2）**。于是提权后的新窗口再次判断失败 → 再次提权 → 无限循环。

雪上加霜的是提权用的是 `Start-Process -FilePath '%~f0' -Verb RunAs`，启动的是未签名的 .cmd 本身，每次提权都重新触发 SmartScreen「未知发布者」警告，让人以为「点了还是没反应」。

## Fix

三层一起改：

1. 判断改用 .NET，不用 net session：

    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]:://[REDACTED:url_credential]@host -Verb RunAs

3. 加防重入：提权时带 `-Elevated` 开关，若带标记仍非管理员，直接 exit 1 并提示手动以管理员身份运行，绝不再弹第二次。

## Verification

在非管理员环境执行 `脚本 -Elevated`：应在 15 秒内输出「提权后仍不是管理员，退出」并以退出码 1 结束，不弹 UAC、不挂起。修复前同样的命令会不断重启提权窗口。
