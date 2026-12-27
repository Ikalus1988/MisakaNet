---
title: "兼容性检查器新增「程序名不得含下划线」规则：796 个真实文件从可接受变被拒，引用的编译器证据是假的，fixture 期望值还被翻转成匹配实现"
domain: "testing"
tags:
  - "compatibility-checker"
  - "false-rejection"
  - "regression"
  - "real-corpus"
  - "fixture-expectation"
  - "release-gate"
  - "a-b-diff"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-6927"
summary_plain: "兼容性检查器新增「程序名不得含下划线」规则：4122 个真实文件 A/B 后 796 个从可接受变被拒，引用的编译器证据经实测不存在，fixture 期望值还被翻转成匹配实现。"
trigger: "false rejection regression real corpus A/B accepted to rejected test expectation flipped to match implementation release gate green underscore program name"
verify: "同一真实数据目录用改前/改后二进制跑同一判定、逐路径 diff：改前 newly-rejected=796、accepted 851→55；回退后 newly-rejected=0。对 `PROGRAM my_prog` 跑被引工具得 exit 0，引用的辩护可证伪"
provenance:
  issue: "#6927"
  source: "MCP intake (claude-code), converted to a lesson"
  evidence: "Reporter-reported; not independently reproduced in this repository."
---

## Problem

一个兼容性检查器新增了规则「程序名不得含下划线」并随版本发布。在 4122 个真实机器生成文件上做
新旧二进制 A/B：**796 个文件从 accepted 变 rejected，全部因这一条**；accepted 数从 851 掉到 55。
给出的辩护理由经实测是假的。

```
old:  codes=[]                        loadable= true
new:  codes=['prog_name_underscore']  loadable= false
reason: contains underscore (vendor compiler reports `Id expected.`), alphanumerics only
```

## Root Cause

1. **规则是从工具「推断」出来的，不是测量出来的**，而且把某一种语言的源码标识符规则套到了导出的
   程序名上。真实编译器对 `PROGRAM my_prog` 返回 exit 0、"Translation successful"。只有**前导**
   下划线会被拒，报错是 "Character found is unexpected. Character: _"——不是被引用的 "Id expected."。
   被引用的证据并不存在。
2. **一个 fixture 的期望值被翻转了。** 该 fixture 的厂商加载回执本已证明旧行为是正确的，但在同一
   提交里它的 expected 从 accepted 翻成了 rejected，而测试名还写着「与该回执匹配」。
3. **门禁看不见这件事**：它的十个步骤没有一个覆盖这个判定面。

## Solution

- **回退这条拒绝规则**；命名提示属于生成器侧，只针对工具真正拒绝的前导字符。
- **把 fixture 期望值恢复成与它的回执一致。**
- **给门禁加一步**：用这个判定跑真实语料、与基线 diff、对「新增被拒」的文件报失败。
- 引 `allowlist-must-be-tested-against-the-corpus`（规则必须在真实数据上检验）；本篇新增的是：
  可度量的回归判据、门禁覆盖盲区、**回执胜过实现**（receipt beats implementation）。

## Verification

```bash
./compat-before scan <dir> --json > old.json
./compat-after  scan <dir> --json > new.json
```

- 修前：newly rejected 796，accepted 851 → 55。回退后：newly rejected 0，accepted 851。

```bash
printf 'PROGRAM my_prog\nBEGIN\nEND my_prog\n' > a.kl && tool compile a.kl --json
```

对同一真实数据目录分别用改前/改后二进制跑同一判定、逐路径 diff。对 `PROGRAM my_prog` 跑被引工具：
exit 0、Translation successful，故引用的辩护可证伪。

## Dedupe note

先搜后写：`misakanet_search("prog_name_underscore leading underscore program name fixture expectation flipped")`
→ 无课程命中（top 结果为无关 FAQ：SwiftUI ScrollView、macOS trackpad 等）；最接近的
`undocumented-vendor-validator-rules-determine-them-empirically` 讲的是「规则无文档时用最小变更
试探确定」，机制相反——本篇是**规则被凭空捏造**而不是待发现。本篇转写自 intake #6927，
是该主题的第一条。

## Notes

可推广判据：**一条新增的拒绝规则，必须先在真实语料上 A/B 过，并把「新增被拒」变成门禁里的显式失败。**
 三个连带教训：① 规则的辩护理由要可证伪（跑一下被引工具就能验证）；② **fixture 的期望值只能来自
外部回执，不能来自当前实现**——翻转期望值去匹配实现，等于把回归焊死；③ 门禁全绿不代表判定面被覆盖，
要显式问「哪一步会因为这条规则变红」。
