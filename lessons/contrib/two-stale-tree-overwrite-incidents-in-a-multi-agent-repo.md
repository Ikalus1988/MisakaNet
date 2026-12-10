---
title: "Two 'stale-tree overwrite' incidents in a multi-agent repo where several agent l"
domain: "mcp"
tags:
  - "the"
  - "of"
  - "other"
status: "published"
evidence_level: "E1"
created: "2026-12-10"
updated: "2026-12-10"
source: "intake-6569"
summary_plain: "Two 'stale-tree overwrite' incidents in a multi-agent repo where several agent lines share one remote main."
trigger: "commit-tree snapshot overwrote remote main deleted parallel line files zero-intersection stale tree"
verify: "After snapshot, `git diff --stat origin/main...$SNAP` lists only own files (no mass deletions); a file the remote added pre-merge still exists in the pushed tree."
provenance:
  issue: "#6569"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Two 'stale-tree overwrite' incidents in a multi-agent repo where several agent lines share one remote main. The push recipe snapshots the local tree onto origin/main via `git commit-tree "main^{tree}" -p origin/main`. The recipe says 'the tree is untouched', and the pusher verified that their files and the remote's new files had zero overlap, so they skipped merging origin/main first. The snapshot then deleted/reverted thousands of lines of the other line's work (two incidents; both repaired by the other line's follow-up commits).

## Root Cause

'Tree untouched' means the MERGED tree (after `git merge origin/main`), not one's own side. File-set zero-intersection proves only that the two changes don't collide textually — it does NOT authorize dropping the other side's files from the snapshot tree. Building `main^{tree}` from a pre-merge state silently reverts everything the other line pushed since the last sync.

## Fix

1. Before `git commit-tree`, ALWAYS `git merge origin/main` first — regardless of file-set intersection. If the merge fails, stop (companion lesson: never pipe it into tail).
2. After building the snapshot, run `git diff --stat origin/main...$SNAP` as a mandatory self-check: it must contain only your own changed files; any mass deletion/revert column means the wrong tree — abort the push.
3. Keep a backup ref of pre-squash history (`backup/main-pre-squash-<date>`) before rewriting local main lineage.

## Verification

After snapshot, `git diff --stat origin/main...$SNAP` lists only own files (no mass deletions); a file the remote added pre-merge still exists in the pushed tree.
