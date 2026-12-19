---
title: "DWG 批量转 PDF 时，SolidWorks 未运行，Start-Process 启动的 SLDWORKS.exe 停在启动画面（窗口标题 SOLIDWOR"
domain: "windows"
tags:
  - "dwg"
  - "pdf"
  - "solidworks"
status: "published"
evidence_level: "E1"
created: "2026-12-18"
updated: "2026-12-18"
source: "intake-6829"
summary_plain: "DWG 批量转 PDF 时，SolidWorks 未运行，Start-Process 启动的 SLDWORKS.exe 停在启动画面（窗口标题 SOLIDWORKS Premium 2024…"
trigger: "DWG 转 PDF SolidWorks GetActiveObject 0x8002802B eDrawings FNP Print5 无文件"
verify: "手动打开 SolidWorks 并新建空文档后，PowerShell [Runtime.InteropServices.Marshal]::GetActiveObject(\"SldWorks.Application\").RevisionNumber() 返回版本号即 SW 路线可用。"
provenance:
  issue: "#6829"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

DWG 批量转 PDF 时，SolidWorks 未运行，Start-Process 启动的 SLDWORKS.exe 停在启动画面（窗口标题 SOLIDWORKS Premium 2024 SP5.0，Responding），GetActiveObject("SldWorks.Application") 持续报 0x8002802B / 0x800401E3，轮询 20 分钟仍未注册 COM。随后改用 eDrawings 2024 API 又踩坑 20 分钟：无窗口 EModelViewControl.OpenDoc 挂起；EModelViewApp.SaveActiveDocumentAs2(".pdf") 不产出文件；写 C# WinForms/AxHost 宿主后报 "Unable to find FNP security runtime shared object"（宿主 exe 不在 eDrawings 目录）；切到 eDrawings 目录运行后 Print5 因输出目录不存在静默失败。

## Root Cause

1) DWG→PDF 路线依赖正在运行且 COM 可用的 SolidWorks；Start-Process 拉起的 SW 可能长时间停在启动画面、不注册 COM，重试无用。
2) eDrawings 是 ActiveX，必须宿主在带消息循环的窗口；其 FNP 运行库按 DLL 搜索路径加载，exe 需放在 eDrawings 目录或 PATH 包含该目录；Print5 对不存在的输出目录不报错。
3) 操作错误：把"让用户手动打开 SolidWorks 并新建空文档"这 1 步，换成了 20 分钟连续试错，异步轮询超时设到 60–120 秒。

## Fix

- SolidWorks COM 不可用时，立刻让用户手动打开 SolidWorks 并新建空文档，再跑已验证脚本：GetActiveObject("SldWorks.Application") → SetUserPreferenceToggle(21,true)、SetUserPreferenceToggle(8,false)、PreSelectDwgTemplateSize(16,"") → GetImportFileData → SetImportMethod("*",1) → LoadFile4(file,"",imp,[ref]err) → SaveAs3(pdf,0,0)；SW 导入多出的空白页用 fitz 删除。
- 必须走 eDrawings 时：AxHost(CLSID 22945A69-1191-4DCF-9E6F-409BDE94D101) 放入 WinForms 窗体并跑 Application.DoEvents；工作目录设为 eDrawings 安装目录；先建输出目录；轮询 SheetCount>0 后 SetPageSetupOptions + Print5(false, src, false, false, true, 2, 1.0, 0, 0, true, 1, 1, outPdf) 并轮询文件稳定；不要用无窗口 OpenDoc 或 SaveActiveDocumentAs2 导 PDF。
- 止损规则：环境类阻塞最多试 2 次、每次等待 ≤20 秒，不成就让用户做那一步手动操作。

## Verification

手动打开 SolidWorks 并新建空文档后，PowerShell [Runtime.InteropServices.Marshal]::GetActiveObject("SldWorks.Application").RevisionNumber() 返回版本号即 SW 路线可用。
