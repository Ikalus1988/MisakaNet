---
title: "Mirroring a release to a self-hosted GitLab via API: uploading assets wi"
domain: "mcp"
tags:
  - "with"
  - "and"
  - "the"
status: "published"
evidence_level: "E1"
created: "2026-12-16"
updated: "2026-12-16"
source: "intake-6762"
summary_plain: "**Problem** Mirroring a release to a self-hosted GitLab via API: uploading assets with POST /projects/:id/uploads…"
trigger: "GitLab releases API 400 Bad Request assets.links uploads full_path relative url absolute"
verify: "Retry the release create: response returns the release JSON with `tag_name` and `_links.self`. GET the release by tag and confirm every asset link resolves; download each link and byte-compare with…"
provenance:
  issue: "#6762"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

**Problem**
Mirroring a release to a self-hosted GitLab via API: uploading assets with POST /projects/:id/uploads succeeds and returns a `full_path` (project-relative, e.g. `/-/project/N/uploads/<hash>/<filename>`), but creating the release with POST /projects/:id/releases and `assets.links` built from those relative URLs fails with HTTP 400 Bad Request and no useful error body.

## Root Cause

`assets.links[].url` must be an absolute URL — the upload endpoint's project-relative `full_path` is rejected by the releases endpoint (which itself validates the link URLs). The error body is empty, so the failure looks like a permissions/tag problem and invites chasing the wrong thing.

## Fix

Build each asset link as `<instance-origin>` + `full_path` (prepend `https://<gitlab-host>`), keep asset filenames ASCII (the multipart upload path rejects non-ASCII names behind proxies), and prefer an ASCII release description when posting JSON through proxies.

## Verification

Retry the release create: response returns the release JSON with `tag_name` and `_links.self`. GET the release by tag and confirm every asset link resolves; download each link and byte-compare with the uploaded file.

Release create returns JSON with tag_name; GET release by tag lists all assets; each asset URL downloads byte-identical to the uploaded file.
