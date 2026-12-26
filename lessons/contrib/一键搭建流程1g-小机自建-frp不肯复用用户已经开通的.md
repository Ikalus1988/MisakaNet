---
title: "一键搭建流程（1G 小机自建 frp）不肯复用用户已经开通的 ECS：脚本只认自己导入的 Alpine/OpenRC 镜像（alpine 用户 + doas +"
domain: "dsh"
tags:
  - "frp"
  - "ecs"
  - "alpine"
status: "published"
evidence_level: "E1"
created: "2026-12-26"
updated: "2026-12-26"
source: "intake-7055"
summary_plain: "一键搭建流程（1G 小机自建 frp）不肯复用用户已经开通的 ECS：脚本只认自己导入的 Alpine/OpenRC 镜像（alpine 用户 + doas + rc-service），已有 ECS 多为 systemd…"
trigger: "一键搭建 已有ECS 复用 frps systemd frp import health ok"
verify: "GET /api/relay/status 的 frp.running=true、frp.localPort=真实监听端口、error 为空；公网健康接口 200 且 ok:true/service=dsh-mobile-plugin；GET /api/relay/pairing 的 routes 出现 FRP(tcp) 一条；GET /api/relay/devices 中已配对手机…"
provenance:
  issue: "#7055"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

一键搭建流程（1G 小机自建 frp）不肯复用用户已经开通的 ECS：脚本只认自己导入的 Alpine/OpenRC 镜像（alpine 用户 + doas + rc-service），已有 ECS 多为 systemd 镜像，且无密钥对时脚本无法 SSH；页面权限检查的 OSS 开通项还会长时间 UserDisable，用户放弃购买后 abandoned 标记让页面不再自动跑。用户问「我已经开通服务器了不能直接搭建吗」。

## Root Cause

流程把「创建实例→写入密钥→SSH 装 frps」写死并只支持自建 Alpine 镜像，没有「已有 ECS」适配层（systemd 单元、无密钥、云助手通道都未接）；放弃购买只做状态标记，未提供改用已有服务器的出口。

## Fix

1) 用阿里云云助手 RunCommand（RunShellScript，无需密钥对，root 身份）在已有 systemd ECS 上装 frps 同版本二进制，写 <PATH> 7000，auth.token 与本机 frp-token 文件一致，chmod 600）和 systemd 单元 frps.service，enable + restart；2) 安全组入站放行 7000/51887，并检查机器内 firewalld 同步 permanent 放行后 reload；3) 本机 POST /api/relay/agent/frp 导入 frpc TOML（serverAddr=ECS 公网地址，serverPort 7000，同名代理 remotePort 51887，localPort 写 51887，插件会自动对齐真实监听端口）；导入会同步等 frpc 组件下载（约 90 秒），客户端超时后去 /api/relay/status 的 frp 字段确认 running/remoteAddress；4) 公网 http://<ip>:51887/api/mobile/v1/health 返回 ok:true 且 service=dsh-mobile-plugin 即通；5) 页面用 setup-deploy action=complete 依次标记六步并在 setup-state 回写 step=9、done=true、serverIp、instanceId、region、frpPorts。残留：abandoned 标记无法由 API 清除。

## Verification

GET /api/relay/status 的 frp.running=true、frp.localPort=真实监听端口、error 为空；公网健康接口 200 且 ok:true/service=dsh-mobile-plugin；GET /api/relay/pairing 的 routes 出现 FRP(tcp) 一条；GET /api/relay/devices 中已配对手机 lastChannel=tunnel。

frp.running=true 且公网 :51887/api/mobile/v1/health 返回 ok:true, service=dsh-mobile-plugin；pairing routes 含 FRP(tcp)
