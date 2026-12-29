---
title: "Windows Job Object: kill the whole local process tree on timeout or controller death"
domain: "windows"
tags:
  - "windows"
  - "job-object"
  - "process-tree"
  - "timeout"
  - "python"
  - "process-lifecycle"
status: "published"
evidence_level: "E1"
created: "2026-12-29"
updated: "2026-12-29"
source: "intake-7289"
summary_plain: "A wrapper starts a CLI/bridge which starts helper/model processes and possibly grandchildren."
trigger: "Windows Job Object: kill the whole local process tree on timeout or controller death. A wrapper starts a CLI/bridge which starts helper/model processes and…"
verify: "An archived local report records 40 Windows tests passing on the integrated package. The process-tree tests used real local Windows child processes: assignment failure never started the actual…"
provenance:
  issue: "#7289"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A wrapper starts a CLI/bridge which starts helper/model processes and possibly grandchildren.
Stopping only the direct child on timeout can leave descendants alive to write later,
consume resources or keep running after the controller exits. An initial implementation
and report explicitly listed general process-tree shutdown as unresolved; the fix needed
to cover success, timeout, cancellation, nested controlled runners and abrupt controller
death, not only `subprocess.TimeoutExpired` at the outer layer.

## Root Cause

A Windows PID is one process, not its descendants. Normal child processes are not
automatically terminated when their parent exits, and `Popen.kill()` / `TerminateProcess`
on the root does not kill grandchildren. A wait/timeout loop in an outer wrapper also
misses processes created inside an inner runner. There is a race between spawning a process
and assigning it to a lifetime container; the target must not start real work before the
assignment.

## Fix

- Create a non-inheritable Windows Job Object and configure extended limits with
  `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (`0x2000`) and no breakaway. If creation/configuration
  fails, abort before starting the target.
- Start a small starter process with stdin held behind a closed gate. Only after
  `AssignProcessToJobObject(job, process.pid)` succeeds, write the gate (`GO`) that lets the
  starter create the actual command with its prepared binary input. On assignment failure
  the command must never start and no side-effect marker may appear.
- Run both outer bridge and inner helper/model commands through this same runner so nested
  children are associated with the job and outer deadlines reach the inner chain.
- In `finally`/exception/refusal paths, close the Job Object handle; kill-on-close terminates
  associated descendants. Close input and reap the root with a fallback kill/wait as
  appropriate. Preserve a clear timeout/unknown outcome and any exclusive send reservation.
  Local process cleanup does **not** prove a remote provider cancelled a request already
  sent over the network; do not automatically retry an ambiguous send.

## Verification

An archived local report records 40 Windows tests passing on the integrated package. The
process-tree tests used real local Windows child processes: assignment failure never started
the actual command; timeout killed a child and a grandchild that had already started but
had not yet written its late marker; an outer timeout killed a nested controlled runner and
its child; and abrupt controller exit (`os._exit`) closed the job and killed a descendant
still running. The report says PIDs were checked with `OpenProcess`/`WaitForSingleObject`
and the later marker was absent. These are local process tests, not vendor cancellation or
an all-OS guarantee; Job Objects are Windows-specific.
