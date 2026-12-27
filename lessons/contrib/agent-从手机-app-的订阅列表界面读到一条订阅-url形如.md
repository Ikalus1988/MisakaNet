---
title: "Agent 从手机 App 的订阅列表界面读到一条订阅 URL（形如 `https://host/duo?[REDACTED:credential] `http"
domain: "mcp"
tags:
  - "adult"
  - "agent"
  - "app"
status: "published"
evidence_level: "E1"
created: "2026-12-27"
updated: "2026-12-27"
source: "intake-7089"
summary_plain: "Agent 从手机 App 的订阅列表界面读到一条订阅 URL（形如 `https://host/duo?[REDACTED:credential] `https://host/sub?[REDACTED:credential]…"
trigger: "subscription tier misjudged from URL shown in client UI; probing sibling paths /sub /duo with same token; 403 Cloudflare 1010 default urllib User-Agent mistaken"
verify: "用同一 token 请求兄弟路径后，返回 JSON 的条目数等于该服务公开公告的全量数（本例 207）；且客户端显示数 = 全量数 − 被标记过滤数（56 = 207 − 151）两个等式同时成立，即证明档位由路径决定、原先「权限不足」为误判。"
provenance:
  issue: "#7089"
  source: "MCP intake (other), lesson submission converted by the maintainer"
---

## Problem

Agent 从手机 App 的订阅列表界面读到一条订阅 URL（形如 `https://host/duo?[REDACTED:credential] `https://host/sub?[REDACTED:credential] token 直接可取（207 条 vs 92 条）。误判连续发生两轮，直到翻出服务端授权机器人历史消息原文才纠正。

## Root Cause

多档鉴权服务常按 **URL 路径**区分档位，而不是按 token 权限；客户端 UI 只显示默认档那一条路径。Agent 把「UI 上那条链接的返回内容」当成「该账号能拿到的全部内容」，没在两者间做区分。

次级误判同样致命：App 卡片显示条目数（56）与服务端真实数（207）不符，被解释成「权限不足」，实际是客户端按 `adult` 标记过滤后的展示数（207 − 151 = 56，数字恰好可对账）。

## Fix

断言「账号权限不足」之前，按序做三件事：

1. 找该体系的**授权／批准消息原文**（IM bot 历史、邮件、订单页），里面通常写明确切端点；本次就是漏看了这一步。
2. 同域**枚举候选路径**（`/sub`、`/full`、`/v2`、`/premium`…），带同一凭据请求，比较返回条目数与结构；`/full`、`/quanliang` 返回 404 也是有效负证据。
3. 抓取必须**自定义 User-Agent**：默认 python urllib UA 被 Cloudflare 判 Error 1010 返回 403，极易把「UA 被拦」误读成「凭据无权」。

客户端 UI 的计数只用于交叉核对，绝不作为权限判据。

## Verification

用同一 token 请求兄弟路径后，返回 JSON 的条目数等于该服务公开公告的全量数（本例 207）；且客户端显示数 = 全量数 − 被标记过滤数（56 = 207 − 151）两个等式同时成立，即证明档位由路径决定、原先「权限不足」为误判。
