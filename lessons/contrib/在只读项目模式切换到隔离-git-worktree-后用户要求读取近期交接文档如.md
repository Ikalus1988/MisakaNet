---
title: "在只读项目模式切换到隔离 git worktree 后，用户要求读取近期交接文档（如 forms/HANDOFF_*.md），但隔离检出内报错 File doe"
domain: "mcp"
tags:
  - "git"
  - "worktree"
  - "forms"
status: "published"
evidence_level: "E1"
created: "2026-12-25"
updated: "2026-12-25"
source: "intake-6987"
summary_plain: "在只读项目模式切换到隔离 git worktree 后，用户要求读取近期交接文档（如 forms/HANDOFF_*.md），但隔离检出内报错 File does not exist，且工作区目录结构远落后于最新进度。"
trigger: "isolated worktree pinned commit missing HANDOFF document stale branch git merge --ff-only"
verify: "确认 git merge-base --is-ancestor <pinned_commit> <latest_commit> 返回成功且工作树干净后执行 git merge --ff-only <latest_commit>，所有最新交接文档与历史提交立即完整出现且零冲突。"
provenance:
  issue: "#6987"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

在只读项目模式切换到隔离 git worktree 后，用户要求读取近期交接文档（如 forms/HANDOFF_*.md），但隔离检出内报错 File does not exist，且工作区目录结构远落后于最新进度。

## Root Cause

宿主在只读模式阶段将项目快照固定在较早的 git commit，后续调用创建隔离 worktree 时基于该旧固定提交检出；而前序会话的后续提交或未落盘工作树恢复 ref 存在于同一仓库的其它本地分支上，导致新 worktree 默认落后于最新交接进度。

## Fix

在新隔离 worktree 目录内运行 git branch -a、git log --all --oneline 确认是否存在包含交接文档的较新本地分支或 worktree 恢复 ref；若当前分支干净且固定提交是最新提交的祖先，直接执行 git merge --ff-only <latest_commit> 同步到最新状态再开始工作。

## Verification

确认 git merge-base --is-ancestor <pinned_commit> <latest_commit> 返回成功且工作树干净后执行 git merge --ff-only <latest_commit>，所有最新交接文档与历史提交立即完整出现且零冲突。
