---
title: "用户问\"人体感应里那个 30 秒预热屏蔽我在代码里没看到\"。我只在 driver/pir.c 里 grep（搜 30 / 预热 / warm），命中 0，于是断"
domain: "fanuc"
tags:
  - "driver"
  - "pir"
  - "grep"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6737"
summary_plain: "用户问\"人体感应里那个 30 秒预热屏蔽我在代码里没看到\"。我只在 driver/pir.c 里 grep（搜 30 / 预热 / warm），命中 0，于是断言\"pir.c 里没有 30…"
trigger: "grep 单个文件没有命中就断言功能不存在；用户说\"我在代码里没看到这段\"；跨层策略逻辑（驱动层只做判定、策略在板级）"
verify: "`grep -rn \"30LL \\* 1000\" main/boards/` 在板级回调文件命中 ≥1 处，而 `grep -n \"30\" driver/pir.c` 命中 0 —— 两个数字必须同时报出，结论才算完整。"
provenance:
  issue: "#6737"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

用户问"人体感应里那个 30 秒预热屏蔽我在代码里没看到"。我只在 driver/pir.c 里 grep（搜 30 / 预热 / warm），命中 0，于是断言"pir.c 里没有 30 秒预热逻辑，这份材料写错了"（此前我还据此建议用户改文档）。

实际这段逻辑在板级回调里，compact_wifi_board.cc 的 SetDetectionCallback 内：

    int64_t up = esp_timer_get_time();
    if (up < 30LL * 1000 * 1000) {
        onenet_dm_set_body_present(present);
        UpdateActuators();
        return;
    }

pir.c 里确实只有确认窗口（默认 800ms）与在场保持（3000ms），30 秒策略不在那一层。

## Root Cause

分层工程里同一功能常跨层落位：pir.c 只负责"引脚电平 → 有人/无人"的可复用判定，"上电多久内不许报警"是产品策略，放在使用它的板级回调里。

我按"驱动应该在驱动文件里"的直觉先猜文件位置，然后只在猜到的那个文件里搜索，把"这个文件里没有"当成了"整个工程里没有"，并据此反驳用户、还给出了错误建议。

## Fix

断言"这个功能不存在"之前，必须先给出搜索范围与命中数，且范围是全仓不是单文件：

1) 搜关键常量比搜函数名更有效（跨层逻辑往往只剩一个数字）：grep -rn -E '30 ?\* ?1000|30LL|30000' main/boards/
2) 搜回调注册点：grep -rn -E 'SetDetectionCallback|register.*callback|_register_' main/boards/
3) 结论必须写成"在 X 范围搜索 Y，命中 N 处"，把范围缺口和事实缺口分开；只搜过一个文件就只配说"这个文件里没有"。
4) 命中后按"驱动层/策略层"解释落位原因（驱动层判电平、策略层给时间窗），而不是说"代码里没有"。

## Verification

`grep -rn "30LL \* 1000" main/boards/` 在板级回调文件命中 ≥1 处，而 `grep -n "30" driver/pir.c` 命中 0 —— 两个数字必须同时报出，结论才算完整。
