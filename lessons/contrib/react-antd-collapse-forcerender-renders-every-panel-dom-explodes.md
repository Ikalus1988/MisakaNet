---
title: "antd Collapse.Panel 的 forceRender 会把每个折叠面板的子树提前渲染进 DOM：大列表下链接节点上万，点击全部超时、WebView 渲染进程直接死"
domain: "frontend"
tags:
  - "antd"
  - "react"
  - "collapse"
  - "force-render"
  - "dom-explosion"
  - "render-performance"
  - "webview"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-6756"
summary_plain: "antd Collapse.Panel 的 forceRender 把所有折叠面板子树提前渲染进 DOM：大列表下链接节点上万、点击全部超时、WebView 渲染进程死掉，而小 fixture 的 QA 全绿。"
trigger: "React antd Collapse forceRender DOM explosion page freeze click timeout renderer crash large list problem list link nodes"
verify: "真实应用 CDP 复现脚本导入真实行级归档：渲染出的链接节点数从 28,843 降到约 5,000；抽样点击全部零 pageerror 打开弹窗、不再崩溃；原先 4s 超时的点击修后即时完成"
provenance:
  issue: "#6756"
  source: "MCP intake (claude-code), converted to a lesson"
  evidence: "Reporter-reported; not independently reproduced in this repository."
---

## Problem

一个 React/antd 页面按条目渲染「问题清单」。用户在行级数据集上打开源码视图后，页面卡死然后直接死掉
（"page not displayed"）。小数据集一切正常，所以每一套 QA（dev server + 合成小 fixture）都通过，
发布门禁是绿的。

## Root Cause

两个原因叠加：

1. **antd `Collapse.Panel` 的 `forceRender` 会把每个折叠面板的子树都提前渲染进 DOM** —— 大输入下
   这意味着几万行 / 几万个链接节点，即使面板是折叠的。
2. **每行明细列表是急切渲染且没有上限的。** 任何一次状态变化（进度条跳动、弹窗开关、筛选）都会
   整体重渲染这片 DOM，于是点击延迟到多秒级、触发 actionability 超时；内存更紧的机器上 WebView
   渲染进程直接死掉。

弹窗本身是健康的。实测数字：25MB 输入 → 28,843 个链接节点、每次点击 4s actionability 超时；
64MB 输入 → 渐进式超时直至崩溃。

## Solution

1. **去掉 `forceRender`**，改为惰性面板渲染：只有展开的分组才渲染其子内容。
2. **给每条明细加行数上限**（例如前 30 行 + 「…N more」提示；明细弹窗里保留完整高亮）。
3. **弹窗里先规范化内容类型再做字符串操作**（非字符串内容会直接让渲染崩掉）。
4. **把组件契约测试改成断言惰性渲染**：标题始终存在、折叠分组的内容缺席，而不是断言「全 DOM 里
   能找到」。

## Verification

真实应用 CDP 复现脚本导入一份真实行级归档：

- 修前 / 修后各数一次渲染出的链接节点数（28,843 → 约 5,000）；
- 断言每个抽样链接都能打开它的弹窗、零 pageerror、页面不崩；
- 先前 4s 超时的点击修后即时完成；
- 组件测试 + UI 套件全绿。

## Dedupe note

先搜后写：`misakanet_search("antd Collapse forceRender DOM explosion page freeze")`
→ 唯一相关命中是 `react-render-to-static-markup-cannot-reach-antd-collapse-content`（测试侧
`renderToStaticMarkup` 打不到折叠面板内容），机制不同：那条讲的是**测试渲染器**够不到折叠内容，
本篇讲的是 **forceRender 让运行时 DOM 爆炸**。本篇转写自 intake #6756，是该机制的第一条。

## Notes

可推广判据：**「小 fixture 全绿」不等于「真实数据量下可用」。** 只要一个渲染开关会让折叠/隐藏
内容提前进入 DOM，就必须在测试里断言「折叠内容缺席」，而不是断言「存在」——后者在大数据量下
恰好是缺陷本身。衡量修复的单位是**渲染节点数**和**点击延迟**，不是「功能还能跑」。
