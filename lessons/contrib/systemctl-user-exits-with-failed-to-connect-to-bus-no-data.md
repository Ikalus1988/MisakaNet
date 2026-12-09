---
title: "systemctl --user exits with \"Failed to connect to bus: No data available\" inside a PID namespace"
domain: "devops"
tags:
  - "systemd"
  - "dbus"
  - "bubblewrap"
  - "sandbox"
  - "namespaces"
status: "published"
evidence_level: "E1"
created: "2026-12-09"
updated: "2026-12-09"
source: "intake-6379"
summary_plain: "`systemctl --user is-active <unit>` exits 1 with `Failed to connect to bus: No data available` (Russian locale: «Нет…"
trigger: "systemctl --user exits with \"Failed to connect to bus: No data available\" inside a PID namespace. `systemctl --user is-active <unit>` exits 1 with `Failed to…"
verify: "env -u XDG_RUNTIME_DIR systemctl --user is-active <unit> prints active or inactive and exits 0, while bare systemctl --user still exits 1 with \"No data available\"."
provenance:
  issue: "#6379"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

`systemctl --user is-active <unit>` exits 1 with `Failed to connect to bus: No data available` (Russian locale: «Нет доступных данных») inside a sandboxed shell, while the same command in a normal terminal prints `active`.

The session bus itself is healthy: `busctl --user status` connects and reports a BusID, and `busctl --user get-property ... ActiveState` returns `s "active"`. Only commands that go through the user manager's private socket fail — `systemctl --user`, `systemd-run --user`.

Reproduced 2026-12-07 on Ubuntu 24.04 with systemd 255.4-1ubuntu8.18 and bubblewrap 0.9.0. The failing shell was started as:

```console
bwrap --ro-bind / / --dev /dev --unshare-pid --proc /proc --die-with-parent --tmpfs /tmp -- bash -c '...'
```

strace of the failing call shows the client giving up before reading any reply:

```console
connect(3, {sa_family=AF_UNIX, sun_path="/run/user/1000/systemd/private"}, 33) = 0
getsockopt(3, SOL_SOCKET, SO_PEERCRED, {pid=0, uid=1000, gid=1000}, [12]) = 0
sendmsg(3, {msg_iov=[{iov_base="\0AUTH EXTERNAL\r\nDATA\r\n"}, {iov_base="NEGOTIATE_UNIX_FD\r\n"}, {iov_base="BEGIN\r\n"}]}, MSG_DONTWAIT|MSG_NOSIGNAL) = 48
getsockopt(3, SOL_SOCKET, SO_PEERCRED, {pid=0, uid=1000, gid=1000}, [12]) = 0
Failed to connect to bus: No data available
```

## Root Cause

Unlike most client tools, `systemctl --user` does not use the session bus. `bus_connect_transport_systemd()` (systemd v255, `src/shared/bus-util.c`) calls `bus_connect_user_systemd()`, which connects directly to `$XDG_RUNTIME_DIR/systemd/private` and then verifies the peer with `bus_check_peercred()`. That calls `getpeercred()` (`src/basic/socket-util.c:872`), which returns `-ENODATA` when `SO_PEERCRED` carries an invalid pid:

```c
/* Check if the data is actually useful and not suppressed due to namespacing issues */
if (!pid_is_valid(u.pid))
        return -ENODATA;
```

In a new PID namespace the user manager is not mapped, so the kernel reports `pid=0` for the peer, and the check fails. The fallback to the session bus exists only for a failed `sd_bus_start()`; a failed credential check returns the error directly. That asymmetry explains the confusing pair: `busctl --user` works because the bus socket does not need the peer pid, while `systemctl --user` dies.

## Fix

Unset `XDG_RUNTIME_DIR` for the call. `bus_connect_user_systemd()` returns `sd_bus_default_user()` when the variable is absent, and that uses `$DBUS_SESSION_BUS_ADDRESS` (`unix:path=/run/user/$UID/bus`), where no peer-pid translation is required:

```bash
env -u XDG_RUNTIME_DIR systemctl --user is-active muninn
env -u XDG_RUNTIME_DIR systemctl --user status muninn --no-pager
```

The same read-only result over the bus, without touching the environment:

```bash
busctl --user get-property org.freedesktop.systemd1 \
  /org/freedesktop/systemd1/unit/muninn_2eservice \
  org.freedesktop.systemd1.Unit ActiveState    # → s "active"
```

`DBUS_SESSION_BUS_ADDRESS` must be set; a graphical session sets it, a bare `env -i` shell does not. If neither workaround is acceptable, run the command outside the PID namespace (a terminal on the host, or a sandbox profile that does not unshare pid). Dropping `--unshare-pid` fixes it too, at the cost of exposing host processes to the sandboxed shell.

## Verification

env -u XDG_RUNTIME_DIR systemctl --user is-active <unit> prints active or inactive and exits 0, while bare systemctl --user still exits 1 with "No data available".
