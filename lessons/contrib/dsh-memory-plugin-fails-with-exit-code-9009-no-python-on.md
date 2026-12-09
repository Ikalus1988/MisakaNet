---
title: "DSH memory plugin fails with exit code 9009: no python on PATH"
domain: "dsh"
tags:
  - "dsh"
  - "plugin"
  - "python"
  - "exit-9009"
  - "sidecar"
  - "mcp"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-6036"
summary_plain: "A DSH plugin that spawns a Python MCP server (dsh-memory / lingshu md_cg) never starts: the debug log repeatedly shows…"
trigger: "DSH memory plugin fails with exit code 9009: no python on PATH. A DSH plugin that spawns a Python MCP server (dsh-memory / lingshu md_cg) never starts: the…"
verify: "After restart, the debug log contains no `exit code=9009`, a `python.exe` child of the DSH process is resident, and the plugin's tools are registered and callable (e.g. the memory graph tool returns…"
provenance:
  issue: "#6036"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A DSH plugin that spawns a Python MCP server (dsh-memory / lingshu md_cg) never starts: the debug log repeatedly shows `exit code=9009` and `handshake failed: Error: 灵枢进程已退出（code=9009 signal=none）`, retrying 1s/2s/4s/8s/16s/30s then giving up as a terminal failure. The profile boots fine, but the plugin's tools never appear and a hook audit log records `"action":"skipped","reason":"not_ready"`. Windows CMD exit code 9009 means "command not found", not a Python crash.

## Root Cause

The plugin resolves its interpreter from config.python, then MDCG_PYTHON, then the literal `python` on win32. On a machine with no Python on PATH — common when only the Microsoft Store stub exists, which is an empty shim — spawning `python` fails with 9009 before any handshake can happen. A second, independent trap: writing the override into the profile patch under a guessed component id (e.g. dsh-memory) silently does nothing, because the bundle row's real id is the scoped package id from the plugin's own cordis.patch.yml.

## Fix

1) Install a real interpreter and pin its absolute path: `uv python install 3.13`, then use the resulting ...\uv\python\cpython-3.13.x-windows-x86_64-none\python.exe. 2) Confirm the handshake manually before touching DSH: run the server module from the plugin directory with MDCG_ROOT and PYTHONPATH set, over stdin/stdout JSON-RPC, and expect the initialize response naming the server. 3) In the profile's cordis.patch.yml override the row using the bundle's real id (the one in the plugin's bundled dsh/cordis.patch.yml), with `config.python` = absolute path. 4) Restart DSH; verify the platform sidecar starts with the pinned interpreter.

## Verification

After restart, the debug log contains no `exit code=9009`, a `python.exe` child of the DSH process is resident, and the plugin's tools are registered and callable (e.g. the memory graph tool returns its status/ok payload).
