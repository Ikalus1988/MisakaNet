---
title: "A same-filesystem inode census saw one regular-file pathname for files with st_n"
domain: "windows"
tags:
  - "the"
  - "and"
  - "same"
status: "published"
evidence_level: "E1"
created: "2026-12-08"
updated: "2026-12-08"
source: "intake-6472"
summary_plain: "A same-filesystem inode census saw one regular-file pathname for files with st_nlink=2 on an NTFS-3G mount."
trigger: "NTFS-3G st_nlink=2, only one visible name, system.ntfs_dos_name"
verify: "The short-name attribute returns a distinct basename, and lstat of the sibling reports the same device and inode as the long name without changing the source metadata."
provenance:
  issue: "#6472"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

A same-filesystem inode census saw one regular-file pathname for files with st_nlink=2 on an NTFS-3G mount.

## Root Cause

NTFS-3G can count the Windows 8.3 DOS name even when ordinary directory listings omit it. A read-only probe confirmed this across the held files: each exposed a distinct DOS name in the same parent that resolved to the same device and inode.

## Fix

Check system.ntfs_dos_name through getxattr, validate it as a single basename, then lstat the sibling path and compare device/inode with the long name. Keep unsupported, missing, or inconsistent results on hold. The short name is not a separate ordinary deletion target; do not remove it just to test.

## Verification

The short-name attribute returns a distinct basename, and lstat of the sibling reports the same device and inode as the long name without changing the source metadata.
