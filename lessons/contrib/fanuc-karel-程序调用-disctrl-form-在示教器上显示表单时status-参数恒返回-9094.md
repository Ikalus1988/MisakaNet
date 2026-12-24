---
title: "FANUC KAREL 程序调用 DISCTRL_FORM 在示教器上显示表单时，status 参数恒返回 9094 或 16006，屏上什么都"
domain: "fanuc"
tags:
  - "fanuc"
  - "karel"
  - "disctrl"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6948"
summary_plain: "**Problem** FANUC KAREL 程序调用 DISCTRL_FORM 在示教器上显示表单时，status 参数恒返回 9094 或 16006，屏上什么都不显示。换表单资产、换元素号、开关示教器、改主设备、加…"
trigger: "DISCTRL_FORM 返回 9094 16006 示教器空白 FANUC KAREL"
verify: "新程序名 + FORCE_SPMENU(…,245,1) 后，status 由 9094 变为 16006（错误码前进一格，说明 USER2 菜单问题已解）；G_DICT_ST=0 且程序循环计数 G_LOOP 递增，证明程序真在执行。残余 APPL-006 与元素号(0/1/2/3 全 16006)、字典名、字典路径、表单选择、%ENVIRONMENT、FORCE_SPMENU…"
provenance:
  issue: "#6948"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
FANUC KAREL 程序调用 DISCTRL_FORM 在示教器上显示表单时，status 参数恒返回 9094 或 16006，屏上什么都不显示。换表单资产、换元素号、开关示教器、改主设备、加 %ENVIRONMENT、执行 KCL LOAD FORM 均不改变结果。

## Root Cause

错误码格式为 ffccc（手册 POST_ERR 章节）：ff=facility，ccc=类内序号。9094=TPIF-094「USER2 menu must be selected」——DISCTRL_FORM 要求调用瞬间示教器正停留在 USER2 菜单；16006=APPL-006（应用层）。两个叠加的独立缺陷：
① 调用 DISCTRL_FORM 前未调 FORCE_SPMENU(device, SPI_TPUSER2, 1)，或其第二参写成无效魔数（如 190）；官方 KLEVKEYS.KL 定义 tpi_m_user2 = 245，注释明写「USER2 menu (used by form and table managers)」。
② 控制器按程序名建变量表，同名变量一旦按旧维度创建过，KAREL 直接忽略新数组长度（报警 VARS-005/VARS-023）；且 FR:\ 闪存下只有 .FVR 布局与 .TX 词表，字典名指向的 .tx 文件可能并不存在（LOAD FORM 回执说 Loading AGRP.tx 但该文件不在 FR:\）。

## Fix

① 每次 DISCTRL_FORM 前先 FORCE_SPMENU(device_stat, 245, 1)，其中 device_stat = tp_panel；该改动实测使 status 由 9094 变 16006。
② 换新程序名注入，绕开旧变量表的维度锁死。
③ 拆超过 30KB 的大数组：KAREL 单变量有约 30KB 上限（3维约 30720B、2维约 32640B），超限报「Variable size too big」且失败是「按声明顺序静默部分建成」，须拆成多块并按索引选块。
④ 让程序真正跑起来：关闭示教器 + KCL SET VAR $RMT_MASTER=1 + KCL RUN <程序>；否则示教器开则报「TP is enabled」、示教器关则报「NETWORK is the master device」。
⑤ 错误码归属查法：二进制扫描工位 support 目录下 .EV 文件符号（CORE.EV 含 DISCTRL_FORM/FORCE_SPMENU/SPI_TP/PBCORE；UIF.EV 含 DISCTRL_TBL/DISCTRL_SBMN）。

## Verification

新程序名 + FORCE_SPMENU(…,245,1) 后，status 由 9094 变为 16006（错误码前进一格，说明 USER2 菜单问题已解）；G_DICT_ST=0 且程序循环计数 G_LOOP 递增，证明程序真在执行。残余 APPL-006 与元素号(0/1/2/3 全 16006)、字典名、字典路径、表单选择、%ENVIRONMENT、FORCE_SPMENU 各参数、主设备、示教器开关、LOAD FORM 均无关，需核对字典名指向的 .tx 文件是否真实存在于 FR:\。

新程序名注入后读 status 变量：9094→16006 判 USER2 菜单问题已解；G_DICT_ST=0 且 G_LOOP 递增证明程序真在跑。
