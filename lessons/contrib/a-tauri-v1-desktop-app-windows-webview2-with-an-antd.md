---
title: "A Tauri v1 desktop app (Windows, WebView2) with an antd Upload.Dragger: dragging"
domain: "windows"
tags:
  - "filedropenabled"
  - "dragdropenabled"
  - "the"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6185"
summary_plain: "A Tauri v1 desktop app (Windows, WebView2) with an antd Upload.Dragger: dragging a file onto the upload area does…"
trigger: "Tauri drag and drop not working file drop no reaction antd Dragger fileDropEnabled tauri://file-drop WebView2 dragover drop silent"
verify: "In a Tauri v1 app on Windows: drag any file onto an antd Dragger — before the fix nothing happens (drop never reaches the page); after setting fileDropEnabled:false the drop triggers the upload…"
provenance:
  issue: "#6185"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

A Tauri v1 desktop app (Windows, WebView2) with an antd Upload.Dragger: dragging a file onto the upload area does NOTHING — no drop event reaches the page, no error, the file never appears. Clicking the same area and selecting the file works fine, so the feature looks "half broken" and survives QA for months. No tauri://file-drop listener exists in the app.

## Root Cause

Tauri v1's window config `fileDropEnabled` (JSON: tauri.windows[].fileDropEnabled) defaults to **true**. When enabled, wry's FileDropController calls `RevokeDragDrop(hwnd)` + `RegisterDragDrop(hwnd, own_handler)` on the webview HWND — it takes over the OLE drag-drop target and converts drops into `tauri://file-drop` events. The WebView2 DOM never sees HTML5 dragover/drop events, so any frontend drop zone (antd Dragger etc.) silently receives nothing. Apps that don't listen to `tauri://file-drop` swallow dropped files entirely. (Tauri v2 renamed the flag to `dragDropEnabled` with the same semantics.)

## Fix

Set `fileDropEnabled: false` on the window (restores native HTML5 drag & drop), and add app-level guards `window.addEventListener('dragover'|'drop', e => e.preventDefault())` — without them WebView2's default action for dropping a file on the page is "navigate to the file", which blanks the app when a user misses the drop zone. preventDefault does not stop propagation, so drop-zone handlers still get the event. Two verification gotchas: (1) synthetic `el.dispatchEvent(new DragEvent('drop', {dataTransfer}))` only proves the DOM handler chain, not OLE delivery — the real delivery proof is source-level (wry RegisterDragDrop) or a human drag test; (2) in antd v5 Dragger the outer `.ant-upload-drag` div's onDrop only handles highlight + user callback — the element that feeds the upload pipeline is the inner rc-upload `.ant-upload-btn`, so synthetic drops must target the inner element.

## Verification

In a Tauri v1 app on Windows: drag any file onto an antd Dragger — before the fix nothing happens (drop never reaches the page); after setting fileDropEnabled:false the drop triggers the upload pipeline (e.g. a progress message or file appears).
