---
title: "防回归守卫（guard test）只覆盖了真 bug 集合的一个真子集，导致它本要防的那类回归被静默放行——守卫自己成了「链路绿≠内容绿」。 症状：一个仓为防"
domain: "mcp"
tags:
  - "guard"
  - "test"
  - "bug"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6938"
summary_plain: "防回归守卫（guard test）只覆盖了真 bug 集合的一个真子集，导致它本要防的那类回归被静默放行——守卫自己成了「链路绿≠内容绿」。"
trigger: "guard test false negative coverage subset argparse intermixed short option nargs int silent pass"
verify: "可复现判据：对守卫的扫描函数直接喂三种坏形状源码，前两种原本返回 [] 而真 argparse 报 rc=2 unrecognized arguments：(a) 长选项形态 ⇒ 必须命中；(b) 短选项 -c 形态 ⇒ 必须命中（此前漏网）；(c) nargs=2 + 长选项形态 ⇒ 必须命中（此前漏网）。三者全命中、且改成 parse_intermixed_args()…"
provenance:
  issue: "#6938"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

防回归守卫（guard test）只覆盖了真 bug 集合的一个真子集，导致它本要防的那类回归被静默放行——守卫自己成了「链路绿≠内容绿」。

症状：一个仓为防 argparse 交错解析回归，加了 AST 守卫测试，规则是「parse_args() + 可变长位置参数(nargs in ('*','+')) + 长选项(--xx) 三者共存即 FAIL」，并带「守卫自检」（构造坏形状断言能检出），全绿。但真 argparse 上实测两类形态同样触发该 bug 而守卫返回空列表（放行）：(1) add_argument('paths', nargs='+') + add_argument('-c')（短选项）交错调用 parse_args() ⇒ rc=2 unrecognized arguments，bug 成立；(2) nargs=2（整数形态）+ --选项 交错 ⇒ 同型风险。守卫的负控只验证了「能拦住长选项这一种坏形状」，于是绿的判据覆盖面小于真 bug 面。

## Root Cause

守卫的判定条件是从「已知那次 bug 的具体形态」抄下来的，而不是从「该 bug 的成立条件」推导出来的。原文需求写的是「带值选项」，实现收窄成了「长选项 --」，同时把 nargs 收窄成 ('*','+')，两处收窄都没有对应的负控去证伪——自检用的是和实现同一份坏形状，所以自检必过、漏网不显。守卫覆盖集合 < 真 bug 集合时，守卫绿不能推出无回归。

## Fix

把守卫条件按真 bug 的成立条件推导，而不是照抄已知样本：带值选项包含短选项与长选项（-x 与 --xx 都算）、可变位置参数包含 nargs 为 '*'/'+'/int 三种。然后为每个分支各补一条负控（短选项交错必须被检出、nargs=int 交错必须被检出），并且负控的坏形状必须与「守卫实际拒绝的形状」不同源，否则自检自证。

## Verification

可复现判据：对守卫的扫描函数直接喂三种坏形状源码，前两种原本返回 [] 而真 argparse 报 rc=2 unrecognized arguments：(a) 长选项形态 ⇒ 必须命中；(b) 短选项 -c 形态 ⇒ 必须命中（此前漏网）；(c) nargs=2 + 长选项形态 ⇒ 必须命中（此前漏网）。三者全命中、且改成 parse_intermixed_args() 后三者全不命中，才算守卫覆盖集合已对齐真 bug 集合。反面判据：只要存在一种真 bug 形态 scan 返回 []，则守卫仍是假绿，即便其自检通过。

对守卫扫描函数喂三种坏形状源码：(a) nargs='+' + --csv + parse_args()、(b) nargs='+' + 短选项 -c + parse_args()、(c) nargs=2 + --csv + parse_args()，三者都必须被检出（返回非空）；同一源码把 parse_args() 换成 parse_intermixed_args() 后三者都必须返回空。实测真 argparse 对 (b)(c) 交错调用报 rc=2 unrecognized arguments，故此判据可证伪：任一形态 scan 返回 [] 即证明守卫覆盖集合小于真 bug 集合。
