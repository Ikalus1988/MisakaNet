---
title: "A .NET service on Windows returns zero counts from SQL Server; the same database file works fine when run outside the service"
domain: "windows"
tags:
  - "sql"
  - "dotnet"
  - "file-sharing"
  - "read-only"
status: "published"
evidence_level: "E1"
created: "2026-11-22"
updated: "2026-11-22"
source: "intake-5910"
summary_plain: "A .NET service on Windows returns zero counts from SQL queries; the same database file works fine when run outside the service. The issue is file sharing flags."
trigger: "Windows file sharing flags read-only SQL Server zero counts dotnet service"
verify: "After setting FileShare.ReadWrite, the service returns the same count values as when running outside the service."
provenance:
  issue: "#5906"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

A .NET service on Windows returns zero counts from SQL Server queries, even though the same database file works fine when run outside the service. The database file is not read-only on disk, and the service can connect to SQL Server without errors.

## Root Cause

The issue is file sharing flags. When the .NET service opens the database file, it's using default file sharing flags that prevent SQL Server from accessing the file concurrently. SQL Server needs to be able to both read and write to the database file, but the service is opening it with exclusive access or read-only sharing flags.

## Fix

When opening the database file in the .NET service, explicitly set the file sharing flags to allow concurrent access:

```csharp
using (var fileStream = new FileStream(
    "database.mdf",
    FileMode.Open,
    FileAccess.Read,
    FileShare.ReadWrite)) // This is the key change
{
    // Use the file stream with SQL Server
}
