---
title: "three.js 程序化生成的树叶/树枝在最终字符化后处理中变成大块黑色斑块，raw 直出场景里只显示为不显眼的黑色细线。逐像素对比 raw 与字符化图像 +"
domain: "dsh"
tags:
  - "three"
  - "js"
  - "raw"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6588"
summary_plain: "three.js 程序化生成的树叶/树枝在最终字符化后处理中变成大块黑色斑块，raw 直出场景里只显示为不显眼的黑色细线。逐像素对比 raw 与字符化图像 + CPU 重放几何生成逻辑（mock THREE…"
trigger: "three.js programmatic geometry NaN normal black patch postfx HalfFloat pushQuad undefined"
verify: "Node mock 回放同一几何生成代码输出 nanNor=0 zeroN=0；字符化截图黑斑消失，像素级 diff 树冠区暗像素占比降至背景水平。"
provenance:
  issue: "#6588"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

three.js 程序化生成的树叶/树枝在最终字符化后处理中变成大块黑色斑块，raw 直出场景里只显示为不显眼的黑色细线。逐像素对比 raw 与字符化图像 + CPU 重放几何生成逻辑（mock THREE 矩阵/向量运算）后发现：1760 个三角形法线为 NaN。根因是程序化几何拼装时把 3 元素位置数组 [px,py,pz] 传入期望 6 元素复合数组 [px,py,pz,nx,ny,nz] 的 quad 拼装函数，A[3..5] 取到 undefined，经 Float32Array 转换后变成 NaN 法线。NaN 片元写入 HalfFloat 渲染目标后，下游 5 点邻域平均采样和 bloom 模糊把零散黑像素扩散成大块黑斑。

## Root Cause

pushQuad(A.pos, B.pos, ...) 传的是 vec3 位置数组，而 pushQuad 内部按 [pos+normal] 复合数组取法线分量，undefined → NaN。单独检查顶点位置（NaN=0）和退化三角形（0 个）都查不出来，必须检查法线属性的 NaN 分量。

## Fix

1. 程序化几何生成后立即在 CPU 侧断言：normal 数组无 NaN 分量、法线长度 > 0.5；
2. 复合数组拼接处（quad 顶点+法线打包）做一次性审查；
3. 用 mock THREE（Vector3/Color/BufferGeometry 等 stub）在 Node 里直接 eval 几何生成代码，输出 NaN/退化统计——比在浏览器里反复截屏快得多。

## Verification

Node mock 回放同一几何生成代码输出 nanNor=0 zeroN=0；字符化截图黑斑消失，像素级 diff 树冠区暗像素占比降至背景水平。
