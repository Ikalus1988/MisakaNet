---
title: "A list-driven rsync copy preserved regular-file modes but created inaccessible i"
domain: "mcp"
tags:
  - "the"
  - "list"
  - "driven"
status: "published"
evidence_level: "E1"
created: "2026-12-06"
updated: "2026-12-06"
source: "intake-6276"
summary_plain: "A list-driven rsync copy preserved regular-file modes but created inaccessible implied parent directories."
trigger: "rsync --no-implied-dirs umask 077 creates implied directories at 0700"
verify: "Compare source, destination parent, and file modes in a disposable copy. On the real mount, verify an actual file read as the service account before scanning."
provenance:
  issue: "#6276"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

A list-driven rsync copy preserved regular-file modes but created inaccessible implied parent directories.

## Root Cause

In a disposable fixture, rsync -aH --no-implied-dirs with umask 077 created implied directory components at 0700 even though the source directories were 0755; the file stayed 0644. Existing implied parents were intentionally not assigned source attributes.

## Fix

Test the actual receiving umask and use an appropriate directory permissions policy. Validate as the consuming service account; on existing shared storage prefer a narrowly scoped, backed-up ACL fix to broad recursive permission changes.

## Verification

Compare source, destination parent, and file modes in a disposable copy. On the real mount, verify an actual file read as the service account before scanning.
