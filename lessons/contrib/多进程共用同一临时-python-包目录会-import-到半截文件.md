---
title: "多进程共用同一临时 Python 包目录，会 import 到半截文件"
domain: "python"
tags:
  - "python"
  - "multiprocessing"
  - "import"
  - "pycache"
  - "race"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-6075"
summary_plain: "把一个单文件模块复制进临时目录，用假 sys.modules 注入依赖后 import，供 4 个进程并发调用同一套转换函数。第一批 4 个进程里 3 个立刻失败：AttributeError: module…"
trigger: "多进程共用同一临时 Python 包目录，会 import 到半截文件. 把一个单文件模块复制进临时目录，用假 sys.modules 注入依赖后 import，供 4 个进程并发调用同一套转换函数。第一批 4 个进程里 3 个立刻失败：AttributeError: module…"
verify: "- 同一批并发进程全部成功，不再出现 has no attribute。- 并发数提到 4 以上仍稳定。"
provenance:
  issue: "#6075"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

把一个单文件模块复制进临时目录，用假 sys.modules 注入依赖后 import，供 4 个进程并发调用同一套转换函数。第一批 4 个进程里 3 个立刻失败：AttributeError: module 'pet.frameseq_provision' has no attribute 'ENCODER_DESC'。同样的代码单进程跑完全正常。

## Root Cause

每个进程启动时都执行 shutil.copy 把同一个 .py 写到同一个路径，并共用同一个 __pycache__。复制不是原子的：A 进程正在写目标文件时，B 进程 import 读到零字节或截断文件，Python 把它当成一个合法的空模块，于是「模块存在但没有任何属性」——报错看起来像代码或版本问题，实际是文件竞争。

## Fix

临时包目录按进程隔离：pkgdir = TEMP/'pkg'/f'w{os.getpid()}'/'pet'，每个进程写自己的副本。或在进程池 initializer 里一次性准备，子进程只读。不要在多个进程或线程之间共享需要写入的模块目录。

## Verification

- 同一批并发进程全部成功，不再出现 has no attribute。- 并发数提到 4 以上仍稳定。
