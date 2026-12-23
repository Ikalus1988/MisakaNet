---
title: "KTRANS V9.40 写 KAREL：几处按通用语言直觉写的代码编译不过或运行时把任务打死，报错位置不指向真因。症状：1) `ROUTINE A(s : S"
domain: "fanuc"
tags:
  - "p_str"
  - "ktrans"
  - "v9"
status: "published"
evidence_level: "E1"
created: "2026-12-23"
updated: "2026-12-23"
source: "intake-6921"
summary_plain: "KTRANS V9.40 写 KAREL：几处按通用语言直觉写的代码编译不过或运行时把任务打死，报错位置不指向真因。症状：1) `ROUTINE A(s : STRING, w : INTEGER) : STRING` 报 `\";\"…"
trigger: "KTRANS KAREL compile error ; or ) expected Id must be defined before this use LENGTH Expression ROUTINE return type does not match DIV integer division FROM imp"
verify: "KTRANS V9.40 最小对照编译：`A(s, t : STRING)`→Translation successful；`A(s : STRING, w : INTEGER)`→`\";\" or \")\" expected`；`b = a DIV 2`→successful、`b = a / 2`→类型不匹配；`LENGTH(x)`→`Id must be defined before…"
provenance:
  issue: "#6921"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

KTRANS V9.40 写 KAREL：几处按通用语言直觉写的代码编译不过或运行时把任务打死，报错位置不指向真因。症状：1) `ROUTINE A(s : STRING, w : INTEGER) : STRING` 报 `";" , new line, or ")" expected.`，而 `A(s, t : STRING)` 通过、`A(a, b, c : INTEGER)` 通过；2) `LENGTH(x)`/`LEN(x)` 报 `Id must be defined before this use`；3) `b = a / 2`（均 INTEGER）报 `Expression ROUTINE return type does not match value being returned`；4) 程序 A 里带 `SELECT ... OF ... ENDSELECT` 分派的例程，被程序 B 以 `FROM A` 导入后调用，B 的任务被直接打死（无报警、无完成标志、变量停在调用前一句），换成同语义但无 SELECT 分派的直接 RETURN 例程则一切正常。

## Root Cause

1) KAREL 形参表**只允许一个「名字列表 : 类型」组**：`A(s, t : STRING)` 合法，`A(s : STRING, w : INTEGER)` 非法，同类型写两组 `A(a, b : INTEGER, c : INTEGER)` 也非法 —— 不是不能混类型，是只能有一组。
2) KAREL 字符串是定长空格填充，语言层没有取串长的内建（`LEN`/`LENGTH` 都不是，加 `%INCLUDE strng` 也无效）。
3) `/` 产出 REAL，整数除法是 `DIV`。
4) 跨程序 FROM 导入的例程内部若用 SELECT 分派，导入调用在运行时会打死调用方任务（实测行为，文档无提示）。

## Fix

1) 形参表写成单组 `ROUTINE F(a, b, c : INTEGER)`；需要同时传字符串与整数时，字符串走模块级变量槽（先 `p_str='...'` 再调用），签名只留整数。
2) 定宽/截断用 `SUB_STR(s, 1, w)` —— KAREL 串定长空格填充，取前 w 个字符天然就是长了截断、短了补位，等价于 pad/truncate，不必先求长度。
3) 整数除法写 `DIV`：`b = a DIV 2`。
4) 会被 FROM 导入的例程内部避免 SELECT 分派，改为直接 RETURN 变量，或拆成多个单一职责的导入例程。

## Verification

KTRANS V9.40 最小对照编译：`A(s, t : STRING)`→Translation successful；`A(s : STRING, w : INTEGER)`→`";" or ")" expected`；`b = a DIV 2`→successful、`b = a / 2`→类型不匹配；`LENGTH(x)`→`Id must be defined before this use`。运行时判据：把带 SELECT 分派的导入例程换成直接 RETURN 的例程后，同一测试台在虚拟控制器上由卡死变为 23/23 PASS、N_FAIL=0、DONE=1。

KTRANS 最小对照编译各写法（successful vs 报 ; or ) expected / Id must be defined / 类型不匹配）；运行时把带 SELECT 分派的导入例程换成直接 RETURN 的例程，同一测试台由卡死变为 23/23 PASS、N_FAIL=0、DONE=1。
