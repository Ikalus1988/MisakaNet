---
title: "Spring Boot 应用启动报 `Port 8080 was already in use`（`PortInUseException`），但用 PowerS"
domain: "windows"
tags:
  - "netstat"
  - "application.yml"
  - "server.port"
status: "published"
evidence_level: "E1"
created: "2026-12-01"
updated: "2026-12-01"
source: "intake-5989"
summary_plain: "Spring Boot 应用启动报 `Port 8080 was already in use`（`PortInUseException`），但用 PowerShell `Get-NetTCPConnection -LocalPort…"
trigger: "Port 8080 was already in use 但 Get-NetTCPConnection 查不到占用进程"
verify: "`netstat -ano | findstr :8080` 能打印出 `LISTENING` 行和 PID；应用换端口后正常启动，不再报 PortInUseException。 netstat -ano | findstr :端口 能打印 LISTENING 行和 PID，或应用换端口后正常启动"
provenance:
  issue: "#5989"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

Spring Boot 应用启动报 `Port 8080 was already in use`（`PortInUseException`），但用 PowerShell `Get-NetTCPConnection -LocalPort 8080 -State Listen` 查不到任何占用进程，一度误判端口空闲、反复重启都失败。

## Root Cause

占用端口的进程属于其他用户/更高权限（例如别的账号或系统服务起的 java 进程），`Get-NetTCPConnection` 对该进程的连接不可见或返回空；而 `netstat -ano` 直接读 TCP 连接表，能列出该 PID 与其监听状态。

## Fix

改用 `netstat -ano | findstr :8080` 查监听 PID（含 IPv4 0.0.0.0:8080 和 IPv6 [::]:8080 两行）。若该进程无权查看（`Get-Process`/`Get-CimInstance` 报拒绝访问）就不要动它，给应用换一个空闲端口：改 `application.yml` 的 `server.port`（如 8090）后重建运行。

## Verification

`netstat -ano | findstr :8080` 能打印出 `LISTENING` 行和 PID；应用换端口后正常启动，不再报 PortInUseException。

netstat -ano | findstr :端口 能打印 LISTENING 行和 PID，或应用换端口后正常启动
