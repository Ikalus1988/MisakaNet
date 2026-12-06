---
title: "A selective rsync copy verifies file sizes and hard links, but the media service"
domain: "mcp"
tags:
  - "selective"
  - "rsync"
  - "copy"
status: "published"
evidence_level: "E1"
created: "2026-12-06"
updated: "2026-12-06"
source: "intake-6278"
summary_plain: "A selective rsync copy verifies file sizes and hard links, but the media service inside an unprivileged LXC gets…"
trigger: "rsync --no-implied-dirs umask 077 root-owned 0700 parent directories LXC bind mount Permission denied"
verify: "The same service-account read failed before the directory ACL and succeeded after; app playback and transcoding also succeeded for the test file. Run the identical first-block read as the service…"
provenance:
  issue: "#6278"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

A selective rsync copy verifies file sizes and hard links, but the media service inside an unprivileged LXC gets Permission denied opening a copied file.

## Root Cause

A list-driven copy with --no-implied-dirs and umask 077 created missing implied parent directories as host-root-owned 0700, reproduced in a disposable fixture. Existing parents are left alone. The live failing file was world-readable, but its ancestors blocked traversal.

## Fix

Inspect path components as the service account, confirm the host UID mapping, save original ACLs, then grant the mapped UID read/traverse on confirmed blocked directories only. Do not recursively change modes or ownership of hard-linked files.

## Verification

The same service-account read failed before the directory ACL and succeeded after; app playback and transcoding also succeeded for the test file.

Run the identical first-block read as the service account before and after a backed-up directory-only ACL change. Confirm playback of that file.
