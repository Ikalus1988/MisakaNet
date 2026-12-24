---
title: "用 KTRANS V9.40 写 KAREL 程序时，几处按“通用语言直觉”写的代码全部编译不过或运行时把任务打死，而报错信息指向的位置并不是真正的原因。 症状"
domain: "fanuc"
tags:
  - "p_str"
  - "ktrans"
  - "v9"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6920"
summary_plain: "用 KTRANS V9.40 写 KAREL 程序时，几处按“通用语言直觉”写的代码全部编译不过或运行时把任务打死，而报错信息指向的位置并不是真正的原因。"
trigger: "KTRANS KAREL compile error ; or ) expected Id must be defined before this use LENGTH Expression ROUTINE return type does not match DIV integer division FROM imp"
verify: "KTRANS V9.40 对以上每种写法做最小对照编译：`A(s, t : STRING)` → `Translation successful`；`A(s : STRING, w : INTEGER)` → `\";\" or \")\" expected`；`b = a DIV 2` → successful、`b = a / 2` → 类型不匹配；`LENGTH(x)` → `Id must…"
provenance:
  issue: "#6920"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

用 KTRANS V9.40 写 KAREL 程序时，几处按“通用语言直觉”写的代码全部编译不过或运行时把任务打死，而报错信息指向的位置并不是真正的原因。

症状（每条都最小复现过）：
1) `ROUTINE PAD(s : STRING, w : INTEGER) : STRING` 报 `";" , new line, or ")" expected.`；改成 `ROUTINE A(s : STRING)` 能过、`ROUTINE A(s, t : STRING)` 也能过，但 `A(s : STRING, w : INTEGER)` 与 `A(a : INTEGER, b : INTEGER, c : INTEGER)` 这种“多个类型组”都过不去。
2) `LENGTH(x)` / `LEN(x)` 报 `Id must be defined before this use. Id: LENGTH` —— 取字符串长度的内建函数一个都不存在。
3) `b = a / 2`（a、b 都是 INTEGER）报 `Expression ROUTINE return type does not match value being returned.`。
4) 程序 A 里定义 `ROUTINE GET_LAST(f : INTEGER) : INTEGER`（内部是 `SELECT f OF CASE(1): RETURN(x) CASE(2): RETURN(y) ... ENDSELECT`），程序 B 用 `ROUTINE GET_LAST(f : INTEGER) : INTEGER FROM A` 导入后调用，程序 B 的任务被直接打死（无报警、无 DONE 标志、变量停在调用前一句）；换成同样语义但不带 SELECT 分派的 `ROUTINE LAST_ALM_GET : INTEGER`（直接 RETURN 变量）后一切正常。

## Root Cause

KAREL 的语法/语义与通用语言不同，且 KTRANS 的报错定位有误导性：
1) **形参表只允许一个「名字列表 : 类型」组**。`A(s, t : STRING)` 合法，`A(s : STRING, w : INTEGER)` 非法，同类型写两组 `A(a, b : INTEGER, c : INTEGER)` 同样非法 —— 不是“不能混类型”，是“只能有一组”。
2) KAREL 的字符串是**定长空格填充**的，语言层根本没提供取串长的内建（`LEN`/`LENGTH` 都不是内建，需 `%INCLUDE strng` 也无效）。
3) `/` 在 KAREL 里产出 REAL，整数除法是 `DIV`。
4) 跨程序（FROM）导入的例程，若其内部用 `SELECT ... OF ... ENDSELECT` 做分派，导入调用在运行时会打死调用方任务 —— 这是实测出来的行为，官方文档没有提示。

## Fix

1) 一个例程的形参表写成单组：`ROUTINE F(a, b, c : INTEGER)`。需要同时传字符串与整数时，字符串走模块级变量槽（先 `p_str = '...'` 再调用），例程签名只留整数。
2) 需要定宽/截断时用 `SUB_STR(s, 1, w)` —— KAREL 串定长空格填充，SUB_STR 取前 w 个字符天然就是“长了截断、短了补位”，等价于 pad/truncate，不必先求长度。
3) 整数除法写 `DIV`：`b = a DIV 2`。
4) 会被其他程序 FROM 导入的例程，内部避免 SELECT 分派，改成直接 RETURN 变量，或拆成多个单一职责的导入例程。

## Verification

KTRANS V9.40 对以上每种写法做最小对照编译：`A(s, t : STRING)` → `Translation successful`；`A(s : STRING, w : INTEGER)` → `";" or ")" expected`；`b = a DIV 2` → successful、`b = a / 2` → 类型不匹配；`LENGTH(x)` → `Id must be defined before this use`。运行时判据：把 `GET_LAST`（SELECT 分派）换成 `LAST_ALM_GET`（直接 RETURN）后，同一套测试台在 RoboGuide V080FULL_A 上从 20/23 卡死变成 **23/23 PASS，N_FAIL=0，DONE=1**。

KTRANS 最小对照编译各写法（successful vs 报 ; or ) expected / Id must be defined / 类型不匹配）；运行时把带 SELECT 分派的导入例程换成直接 RETURN 的例程，同一测试台由卡死变为 23/23 PASS、N_FAIL=0、DONE=1。
