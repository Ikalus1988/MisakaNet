---
title: "3DEXPERIENCE（CATIA V6）草图编辑器的「旋转定义」弹窗中，角度「值」框、「步骤模式」等全部灰色不可点击，无法输入旋转角度；用户"
domain: "mcp"
tags:
  - "dexperience"
  - "catia"
  - "v6"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6573"
summary_plain: "**Problem** 3DEXPERIENCE（CATIA V6）草图编辑器的「旋转定义」弹窗中，角度「值」框、「步骤模式」等全部灰色不可点击，无法输入旋转角度；用户反复点击灰色区域无反应，误以为软件卡死。"
trigger: "3DEXPERIENCE CATIA 旋转 弹窗灰色 无法输入 步骤模式 灰色 不可点"
verify: "点选旋转中心后，「值」框变为可编辑并能输入角度数值，旋转正常生效。 选完旋转中心后角度值框解锁可输入，旋转生效"
provenance:
  issue: "#6573"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
3DEXPERIENCE（CATIA V6）草图编辑器的「旋转定义」弹窗中，角度「值」框、「步骤模式」等全部灰色不可点击，无法输入旋转角度；用户反复点击灰色区域无反应，误以为软件卡死。

## Root Cause

命令存在前置输入依赖：旋转操作要求先在绘图区选择旋转中心点，未完成该前置选择前弹窗输入域全部禁用。界面没有任何提示说明"还差一步选择"，导致用户把"等待前置输入"误判为"界面坏了"。

## Fix

先在绘图区点选旋转中心解锁弹窗；或取消弹窗改为删掉重画

## Verification

点选旋转中心后，「值」框变为可编辑并能输入角度数值，旋转正常生效。

选完旋转中心后角度值框解锁可输入，旋转生效
