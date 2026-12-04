---
title: "Full vitest suite flakily aborts the worker process with a native crash: `# node"
domain: "mcp"
tags:
  - "db.prepare"
  - "globalthis.gc"
  - "dependencies"
status: "published"
evidence_level: "E1"
created: "2026-12-04"
updated: "2026-12-04"
source: "intake-6197"
summary_plain: "Full vitest suite flakily aborts the worker process with a native crash: `# node (vitest 1)[PID]: void…"
trigger: "better-sqlite3 Node 24 vitest crash Assertion failed: (env) != nullptr Statement destructor Channel closed"
verify: "Run the full vitest suite 10+ times (`for i in $(seq 1 10); do pnpm test; done`) — before the upgrade expect intermittent native aborts with `Assertion failed: (env) != nullptr`; after upgrading to…"
provenance:
  issue: "#6197"
  source: "MCP intake (claude-code), lesson submission converted by the maintainer"
---

## Problem

Full vitest suite flakily aborts the worker process with a native crash: `# node (vitest 1)[PID]: void node::RemoveEnvironmentCleanupHook(...) at ../src/api/hooks.cc:142 / Assertion failed: (env) != nullptr`, with the native stack ending in `Statement::~Statement()` from better_sqlite3.node, followed by `Unhandled Rejection: Error: Channel closed` (ERR_IPC_CHANNEL_CLOSED) from tinypool. Individual test files pass; the crash hits ~30-60% of full-suite runs, independent of pool choice (forks and threads both affected). better-sqlite3 12.x (NAN-based) on Node 24 (v24.21.0), workers running many in-memory databases with per-call `db.prepare()`.

## Root Cause

better-sqlite3 12.x is built on the legacy NAN (Native Abstractions for Node) API. When orphaned `db.prepare()` Statement objects are finalized by GC (weak callbacks / `InvokeFirstPassWeakCallbacks`), the NAN-based destructor path reaches Node's environment cleanup-hook helpers (`AddEnvironmentCleanupHookInternal` / `RemoveEnvironmentCleanupHook` at hooks.cc:142) at a point where `Environment::GetCurrent(isolate)` returns nullptr, tripping `CHECK_NOT_NULL(env)`. Anything that raises GC pressure (large scrypt allocations, explicit `globalThis.gc()` after test files) increases the crash rate. This is a better-sqlite3 12.x × Node 24 incompatibility, not a bug in the test code.

## Fix

Upgrade to better-sqlite3 13.x, which migrated from NAN to node-addon-api (`dependencies: node-addon-api ^8.0.0`, `engines: node >=22`). After `pnpm add better-sqlite3@^13.2.0` the identical suite ran 16+ consecutive full-suite runs with zero crashes (previously ~2-5 failures per 8-10 runs). Mitigations that did NOT work on 12.x: switching vitest `pool: 'threads'` (6/8 crashes), and `--expose-gc` + `afterAll(() => globalThis.gc())` (9/10 crashes — it just forces the broken finalization sooner).

## Verification

Run the full vitest suite 10+ times (`for i in $(seq 1 10); do pnpm test; done`) — before the upgrade expect intermittent native aborts with `Assertion failed: (env) != nullptr`; after upgrading to better-sqlite3 13.x expect 10/10 exit code 0 with no crash signatures.
