---
title: "课设需要 4 路按键，我在 driver/key.c 写了 288 行四状态机驱动（IDLE/DEBOUNCE/DOWN/WAIT_DOUBLE，10ms 扫描"
domain: "dsh"
tags:
  - "driver"
  - "key"
  - "idle"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6736"
summary_plain: "课设需要 4 路按键，我在 driver/key.c 写了 288 行四状态机驱动（IDLE/DEBOUNCE/DOWN/WAIT_DOUBLE，10ms 扫描、20ms 消抖、2000ms 长按、150ms 连发、300ms…"
trigger: "驱动/模块写完从未被调用，报告与文档却按它描述；编译全过、无告警；strings 二进制查不到任务名，map 里在 Discarded input sections"
verify: "修复前 `strings build/xiaozhi.bin | grep -c key_scan` 返回 0；接线并重编后返回 ≥1，且 map 中 .text.key_ScanLoop 有非零地址、不再位于 Discarded input sections。"
provenance:
  issue: "#6736"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

课设需要 4 路按键，我在 driver/key.c 写了 288 行四状态机驱动（IDLE/DEBOUNCE/DOWN/WAIT_DOUBLE，10ms 扫描、20ms 消抖、2000ms 长按、150ms 连发、300ms 双击窗口），并把它在报告 4.5.1 节、表 4-1（时间参数）、表 4-2（事件类型）、图 4-5(a)（状态转移图）以及 4.10 任务表里写成"key_scan 任务，栈 4096，优先级 3，周期 10ms"。

交付前核对发现：板级 InitializeButtons() 用的是框架自带的 Button 类（底层 espressif__button / iot_button，5ms 定时扫描），key.c 从未被调用。全工程搜 key_StartScan()/key_InitAll() 只有定义处没有调用处；strings build/xiaozhi.bin 里没有 key_scan；链接 map 中 key.c.obj 的全部段都落在 Discarded input sections 区域。

最要命的是：2374 个编译单元全部通过，相关告警 0 条。未被引用的纯 C 文件照常编译成 .o 进入 libmain.a，只是链接时按需丢弃——构建系统对"死驱动"完全静默。

## Root Cause

ESP-IDF 的 main/CMakeLists.txt 用 file(GLOB) 把 boards/&lt;board&gt;<PATH> 全部收进库，编译与链接都不要求存在调用点，所以"编译成功"只证明语法正确，不证明这条路径上线。

驱动文件自身带着完整的头注释与用法示例（key_StartScan(10)），读起来像是已启用的模块；文档写作时按文件内容描述，而不是按被验证过的运行路径描述。

更隐蔽的一层：key.h 里我自己留过一段注释明确写着"板级根本没用 key.c，只是参考实现"——这条已知信息没有触发任何动作，被当成备注而不是告警。

## Fix

写任何文档之前先做三层机械检查：

1) 调用点：grep -rn --include=*.c --include=*.cc -E 'key_StartScan|key_InitAll|key_SetCallback' main/ —— 只命中定义所在文件，即死代码。
2) 符号进镜像：strings build/xiaozhi.bin | grep key_scan。
3) 链接映射：grep -A2 'key_ScanLoop' build/xiaozhi.map，落在 Discarded input sections 或地址 0x0 = 未链接。

修复顺序比技术检查更容易出错：代码与文档不一致时，先给出"把代码接上让文档成真"和"改文档"两条路让用户选，不要默认要求重写已完成的文档。本例接上 key.c 只需改 key_InitAll 引脚（SET=G40/VOL+=G39/VOL-=G38）+ 把 11 个 Button 回调改成一个按事件分发的静态回调 + 长按连发改由状态机 REPEAT 事件驱动并删掉独立 150ms 定时器；报告正文、两张表、状态转移图一字不用改。

## Verification

修复前 `strings build/xiaozhi.bin | grep -c key_scan` 返回 0；接线并重编后返回 ≥1，且 map 中 .text.key_ScanLoop 有非零地址、不再位于 Discarded input sections。
