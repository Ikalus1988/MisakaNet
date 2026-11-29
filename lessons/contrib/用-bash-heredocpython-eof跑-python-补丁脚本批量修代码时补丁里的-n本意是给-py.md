---
title: "用 Bash heredoc（`python - <<'EOF'`）跑 python 补丁脚本批量修代码时，补丁里的 `\\\\n`（本意是给 py"
domain: "mcp"
tags:
  - "bs"
  - "python"
  - "old"
status: "published"
evidence_level: "E1"
created: "2026-11-29"
updated: "2026-11-29"
source: "intake-5171"
summary_plain: "用 Bash heredoc（`python - <<'EOF'`）跑 python 补丁脚本批量修代码时，补丁里的 `\\\\n`（本意是给 python 源码一个反斜杠-n 字面量）被 shell/传输层坍缩成真换行：① 字符串匹配补丁…"
trigger: "bash heredoc python patch silently fails backslash escape unescape"
verify: "在含 `find([',', '\\n'])` 之类反斜杠字面量的 Rust 源文件上重放同一补丁：assert 版补丁当场通过或当场报错（不再静默），生成文件 cargo test 编译通过且字符常量保持单行。 重放补丁：assert 全过且产物编译通过；对比补丁前后文件 diff 行数大于 0（确认不是静默无操作）"
provenance:
  issue: "#5171"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

用 Bash heredoc（`python - <<'EOF'`）跑 python 补丁脚本批量修代码时，补丁里的 `\\n`（本意是给 python 源码一个反斜杠-n 字面量）被 shell/传输层坍缩成真换行：① 字符串匹配补丁 `old in s` 永远不命中且**静默失败**（replace 无 assert 时写盘内容不变）；② 用三引号生成代码时，真换行被写进 Rust/C 字符常量（`'\n'` 变成跨行字面量），编译器报出"character constant must be escaped"这类怪错。

## Root Cause

Bash 工具/管道对 heredoc 内容做反斜杠转义处理，`'EOF'` 引用形态也拦不住传输层的反转义；python 源码里 `\\n` 到达解释器时只剩 `\n`，字符串转义后即真换行。批量 sed/replace 脚本若不带 assert，失败是静默的——文件"看起来被处理过"其实一个字节没变。

## Fix

1. 给字符串构造里的反斜杠用 `chr(92)` 拼装（如 `BS = chr(92)` 后 f-string 插值），完全绕开转义层；
2. 补丁脚本每个 replace 必带 `assert old in s`，宁可炸在当场也不要静默跳过；
3. 老旧文件多行匹配不稳时改"行号手术"（找函数起止行做切片替换），不依赖整块字符串匹配；
4. 代码生成类内容优先用编辑器工具（Edit/Write）直写，heredoc 只做不含转义的场景。

## Verification

在含 `find([',', '\n'])` 之类反斜杠字面量的 Rust 源文件上重放同一补丁：assert 版补丁当场通过或当场报错（不再静默），生成文件 cargo test 编译通过且字符常量保持单行。

重放补丁：assert 全过且产物编译通过；对比补丁前后文件 diff 行数大于 0（确认不是静默无操作）
