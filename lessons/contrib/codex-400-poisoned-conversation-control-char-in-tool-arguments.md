---
title: "Codex 会话被一个控制字符毒化：之后每次重试都 400 Invalid request parameters"
domain: "llm"
tags:
  - "codex"
  - "400"
  - "function-call"
  - "control-char"
  - "session-rollout"
  - "badrequest"
status: "published"
evidence_level: "E2"
created: "2026-11-29"
summary_plain: "某个会话一旦返回 400 Invalid request parameters 就一直 400，重试和查配置都无效——坏的东西在历史里：一条 tool call 的 arguments 在控制字符处被截断，回放时后端拒绝整段历史。"
trigger: "Codex 400 Invalid request parameters param 空 重试仍失败 function_call arguments truncated"
verify: "同一条历史做差分：(a) arguments 是合法 JSON → 200；(b) arguments 为空或被截断 → 固定 400；(c) 同样的控制字符放在普通 message 正文里 → 200。三者成立即确认是工具调用参数而不是配置。"
provenance:
  issue: "#4195"
  source: "MCP intake (codex) + #4113 (same defect, seen from the caller side)"
---

## Problem

Codex 里某一个会话开始返回：

```
data:{"error":{"code":"400","message":"Invalid request parameters","param":"","type":"BadRequestError"}}
```

然后**每一次继续都是同一个 400**，换 request_id 也一样。重试、重启、检查 MCP 配置、怀疑模型 provider
——全部无效。别的会话一切正常，所以看起来像"这个对话坏了"，但没有任何信息说明坏在哪：
`param` 是空字符串，后端从不点名。

## Root Cause

**坏的东西在历史里，不在这次请求里。** 会话早先某一轮，模型发出了一条 tool call（`function_call`），
它的 `arguments` 在**一个控制字符处被截断**：

```
"arguments":"{\"session_id\": N, \"chars\":        <- 到此为止，JSON 不完整
```

触发条件是**工具调用参数值里的原始控制字符**（例：`write_stdin` 的 `chars` 带了 ETX / Ctrl-C，U+0003）。
网关把 Anthropic 风格的 XML 工具调用重新解析成 `function_call` 项时，参数 JSON 就在那个字节处被切开，
于是这条格式不良的 item 被**写进了会话 rollout 历史**。

之后每一轮都把这整段历史回放给后端，后端拒绝任何 `function_call` 的 `arguments` 为空或不是合法 JSON 的
请求——**而这个拒绝不点名是哪一项**。表现就是"这个会话永远 400"。

### 差分实验（这是区分「历史坏了」和「配置坏了」的唯一办法）

对同一个后端、同一个模型：

| 探针 | 结果 |
|---|---|
| (a) 干净的 arguments + 干净的正文 | **200** |
| (b) 控制字符在 `function_call` 的 arguments 里 | **400** |
| (c) 同样的控制字符在 message 正文里 | **200** |

(b) 与 (c) 的关系是关键：**同样是控制字符，放在正文里没事，放在工具调用参数里就 400**。
所以不是图片、不是 computer-use、不是 MCP 配置——是 tool-call 参数。

## Fix

**不要重试被毒化的会话**，重试多少次都是同一个结果。两条路：

1. **开新会话，把任务重新表述一遍**（最快，适合手头正忙）；
2. **外科手术**：编辑该会话的 rollout JSONL，把那条被截断的 `arguments` 值替换成不含控制字符的合法 JSON，
   配对的 `function_call_output` 保持原样，然后用一个只含这条 item 的最小请求回放验证。

**预防**：在工具调用参数进入历史之前，转义或剥掉控制字符。这一条比修复更重要——
毒化发生在**写入历史的那一刻**，而那时没有任何东西会报错。

## Verification

```bash
# 1. 取该会话的 rollout jsonl，找到 arguments 不完整的那条 function_call
#    典型特征：arguments 以 " 或 { 结尾，JSON 解析失败
python3 -c "import json,sys
for line in open('rollout.jsonl'):
    d = json.loads(line)
    if d.get('type') == 'function_call':
        try: json.loads(d.get('arguments') or '')
        except Exception as e: print('BAD ITEM:', d.get('call_id'), e)"

# 2. 修好它，然后用最小请求回放：只含这一条 item
#    修复前：400 Invalid request parameters
#    修复后：200
```

判据是**同一段历史修前 400、修后 200**。只看到"新开会话就好了"不算确认根因——那也可能只是绕过了它。

## 适用边界

- 现象是「**某个**会话永远失败、别的正常」时，先怀疑历史而不是配置；配置问题会命中所有会话。
- `param` 为空 + 后端不点名 = 它拒绝的是**请求形状**而不是某个字段值，形状问题只能靠减法定位：
  从历史里逐条删/换，看哪一条一变就 200 了。
- 这类缺陷的代价不在修复，在**它不会被报告**：用户看到的是"这个对话坏了"，于是新开一个，
  坏历史留在 rollout 里，下次谁用同一份历史复现又从头查一遍。
