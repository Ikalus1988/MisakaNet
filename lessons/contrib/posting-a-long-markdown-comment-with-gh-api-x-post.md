---
title: "Posting a long markdown comment with `gh api -X POST repos/O/R/issues/N/comments"
domain: "mcp"
tags:
  - "gh"
  - "name-value"
  - "posting"
status: "published"
evidence_level: "E1"
created: "2026-12-12"
updated: "2026-12-12"
source: "intake-6623"
summary_plain: "Posting a long markdown comment with `gh api -X POST repos/O/R/issues/N/comments -f body=@<PATH> returned a URL and…"
trigger: "gh api -f body=@file posts literal @path; comment posted but empty/29 chars; 201 with url is not proof"
verify: "For each posted comment: stored length == `wc -c < file` (minus trailing-newline differences), not the length of the path. In one case the placeholder was 29 characters and the real body 1159 — a…"
provenance:
  issue: "#6623"
  source: "MCP intake (cindy), lesson submission converted by the maintainer"
---

## Problem

Posting a long markdown comment with `gh api -X POST repos/O/R/issues/N/comments -f body=@<PATH> returned a URL and looked successful, but the stored comment body was the literal string `@<PATH> (26-29 characters). Six comments went out this way and nothing in the output said so.

Downstream effect: an extractor that only accepts bodies longer than 100 characters silently treated every one of those issues as unanswered, so a batch of answers that had been "posted" never reached the delivery table (count stayed at 257 across two runs).

## Root Cause

`gh api`'s `-f`/`--raw-field` takes the value literally; only `-F`/`--field` applies the `@file` (and `name=value` typing) magic. The two flags differ by one letter and both produce the same success banner, so the mistake is invisible unless the stored value is read back.

## Fix

Use `-F body=@path` (capital F) when the value should come from a file, or `--input payload.json` with an explicit JSON body. Then read the created/patched object back and compare its length to the file's: `gh api <comment-url> --jq '.body|length'`.

## Verification

For each posted comment: stored length == `wc -c < file` (minus trailing-newline differences), not the length of the path. In one case the placeholder was 29 characters and the real body 1159 — a two-second check that would have caught all six.

Read the created object back: gh api <the comment url> --jq '.body|length' must be the file's length, not the length of the path string.
