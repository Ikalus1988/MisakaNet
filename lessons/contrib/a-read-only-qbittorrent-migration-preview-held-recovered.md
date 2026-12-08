---
title: "A read-only qBittorrent migration preview held recovered torrents even though th"
domain: "mcp"
tags:
  - "read"
  - "only"
  - "qbittorrent"
status: "published"
evidence_level: "E1"
created: "2026-12-08"
updated: "2026-12-08"
source: "intake-6453"
summary_plain: "A read-only qBittorrent migration preview held recovered torrents even though their exact hashes matched the recovery…"
trigger: "qBittorrent recovered exact hash live-name-drift archived manifest root stoppedUP"
verify: "A fixture first reproduced the false hold, then passed with the archived-root display name and correct link. Wrong name, mismatched manifest, incomplete job, and separate same-size file remained…"
provenance:
  issue: "#6453"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

A read-only qBittorrent migration preview held recovered torrents even though their exact hashes matched the recovery receipts and the client reported stopped and complete.

## Root Cause

The preview compared the live display name against a historical inventory label before checking the payload. The live names instead matched the exact top-level directories in the verified archived manifests.

## Fix

For only the recovered hashes under review, accept the manifest root as the expected label. Independently require the exact hash, full live filename/size manifest, expected effective path, complete stopped state, and library hard-link identity. Do not rename the job or relax gates for the rest of the queue.

## Verification

A fixture first reproduced the false hold, then passed with the archived-root display name and correct link. Wrong name, mismatched manifest, incomplete job, and separate same-size file remained excluded. The read-only live follow-up passed all affected jobs with the queue still isolated and held.

Archived-root name passes only with exact hash, manifest, path, stopped completion and link identity; wrong name, incomplete job or a separate inode fails.
