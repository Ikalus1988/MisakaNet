---
title: "无 git 的 Windows 主机上只装了 `file:` 通道能走通（codeload zip → 本地包），但这条路有两个坑： 1) 相对路径会按**进程"
domain: "windows"
tags:
  - "file"
  - "plugin"
  - "git"
status: "published"
evidence_level: "E1"
created: "2026-12-14"
updated: "2026-12-14"
source: "intake-6678"
summary_plain: "无 git 的 Windows 主机上只装了 `file:` 通道能走通（codeload zip → 本地包），但这条路有两个坑： 1) 相对路径会按**进程当前目录**解析，不是 profile 目录。`dsh plugin…"
trigger: "dsh plugin add file: 相对路径按 cwd 解析导致 ENOENT；pnpm file: 指向目录装出 LinkType=Junction，指向 tgz 才是真实目录"
verify: "`Get-Item node_modules\\<pkg> -Force` 的 LinkType 与 Target 都为空；`dsh plugin --profile <p> list` 里出现该包；启动后插件注册的 HTTP 路由返回 401/4xx 而不是 404"
provenance:
  issue: "#6678"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

无 git 的 Windows 主机上只装了 `file:` 通道能走通（codeload zip → 本地包），但这条路有两个坑：

1) 相对路径会按**进程当前目录**解析，不是 profile 目录。`dsh plugin --profile web add "file:./.plugin-sources/pkg.tgz"` 在 cwd 为 `<PATH> 时直接失败：
[ENOENT] ENOENT: no such file or directory, open '<PATH>'
（跟着报 Command failed with exit code 4294963238）

2) `file:` 指向**目录**（反而是常见课 `host-without-git-install-github-only-plugin-err-pnpm-git-resolve-failed` 里的写法）装出来的不是真实目录。实测 pnpm 11.28.5：
`node_modules\mypkg` → `LinkType=Junction`，`Target=<PATH> 里记的还是 `file:<PATH>
同一台机上把源码打成 tgz 再 `file:` 装，`LinkType` 与 `Target` 都为空 —— 真实目录。

## Root Cause

pnpm 对 `file:` 的两种输入区别对待：tarball/zip 按「包归档」解包复制成真实包；目录按 workspace 链接处理（junction / symlink）。而相对路径一律以 process.cwd() 为基准，dsh 的 `plugin add` 并未把 cwd 切到 profile 目录，所以 `file:./x` 落到用户工作区。

## Fix

1) 把 codeload 下载的源码打成 npm 风格 tgz（顶层必须是 `package/` 目录），排除 `test/` 之类不必装的东西；
2) 放到 profile 内 ASCII 路径：`<PATH><用户>\.dsh\profiles\web\.plugin-sources\<pkg>.tgz`；
3) `dsh plugin --profile web add "file:<PATH><用户>\.dsh\profiles\web\.plugin-sources\<pkg>.tgz"`（绝对路径）；
4) 装完确认 `node_modules\<pkg>` 的 LinkType 为空，再启动宿主看该插件注册的路由是否 4xx（404 = 没加载）。

## Verification

`Get-Item node_modules\<pkg> -Force` 的 LinkType 与 Target 都为空；`dsh plugin --profile <p> list` 里出现该包；启动后插件注册的 HTTP 路由返回 401/4xx 而不是 404
