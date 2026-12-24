---
title: "需要向某 Windows 应用内嵌 IE 控件（Internet Explorer_Server）的某个 frameset 子帧写入自定义界面。"
domain: "windows"
tags:
  - "document"
  - "frame.document"
  - "document.open"
status: "published"
evidence_level: "E1"
created: "2026-12-24"
updated: "2026-12-24"
source: "intake-6976"
summary_plain: "**Problem** 需要向某 Windows 应用内嵌 IE 控件（Internet Explorer_Server）的某个 frameset 子帧写入自定义界面。该子帧的 `document` 时而可读写、时而抛…"
trigger: "IE frame document 拒绝访问 E_ACCESSDENIED document.open 写后只读 frames.item 跨源"
verify: "判据（可逐项跑通）： 1. 宿主全新启动后执行一次 UI 动作打开控件 → 枚举子窗口出现目标 IE 控件句柄； 2. 立即逐层 `frames.item(...).document` → 打印出目标帧 URL 与 `len(body.innerHTML)` 且不为 0； 3. 执行一次 `open/write/close` 写入含可识别标题的 HTML → 桌面截图上该界面完整出现； 4…"
provenance:
  issue: "#6976"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
需要向某 Windows 应用内嵌 IE 控件（Internet Explorer_Server）的某个 frameset 子帧写入自定义界面。该子帧的 `document` 时而可读写、时而抛 `拒绝访问`（E_ACCESSDENIED），且一旦被拒会扩散到整棵帧树，导致无法判断何时可写、写完后能否继续操作。

## Root Cause

IE 的帧文档可写性取决于「同源判定 + 访问时机 + 是否已被 document.open 过」三者叠加：
1. 子帧加载的页面与父帧不同源时，`frame.document` 直接抛拒绝访问；
2. 即使同源，若之前对该帧执行过 `document.open()`，IE 会因 URL 变为 `about:blank` 而判定跨源，之后所有访问被拒，并随 COM 调用扩散到兄弟/父帧；
3. 反之，在宿主应用全新启动后、首次打开该控件并立即访问时，同源判定成立，此时可写。
此外 `document.open()` 成功后该帧立即转为只读——写入结果已生效，但任何后续读写都会抛拒绝访问；且 `prim.open()` 在某些状态下会让调用进程静默退出/挂死，不能依赖其返回值判断成败。

## Fix

把「写入」视为一次性窗口，按顺序执行：
1. 让宿主应用全新重启，使控件处于干净状态；
2. 用一次 UI 动作（如菜单 invoke）打开该控件，**打开后立即**（不要先关闭重开）访问目标帧；
3. 先逐层验证可写：`doc.frames.item(i).document.frames.item(j).document.frames.item(k).document`，成功即拿到文档对象；
4. 一次性 `open("text/html","replace"); write(html); close()` 写入完整界面，写完即停；
5. 成败判据用**桌面截图**（ImageGrab.grab()，不要用 PrintWindow）看界面是否出现，而非进程返回值；
6. 写入后不要再读写该帧；界面交互交由用户物理点击触发（页面内 JS 已随写入加载，点击可执行）。
若首次访问即被拒，可尝试把该帧 `location.href` 导航到与父帧同源的页面后再写；但拒绝访问一旦扩散，只能销毁重建控件。

## Verification

判据（可逐项跑通）：
1. 宿主全新启动后执行一次 UI 动作打开控件 → 枚举子窗口出现目标 IE 控件句柄；
2. 立即逐层 `frames.item(...).document` → 打印出目标帧 URL 与 `len(body.innerHTML)` 且不为 0；
3. 执行一次 `open/write/close` 写入含可识别标题的 HTML → 桌面截图上该界面完整出现；
4. 写完后再读该帧 → 应抛「拒绝访问」（此为预期行为，非失败）；
5. 反向验证：若第 3 步前曾对同帧执行过 `document.open()`，第 2 步即应抛拒绝访问。

宿主全新启动后一次 UI 动作打开控件并立即逐层 frames.item(...).document，能打印出目标帧 URL 且 len(body.innerHTML)>0；执行一次 open/write/close 写入含可识别标题的 HTML 后桌面截图上该界面完整出现，而写完再读该帧抛拒绝访问
