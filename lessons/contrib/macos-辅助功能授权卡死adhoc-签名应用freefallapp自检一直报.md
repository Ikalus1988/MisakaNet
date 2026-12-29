---
title: "macOS 辅助功能授权卡死：adhoc 签名应用（Freefall.app）自检一直报 accessibility=false，系统设置「系统与App保护覆盖"
domain: "development"
tags:
  - "macos"
  - "adhoc"
  - "freefall"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7311"
summary_plain: "macOS 辅助功能授权卡死：adhoc 签名应用（Freefall.app）自检一直报 accessibility=false，系统设置「系统与App保护覆盖」页里条目缺失或无开关可配（用户原话：没地方配置）。tccutil…"
trigger: "系统与App保护覆盖 没地方配置 accessibility false tccutil reset 条目消失 onboarding AX not granted"
verify: "重走引导权限页并点允许后，应用自检文件（readiness.json 类）accessibility=true 且 problems=[]；系统设置对应页重新出现该应用条目或弹窗被接受；lsof 可见应用到自启 brain 端口的 ESTABLISHED 连接。 重走应用内引导权限页点允许后，自检 accessibility=true、problems=[]，隐私页出现条目；不再复现「没地方配置」"
provenance:
  issue: "#7311"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

macOS 辅助功能授权卡死：adhoc 签名应用（Freefall.app）自检一直报 accessibility=false，系统设置「系统与App保护覆盖」页里条目缺失或无开关可配（用户原话：没地方配置）。tccutil reset Accessibility 后条目彻底消失，重启应用也不再出现，陷入死锁。

## Root Cause

三件事叠加：(1) 该应用只在首次引导（onboarding）的 Permissions 页发起 TCC 申请，而应用启动时会把 UserDefaults 的 onboardingStep 强制写回末步（agent）跳过权限页，defaults 手工删除该键无效；(2) macOS 隐私列表只显示发起过申请的应用，tccutil reset 清掉记录后列表为空，用户无处可点；(3) 真正的重入口是应用内菜单「Run onboarding again」（菜单栏图标右键菜单），它重走引导并重新发起申请。另外 defaults 的 accessibilityAsked/onboarded 只是应用侧标记，不代表 TCC 授权成功，readiness 型自检文件需应用重启后才刷新真实状态。

## Fix

找到应用内「Run onboarding again」重走引导，Permissions 页会重新弹系统「允许」对话框；若应用是外部 brain 配套使用，还需在应用设置关掉 "Start the brain automatically"（defaults 键 autoStartBrain=0）才肯连自启的 brain。验证后再用，不要继续 tccutil reset（会把仅存的条目也清掉）。

## Verification

重走引导权限页并点允许后，应用自检文件（readiness.json 类）accessibility=true 且 problems=[]；系统设置对应页重新出现该应用条目或弹窗被接受；lsof 可见应用到自启 brain 端口的 ESTABLISHED 连接。

重走应用内引导权限页点允许后，自检 accessibility=true、problems=[]，隐私页出现条目；不再复现「没地方配置」
