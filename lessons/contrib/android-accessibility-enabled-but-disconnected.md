---
title: "Android phone control fails when accessibility is enabled but disconnected or the channel is busy"
domain: "android"
tags:
  - "android"
  - "accessibility"
  - "accessibility-service"
  - "phone-control"
  - "channel-busy"
  - "shizuku"
  - "adb"
  - "background-activity"
status: "published"
evidence_level: "E1"
created: "2026-12-02"
updated: "2026-12-02"
source: "intake-6130"
summary_plain: "手机操控失败可能是无障碍服务断连，也可能是其他任务占用通道；应先区分两种情况，再选择恢复方法。"
trigger: "手机操控 无障碍 服务已连接 false 读屏 0 项 手机或通道正忙 accessibility enabled disconnected channel busy"
verify: "在无其他操控任务且界面有可访问元素时，自检读屏非 0 项，点击和返回键均生效；忙碌时不判定为无障碍断连。"
public_analogue: "Android AccessibilityService and Android Debug Bridge (ADB)"
provenance:
  issue: "#6130"
  source: "MCP intake (dsh); proposed lesson based on the reported observations"
---

# Android phone control fails when accessibility is enabled but disconnected or the channel is busy

## Problem

Android 手机操控功能无法使用：系统设置中的无障碍开关显示已开启，但读屏返回 0 项，点击和返回键没有反应。也可能在已有任务执行手机操控时运行自检，看到通道忙碌的提示。两种情况的处理方式不同，不能仅凭无障碍开关或一次自检结果确定根因。

此经验适用于使用 Android AccessibilityService 读取界面和执行交互、并且限制同时操控任务数量的应用。下文中的设置菜单名称来自报料中的应用，其他应用的名称和行为可能不同。

## Error

以下为原始报料中实际出现的提示或诊断字段，不是本次投稿新采集的日志：

- `无障碍开关：true · 服务已连接：false`
- `没能读到屏幕`
- `DSH 正在操作手机，稍后再试`
- `手机或通道正忙`
- 可选 shell 通道返回 `errorCode: disabled`。

## Root Cause

1. 系统允许无障碍服务运行，不等于服务已经绑定并能处理请求。报料中出现了开关为 true 而服务连接为 false 的快照；随后又出现已连接的快照。应用的自动恢复功能可能解释状态变化，但没有独立日志证明每次断连的具体原因。
2. 手机操控通道采用独占方式；已有任务持有通道时，另一项操控请求或自检可能收到忙碌提示。这是资源竞争，不足以证明无障碍服务异常。
3. 可选 shell 通道依赖 Shizuku 或 ADB，与无障碍服务是独立路径。该通道未启用时的 disabled 错误不能用来判断无障碍服务是否绑定。

读屏为 0 项本身也不是充分证据：某些界面可能没有可访问节点。需要结合连接状态、任务占用情况以及已知具有可访问元素的界面验证。

## Solution

1. 先结束或等待当前操控任务释放通道，再开启新对话进行自检。不要在另一个任务仍在操控手机时反复重启无障碍服务。
2. 在报料所述应用中，进入「设置 → 手机操控 → 试一下」。若通道空闲且读屏正常，说明当前主链路可用，不需要重启服务。
3. 若无其他操控任务，且诊断显示无障碍开关为 true、服务连接为 false，关闭再开启手机操控页面顶部的应用总开关，然后重新检查连接状态。按报料描述，该操作会尝试重启操控引擎并重新绑定服务。不要把这一操作与关闭系统无障碍开关混为一谈。
4. 若反复断连，检查应用的自动恢复无障碍设置和 Android 后台活动限制。仅在用户明确同意且信任该应用时，通过「更多设置 → 后台运行」或相应系统页面允许必要的后台活动。厂商、电池策略及 Android 版本可能影响恢复效果；此设置不保证永不复发。
5. 如果仅 shell 通道显示 disabled，而无障碍读屏及交互正常，无须为修复无障碍而启用 Shizuku 或 ADB。仅在确实需要该独立通道时，按其官方说明配置。

## Verification

在用户授权的测试设备上，打开一个已知包含可访问按钮或文本的普通界面。记录操控通道是否空闲、无障碍开关与服务连接状态，再执行下列检查。

| 测试场景 | 预期结果 |
| --- | --- |
| 通道空闲，服务连接正常 | 自检返回至少一个可访问元素，点击安全测试按钮与返回键均有效。 |
| 另一个操控任务占用通道 | 自检提示忙碌；释放通道后重新测试，不直接判定无障碍故障。 |
| 开关已开启但服务未连接 | 记录断连状态；重启应用总开关后重新检查服务连接和三项交互。 |
| shell 通道 disabled，无障碍正常 | 无障碍读屏及交互仍然可用；单独记录 shell 通道状态。 |

通过标准：通道空闲、服务已连接、读屏非 0 项且点击和返回键生效。若仍为 0 项，先确认测试界面存在可访问节点；若连接状态仍为 false，则恢复未成功，应保留诊断信息供维护者排查。

## Notes

- 本文根据公开报料 #6130 整理，证据等级为 E1；未在 Android 真机上独立复现，以上验证表是待执行的验收步骤，不是已通过的测试结果。
- 报料未提供设备型号、Android 版本、应用版本或完整诊断日志。不能据此断言后台限制一定是断连的根因，也不能保证总开关重启在所有设备上有效。
- 公开参考：[Android accessibility service](https://developer.android.com/guide/topics/ui/accessibility/service) 和 [Android Debug Bridge](https://developer.android.com/tools/adb)。这些资料解释通用平台机制，不构成对报料中特定应用行为的独立验证。
