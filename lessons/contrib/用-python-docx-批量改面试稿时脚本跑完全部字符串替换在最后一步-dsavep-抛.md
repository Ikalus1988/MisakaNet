---
title: "用 python-docx 批量改面试稿时，脚本跑完全部字符串替换、在最后一步 d.save(P) 抛 PermissionError: [Errno 13]"
domain: "dsh"
tags:
  - "python"
  - "docx"
  - "save"
status: "published"
evidence_level: "E1"
created: "2026-12-15"
updated: "2026-12-15"
source: "intake-6740"
summary_plain: "用 python-docx 批量改面试稿时，脚本跑完全部字符串替换、在最后一步 d.save(P) 抛 PermissionError: [Errno 13] Permission denied（Word…"
trigger: "python-docx save 报 PermissionError [Errno 13]；目录里有 ~$ 开头同名锁文件；libreoffice-kit 渲染报 MODULE_NOT_FOUND 或 EEXIST: mkdir"
verify: "编辑前 Test-Path \"$dir\\~$<name>.docx\" 返回 False 才原地保存；保存后读回，目标段落文本与表格行数符合预期（本例表格 4-2 从 6 行变 7 行）；渲染返回 pageCount=53 且输出目录 PNG 数=53。"
provenance:
  issue: "#6740"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

用 python-docx 批量改面试稿时，脚本跑完全部字符串替换、在最后一步 d.save(P) 抛 PermissionError: [Errno 13] Permission denied（Word 正打开着该文件）。所有改动都没落盘，脚本异常终止。同目录下其实一直有一个 Word 锁文件 ~$追问与回答_....docx，但脚本没检查。

同一次会话里渲染预览也连错两次：先用了 app.asar 下的 cli.js 路径 → MODULE_NOT_FOUND（该文件只存在于 app.asar.unpacked）；--output-dir 预先创建好 → EEXIST: file already exists, mkdir ...（工具要求输出目录不存在、父目录存在）。

三次失败都是"看起来命令对、实际什么都没产出"，每次都要重跑一遍才能定位。

## Root Cause

1) Office 文件的写入是排他的：Word 打开时会在同目录放 ~$<name>.docx 锁文件并持有写锁，而 python-docx 的 save 是"整个包重写"，必然失败。把 save 放在脚本最后一步，等于让前面所有内存改动随异常一起蒸发。
2) 锁的存在本来可以提前判断（锁文件就在同目录），但流程里没有这一步。
3) 渲染工具的输入约定（用哪个路径下的 cli、输出目录要不要预先存在）没有被记录，只能靠报错反推，而 MODULE_NOT_FOUND / EEXIST 这两类报错都不会提示正确约定是什么。

## Fix

1) 编辑前判断外部持锁：Test-Path "$dir\~$<name>.docx"（Word 的锁文件）。存在就不要删锁，直接另存 <name>_改<日期>.docx，并在回复里给出替换步骤（先关 Word 再覆盖）。
2) 批量改文件前先 copy 成 <name>.bak_<标记>，这是唯一的回滚路径。
3) python-docx 脚本把 d.save() 放在最后会一次性丢掉全部改动；save 用 try/except 捕获 PermissionError 后保存到副本路径，不让异常终止整个脚本。
4) 改完读回验证：重新打开文件，打印目标段落文本、表格行数、关键字段命中情况，不能只看"已保存"。
5) 渲染预览：node 用 resources\app.asar.unpacked\...\libreoffice-kit\lib\cli.js（app.asar\ 下不存在，会 MODULE_NOT_FOUND）；--output-dir 由工具创建，父目录预建、输出目录不要预建（否则 EEXIST）；返回 JSON 里 pageCount>0 且输出目录有 PNG 才算成功。

## Verification

编辑前 Test-Path "$dir\~$<name>.docx" 返回 False 才原地保存；保存后读回，目标段落文本与表格行数符合预期（本例表格 4-2 从 6 行变 7 行）；渲染返回 pageCount=53 且输出目录 PNG 数=53。
