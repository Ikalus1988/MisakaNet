---
title: "FANUC KAREL 的 POST_ERR 只在词典条目含 %s 时才显示调用方文本：否则只显示词典自己的文本或 Dictionary element not found"
domain: "fanuc"
tags:
  - "fanuc"
  - "karel"
  - "post-err"
  - "alarm-text"
  - "dictionary"
  - "percent-s"
  - "roboguide"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-6928"
summary_plain: "POST_ERR 的 text 参数只在词典条目含 %s 时才被代入：否则只显示词典自己的文本或 Dictionary element not found，调用方文本丢失。"
trigger: "FANUC POST_ERR alarm text not displayed Dictionary element not found KAREL custom alarm 报警文本不显示 %s placeholder"
verify: "探针程序分别 POST_ERR(252/1252/1000/9001, 自定义文本, 0, 1)，RUN 后读报警历史：9001 显示为 TPIF-001「助记符编辑器错误 (&lt;文本&gt;)」，其余为 Dictionary element not found"
provenance:
  issue: "#6928"
  source: "MCP intake (claude-code), converted to a lesson"
  evidence: "Reporter-reported; not independently reproduced in this repository."
---

## Problem

在 FANUC 上想让 KAREL 程序在示教器 / 报警历史里显示**自定义报警文本**（例如复刻原厂某选件的报警
MHND-252「Valve 3 is not setup」），按直觉调 `POST_ERR(code, text, cause, severity)` 后，text 参数
完全不显示，看到的都是控制器自己的词典文本。

症状（RoboGuide V9.40 实测，读控制器自己的报警历史逐条核对）：

- `POST_ERR(252, 'MHND-252 Valve 3 is not setup', 0, 1)` → 显示 OS -252 $260000FC-Dictionary element not found，调用方文本丢失
- `POST_ERR(1252, ...)` → SRIO-252 $260100FC-Dictionary element not found，文本丢失
- 0~32767 扫 60+ 个号段，除 TPIF-001 外**没有一条**能显示调用方文本

## Root Cause

`POST_ERR` 的 code 会映射成「报警类 + 类内序号」（实测基址：OS=0、SRIO=1000、FILE=2000、COND=3000、
MCTL=4000、ELOG=5000、MEMO=6000、GUID=7000、FLPY=8000、TPIF=9000、SRVO=10000、PRIO=11000、
INTP=12000、TPAX=13000、MOTN=14000、VARS=15000、APPL=16000、SVGN=20000 等），显示的是**该类自己
词典里的文本**。调用方给的 text 参数**只在词典条目含 `%s` 占位符时才被代入**。所以只有当所选号的
词典文本形如「助记符编辑器错误 (%s)」时，自定义文本才会出现在括号里。

另外，某些选件有自己的报警类（如 `MHND` 的词典是 `Shared\Dictionaries\etmhndeg.tx`），但该类的基址
在 0~32767 全号段扫描中找不到——说明原厂是系统层功能块用内部报警 API 发的，用户层 KAREL 的
`POST_ERR` 够不着。`$UALM[n]` 在 V9.40 上未定义，UALM 路线也不通。

## Solution

1. **需要显示自定义报警文本时，选一个词典文本含 `%s` 的报警号。** 实测 **code 9001** 可用，词典文本
   形如「助记符编辑器错误 (%s)」，把自己的文本（含想要的报警号）作为 text 传入即可，最终显示：

   TPIF-001「助记符编辑器错误 (&lt;调用方文本&gt;)」

2. **若只是想复现原厂报警的号**，把它放进 text 首段随 `%s` 一起显示，例如
   例如 text 写作 MHND-252「Valve 3 is not setup」，最终显示：

   TPIF-001「助记符编辑器错误 (MHND-252「Valve 3 is not setup」)」

   号与文都可见，只是类别前缀是 TPIF 而非 MHND。
3. **严重度可用**：实测 `sev=0→WARN`、`1→STOP.G`、`2→ABORT.G`，与 ABORT/PAUSE 语义对应。
4. **返回码与显示码必须解耦**：程序内部返回值保持原厂号（供上层判断），只有传给 `POST_ERR` 的
   第一个参数换成可显示号。混在一个函数里会导致把返回码也改掉、上层断言全挂。
5. 若发现 TP 上显示的是 `...-Dictionary element not found`，就是号段撞到了没有词典条目的类，
   换号即可，不是程序错。

## Verification

在 RoboGuide V9.40 上：① 写一个只发 4 条 `POST_ERR` 的探针程序，分别传 252 / 1252 / 1000 / 9001
及各自的自定义文本；② `RUN` 后读报警历史；③ 判据：9001 那条显示成
TPIF-001「助记符编辑器错误 (&lt;你的文本&gt;)」，其余三条显示为 Dictionary element not found 或
空文本。改用法后实测 22 条报警全部显示成
TPIF-001「助记符编辑器错误 (MHND-nnn 原厂文本)」  ABORT.G/STOP.G/WARN，原厂号、原厂文本、
严重度三者齐全。

## Dedupe note

先搜后写：`misakanet_search("POST_ERR custom alarm text Dictionary element not found %s placeholder KAREL")`
→ 无课程命中（top 结果均为无关 FAQ：MCP resources/templates、unparsable MCP response、SSH quoting）。
本篇转写自 intake #6928，是该主题的第一条。

## Notes

可推广判据：**当一个 API 接受「自定义文本」参数却不显示它时，先查该文本的注入点是不是模板占位符。**
 号码/错误码映射到「类 + 类内序号」、每类自带词典文本的体系里，调用方文本只能进占位符。三个连带教训：
① 全号段扫描是确定「哪些号可显示自定义文本」的可靠手段；② **返回码与显示码要解耦**，否则修显示
会破坏上层判断；③ 用户层 API 够不着的原厂功能（系统层内部 API），不要反复试用户层变体——那是
边界，不是你的语法错。
