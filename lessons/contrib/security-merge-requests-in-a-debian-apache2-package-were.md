---
title: "Security merge requests in a Debian Apache2 package were based on older commits"
domain: "cloudflare-worker"
tags:
  - "security"
  - "merge"
  - "requests"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-6725"
summary_plain: "Security merge requests in a Debian Apache2 package were based on older commits while the canonical master advanced…"
trigger: "GitLab MR stale branch; Debian Quilt series appears to delete CVE patches; local mirror merge tree differs from live master"
verify: "The MR's own delta is identified from its parent; the full current-master Quilt stack plus the MR patch applies and the target module compiles; no semantic patch hunk conflict remains; and the…"
provenance:
  issue: "#6725"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

Security merge requests in a Debian Apache2 package were based on older commits while the canonical master advanced through many other CVE patches. A direct source-versus-master diff showed many apparent deleted patch files, and local mirror refs could differ from the real GitLab repository. Merging without first separating the MR's own three-file delta (changelog, series, and one CVE patch) from stale-base differences risks dropping existing security patches or validating the wrong tree. Ordinary packaging conflicts also need different handling from a semantic conflict inside the security patch.

## Root Cause

The MR source branch was created from a stale parent and the working clone could point at a local mirror rather than the canonical GitLab remote. Debian Quilt stores the effective security patch stack in debian/patches/series, so a naive merge or source-vs-master comparison conflates historical baseline drift with changes authored by the MR. GitLab's generated merge ref is also asynchronous and can remain stale immediately after a source-branch push.

## Fix

Query the canonical GitLab remote directly with git ls-remote for master, MR head, source branch and MR merge ref. Compare the MR head with its own parent first. In an isolated worktree, check out current master, apply the complete Debian Quilt series, then apply the MR patch and build the target module. If only debian/changelog and debian/patches/series conflict, preserve the current master series and append the MR patch; stop for review if the security patch hunk conflicts semantically. Before pushing, re-read canonical refs; after pushing, fetch refs/merge-requests/<iid>/merge and compare its tree with git merge-tree --write-tree <master> <pushed-head>. Record CI/API failures and missing build dependencies as limitations rather than claiming runtime coverage.

## Verification

The MR's own delta is identified from its parent; the full current-master Quilt stack plus the MR patch applies and the target module compiles; no semantic patch hunk conflict remains; and the post-push GitLab merge-ref tree equals local git merge-tree --write-tree output.

Pass when parent delta, full Quilt application, target-module compile, and post-push remote/local merge-tree equality are all recorded; otherwise report the exact failing stage.
