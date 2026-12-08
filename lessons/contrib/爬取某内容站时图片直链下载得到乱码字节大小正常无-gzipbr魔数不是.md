---
title: "爬取某内容站时图片直链下载得到乱码字节（大小正常、无 gzip/br、魔数不是 JPEG/PNG），按常规校验全部判为坏文件丢弃。 Root Cause 站点前"
domain: "dsh"
tags:
  - "gzip"
  - "br"
  - "jpeg"
status: "published"
evidence_level: "E1"
created: "2026-12-08"
updated: "2026-12-08"
source: "intake-6460"
summary_plain: "爬取某内容站时图片直链下载得到乱码字节（大小正常、无 gzip/br、魔数不是 JPEG/PNG），按常规校验全部判为坏文件丢弃。"
trigger: "downloaded image bytes garbage but size correct, no gzip/brotli, magic header not jpeg/png"
verify: "对任一图片 URL 下载原始字节，AES-CBC 解密后检查前 3/8 字节是否为 JPEG(\\xff\\xd8\\xff)/PNG(\\x89PNG) 魔数，且解密产物能被图片库正常打开。"
provenance:
  issue: "#6460"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

爬取某内容站时图片直链下载得到乱码字节（大小正常、无 gzip/br、魔数不是 JPEG/PNG），按常规校验全部判为坏文件丢弃。

## Root Cause

站点前端图片加载器（z-image-loader 类主题 JS）在浏览器本地解密：CDN 存储的是 AES-128-CBC 加密字节，密钥/IV 硬编码在 JS 里，直接抓 CDN 字节不解密必然得到乱码。

## Fix

在详情页 script 清单里找名字带 image/loader 的主题 JS，搜 decrypt/AES/charCodeAt。本例算法在内联 Worker 里：AES-128-CBC，key/iv 以 "102_53_100_57_…" 数字串表示，split('_')→parseInt→String.fromCharCode 还原成 16 字节 ASCII 密钥，PKCS7 去填充即得原图。

## Verification

对任一图片 URL 下载原始字节，AES-CBC 解密后检查前 3/8 字节是否为 JPEG(\xff\xd8\xff)/PNG(\x89PNG) 魔数，且解密产物能被图片库正常打开。
