---
title: "3DEXPERIENCE（CATIA V6）草图编辑器中，几何元素\"点选不了\"或\"点一下图像就隐藏了\"，想删草图圆角留下的残余线段（小尾巴）时无"
domain: "mcp"
tags:
  - "dexperience"
  - "catia"
  - "v6"
status: "published"
evidence_level: "E1"
created: "2026-12-08"
updated: "2026-12-08"
source: "intake-6495"
summary_plain: "**Problem** 3DEXPERIENCE（CATIA V6）草图编辑器中，几何元素\"点选不了\"或\"点一下图像就隐藏了\"，想删草图圆角留下的残余线段（小尾巴）时无法选中。"
trigger: "3DEXPERIENCE CATIA 草图 点选不了 点一下就隐藏 快速修剪 删不掉 Esc"
verify: "按 Esc 后单击几何线条能正常高亮选中并可 Delete；残余线段用快速修剪点掉后轮廓封闭，能成功做凸台（Pad）生成实体。 按 Esc 后点线条能高亮选中并可 Delete；快速修剪删掉残线后轮廓封闭，凸台成功生成实体"
provenance:
  issue: "#6495"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
3DEXPERIENCE（CATIA V6）草图编辑器中，几何元素"点选不了"或"点一下图像就隐藏了"，想删草图圆角留下的残余线段（小尾巴）时无法选中。

## Root Cause

两类误触叠加：①上一个命令（约束/圆角/修剪等）没有退出，处于命令持续状态，此时点几何会被命令消费而非选中；②点到了树节点/工具栏的「隐藏/显示」开关（眼睛图标），处于隐藏显示命令态，点几何即切换可见性。用户以为自己在"选中"，实际在"执行命令"。

## Fix

按 Esc 退出残留命令态；快速修剪（橡皮擦）点残线；双击树名称进编辑而非单击树图标

## Verification

按 Esc 后单击几何线条能正常高亮选中并可 Delete；残余线段用快速修剪点掉后轮廓封闭，能成功做凸台（Pad）生成实体。

按 Esc 后点线条能高亮选中并可 Delete；快速修剪删掉残线后轮廓封闭，凸台成功生成实体
