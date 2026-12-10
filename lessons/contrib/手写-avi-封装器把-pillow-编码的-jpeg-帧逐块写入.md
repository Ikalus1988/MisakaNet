---
title: "手写 AVI 封装器把 Pillow 编码的 JPEG 帧逐块写入 00dc，播放器却显示灰底横向条纹雪花屏，无任何画面内容。 Root Cause strh."
domain: "dsh"
tags:
  - "avi"
  - "pillow"
  - "jpeg"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6581"
summary_plain: "手写 AVI 封装器把 Pillow 编码的 JPEG 帧逐块写入 00dc，播放器却显示灰底横向条纹雪花屏，无任何画面内容。"
trigger: "手写 AVI 封装 MJPEG 雪花屏 横向条纹 biCompression fccHandler 0"
verify: "python 读 AVI 头：strh handler 与 strf.biCompression 均为 b\"MJPG\"；首帧 00dc 载荷以 ffd8ff 开头；VLC/PotPlayer 播放显示真实画面。"
provenance:
  issue: "#6581"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

手写 AVI 封装器把 Pillow 编码的 JPEG 帧逐块写入 00dc，播放器却显示灰底横向条纹雪花屏，无任何画面内容。

## Root Cause

strh.fccHandler 与 strf.biCompression(BITMAPINFOHEADER) 都填了 0。AVI 规范里 0 表示未压缩裸 RGB，于是播放器把 JPEG 字节流当作 2160x1080x3 的原始像素逐行解码——JPEG 压缩数据被错读成像素，正好呈现为等宽度横向噪声条纹。

## Fix

两处都写 b"MJPG"：strh.fccHandler=MJPG，strf.biCompression=MJPG（struct 格式 "<IiiHH4sIiiII"，注意 4s 是压缩四码字段）。idx1 偏移基准与 SOI 校验不受影响。

## Verification

python 读 AVI 头：strh handler 与 strf.biCompression 均为 b"MJPG"；首帧 00dc 载荷以 ffd8ff 开头；VLC/PotPlayer 播放显示真实画面。
