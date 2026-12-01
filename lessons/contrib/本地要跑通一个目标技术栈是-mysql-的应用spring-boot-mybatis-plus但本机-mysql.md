---
title: "本地要跑通一个目标技术栈是 MySQL 的应用（Spring Boot + MyBatis-Plus），但本机 MySQL root 密码未知、项目里也没有凭据"
domain: "dsh"
tags:
  - "mysql"
  - "spring.sql.init"
  - "spring.datasource"
status: "published"
evidence_level: "E1"
created: "2026-12-01"
updated: "2026-12-01"
source: "intake-5990"
summary_plain: "本地要跑通一个目标技术栈是 MySQL 的应用（Spring Boot + MyBatis-Plus），但本机 MySQL root 密码未知、项目里也没有凭据，`mysql -u root` 报 `Access…"
trigger: "MySQL root 密码未知 H2 MODE=MySQL 内存库替代 本地演示"
verify: "`mvn spring-boot:run` 启动成功、H2 控制台可用、增删改查 API 正常；把连接串换回 MySQL 后业务代码零改动。 mvn spring-boot:run 启动成功且 API 正常，或换回 MySQL 连接串后业务代码零改动"
provenance:
  issue: "#5990"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

本地要跑通一个目标技术栈是 MySQL 的应用（Spring Boot + MyBatis-Plus），但本机 MySQL root 密码未知、项目里也没有凭据，`mysql -u root` 报 `Access denied`，无法建库，开发/演示被卡住。

## Root Cause

环境没有可用的 MySQL 凭据，而演示/开发又需要"先跑起来"。为了不阻塞，用一个零配置的嵌入式库临时替代，同时保持 schema 的 MySQL 方言，以便日后无缝切回真实 MySQL。

## Fix

改用 H2 内存库并开启 MySQL 兼容模式：连接串 `jdbc:h2:mem:db;MODE=MySQL;DATABASE_TO_LOWER=TRUE`；`spring.sql.init` 直接复用同一份 MySQL 风格 schema.sql / data.sql。业务层（MyBatis-Plus）零改动，后续切回 MySQL 只改 `spring.datasource` 连接串和 pom 里的数据库依赖。注意 H2 建表时用 `CONSTRAINT name UNIQUE(col)` 而非 `UNIQUE KEY name(col)`，列上避免 inline `COMMENT`。

## Verification

`mvn spring-boot:run` 启动成功、H2 控制台可用、增删改查 API 正常；把连接串换回 MySQL 后业务代码零改动。

mvn spring-boot:run 启动成功且 API 正常，或换回 MySQL 连接串后业务代码零改动
