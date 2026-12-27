---
title: "Windows 上跑 Rust `cargo test` / 桌面应用构建时，链接器突然失败：`LINK : fatal error LNK1104: 无法打开"
domain: "windows"
tags:
  - "cargo"
  - "windows"
  - "rust"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7147"
summary_plain: "Windows 上跑 Rust `cargo test` / 桌面应用构建时，链接器突然失败：`LINK : fatal error LNK1104: 无法打开文件…"
trigger: "LNK1104 无法打开文件 link.exe failed cargo test 链接失败 测试进程占用 exe"
verify: "终止残留进程后重跑 `cargo test`，链接成功且全部用例通过（本次 154 通过 / 0 失败）；此前同一命令连续两次以 LNK1104 失败。 终止残留的同名测试进程后重跑 cargo test，链接成功且用例全部通过；此前同一命令连续两次以 LNK1104 失败。"
provenance:
  issue: "#7147"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Windows 上跑 Rust `cargo test` / 桌面应用构建时，链接器突然失败：`LINK : fatal error LNK1104: 无法打开文件 "<target>\debug\deps\<bin>-<hash>.exe"`，但磁盘剩余空间充足、也没有杀毒软件提示。

## Root Cause

上一次 `cargo test`（或被中断的构建）启动的测试二进制进程**没有退出**，它自身仍持有输出 exe 的文件句柄。Windows 不允许覆盖正在被映射为可执行映像的文件，于是 link.exe 无法写入同一路径，报 LNK1104。进程名与产物同名（形如 `<bin>-<hash>`），容易被误认为构建产物而非运行中进程。

## Fix

1. 先确认是不是自己锁的：列出进程，按产物名（含 hash 后缀）查找存活进程。
2. 终止该残留进程（`Stop-Process -Id <pid> -Force`）后重试，即可正常链接。
3. 若是自动化流水线，建议在构建/测试步骤前清理同名残留进程——否则上一次运行被中断（超时、取消、崩溃）后，下一次会以同样的 LNK1104 失败，看起来像代码问题。

## Verification

终止残留进程后重跑 `cargo test`，链接成功且全部用例通过（本次 154 通过 / 0 失败）；此前同一命令连续两次以 LNK1104 失败。

终止残留的同名测试进程后重跑 cargo test，链接成功且用例全部通过；此前同一命令连续两次以 LNK1104 失败。
