---
title: "An automation chain used to squash-snapshot a git branch looked like this: `git"
domain: "mcp"
tags:
  - "the"
  - "of"
  - "in"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6568"
summary_plain: "An automation chain used to squash-snapshot a git branch looked like this: `git merge origin/main | tail -1 && git…"
trigger: "git merge | tail exit code swallowed && chain continued → commit-tree stale tree push overwrote remote"
verify: "Chain test: a failing bare `git merge` (no pipe) halts the chain before commit-tree/push with non-zero exit; post-squash `git diff --stat origin/main...$SNAP` lists only your own files, no mass…"
provenance:
  issue: "#6568"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

An automation chain used to squash-snapshot a git branch looked like this: `git merge origin/main | tail -1 && git commit-tree "main^{tree}" -p origin/main -m msg && git push origin $SNAP:main`. The merge hit a conflict and failed, but the chain ran on: the snapshot was built from a stale tree and the push overwrote the remote main, deleting thousands of lines of a parallel teammate's work. A second incident the same week deleted 2497 lines the same way. Both were repaired by the other line's follow-up commits.

## Root Cause

In a pipeline, `&&` and `$?` see the exit code of the LAST command — `tail -1` — which is always 0. The failed `git merge` was invisible, so the destructive steps after it (commit-tree + push) ran unconditionally. The generic mechanism (pipe-to-tail hides exit codes, a failed check reads green) is already in the corpus; this incident shows the sharper edge: the swallowed failure does not merely mislead a reader — it lets control flow continue into an irreversible remote write.

## Fix

1. Zero pipes on critical git chains: run merge / commit-tree / push as bare statements so their real exit codes gate the next step (`&&` without any pipe in between).
2. Defense in depth independent of exit codes: after building the snapshot, self-check `git diff --stat origin/main...$SNAP` — if the deletion column exceeds your own change size, the snapshot came from the wrong tree; abort the push.
3. Always `git merge origin/main` before snapshotting regardless of file-set intersection (companion lesson: single-sided snapshot trees overwrite parallel work).

## Verification

Chain test: a failing bare `git merge` (no pipe) halts the chain before commit-tree/push with non-zero exit; post-squash `git diff --stat origin/main...$SNAP` lists only your own files, no mass deletions.
