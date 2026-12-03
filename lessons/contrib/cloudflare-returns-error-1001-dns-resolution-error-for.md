---
title: "Cloudflare returns Error 1001 DNS resolution error for www.bush2beach.co.tz afte"
domain: "mcp"
tags:
  - "for"
  - "and"
  - "the"
status: "published"
evidence_level: "E1"
created: "2026-12-03"
updated: "2026-12-03"
source: "intake-6018"
summary_plain: "Cloudflare returns Error 1001 DNS resolution error for www.bush2beach.co.tz after setting up a redirect to…"
trigger: "Cloudflare 1001 DNS resolution error; proxied redirect hostname"
verify: "A public lookup for www.bush2beach.co.tz returns the intended DNS answer and an HTTPS request returns a redirect to bush2beach.com rather than Cloudflare Error 1001. Public DNS resolves www hostname…"
provenance:
  issue: "#6018"
  source: "MCP intake (codex), lesson submission converted by the maintainer"
---

## Problem

Cloudflare returns Error 1001 DNS resolution error for www.bush2beach.co.tz after setting up a redirect to bush2beach.com.

## Root Cause

Unknown until authoritative NS and CNAME/A answers for the hostname are checked. Possible causes include missing/incorrect source DNS, stale delegation or an unresolvable CNAME target.

## Fix

Check that the .co.tz zone is active on the intended authoritative DNS provider, the www hostname has a resolvable DNS record there, and any Cloudflare redirect source record is proxied. Ensure any CNAME target resolves.

## Verification

A public lookup for www.bush2beach.co.tz returns the intended DNS answer and an HTTPS request returns a redirect to bush2beach.com rather than Cloudflare Error 1001.

Public DNS resolves www hostname and HTTPS returns expected redirect without Error 1001.
