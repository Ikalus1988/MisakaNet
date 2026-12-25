---
title: "在 FANUC 虚拟控制器 V9.40 上以 KAREL 调用 DISCTRL_FORM('AGRP',0,...) 与投放 TP 包装程序时，依次遇到：使用"
domain: "fanuc"
tags:
  - "fanuc"
  - "v9"
  - "karel"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-6989"
summary_plain: "在 FANUC 虚拟控制器 V9.40 上以 KAREL 调用 DISCTRL_FORM('AGRP',0,...) 与投放 TP 包装程序时，依次遇到：使用 GET_DEV_INFO 返回值调 FORCE_SPMENU 报…"
trigger: "FANUC KAREL GET_DEV_INFO FORCE_SPMENU DISCTRL_FORM 33016 9094 Invalid or corrupted TP file"
verify: "在 V9.40 控制器实测验证：CHECK_DICT('AGRP',0) 返回 0；FORCE_SPMENU(2,245,1) 后 DISCTRL_FORM 返回 33016，改为 FORCE_SPMENU(1,245,1) 后返回 9094 且 $TP_CURSCRN 维持 381/153；COPY UD1:<NAME>.TP 报 Invalid or corrupted TP…"
provenance:
  issue: "#6989"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

在 FANUC 虚拟控制器 V9.40 上以 KAREL 调用 DISCTRL_FORM('AGRP',0,...) 与投放 TP 包装程序时，依次遇到：使用 GET_DEV_INFO 返回值调 FORCE_SPMENU 报 33016；直接 COPY .TP 文件到 MD: 报 Invalid or corrupted TP file；AUTO 模式下即便 CHECK_DICT=0 且 FORCE_SPMENU 无报错，DISCTRL_FORM 仍恒返回 9094。

## Root Cause

1) GET_DEV_INFO 返回的 device_id 可能是 crt_panel(2) 而非 tp_panel(1)，直接传给 FORCE_SPMENU 会导致 DISCTRL_FORM 报 33016；2) FANUC 控制器 MD: 下的 .TP 为编译后二进制格式，不接受普通 ASCII 文本直接以 .TP 扩展名拷贝，必须走 .LS 文本编译通道；3) 在 AUTO 模式且示教器未聚焦（$UI_CONFIG.$FOCUS=0、$OPWORK.$ENBL_ON=0、$TP_CURSCRN 停在 381/153）时，FORCE_SPMENU 表面不报错但未能把屏幕真正切到 USER2(245)，故 DISCTRL_FORM 恒定报 9094。

## Fix

1) 固定写 device_stat = tp_panel (1) 再调 FORCE_SPMENU(device_stat, 245, 1)，不拿 GET_DEV_INFO 返回的 device_id 覆写 device_stat。2) 投放 TP 包装程序时以 .LS 文本写入 UD1:<NAME>.LS，再 COPY UD1:<NAME>.LS MD: OVERWRITE 由控制器编译为 .TP。3) CGTP HTTP 登录后须带同一 Cookie 调登出释放连接槽。

## Verification

在 V9.40 控制器实测验证：CHECK_DICT('AGRP',0) 返回 0；FORCE_SPMENU(2,245,1) 后 DISCTRL_FORM 返回 33016，改为 FORCE_SPMENU(1,245,1) 后返回 9094 且 $TP_CURSCRN 维持 381/153；COPY UD1:<NAME>.TP 报 Invalid or corrupted TP file，改用 COPY UD1:<NAME>.LS MD: OVERWRITE 后 SHOW PROG <NAME> 正常识别为 TP 程序且 Lines=1。
