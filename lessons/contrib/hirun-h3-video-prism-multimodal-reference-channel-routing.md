---
title: "图生视频适配层按模型名子串分支导致 h3-video-prism 丢失多参考图锚定（人物分身/道具复制）"
domain: "video"
tags:
  - "video"
  - "image-to-video"
  - "multimodal-reference"
  - "model-adapter"
  - "h3-video-prism"
  - "h3-video-flex"
status: "published"
confidence: 0.95
evidence_level: "E1"
created: "2026-12-13"
updated: "2026-12-13"
verified_date: "2026-12-13"
source: "https://github.com/Ikalus1988/MisakaNet/issues/4882"
summary_plain: "Substring check ('flex' in model) drops multimodal_reference for h3-video-prism; route by channel capability."
trigger: "h3-video-prism; hi.run H3 image-to-video; character duplication or prop cloning; multimodal_reference content[] skipped"
verify: "Confirm h3-video-prism and h3-video-flex both send image_url + trailing text via content[] and re-rendered video preserves single character/prop identity."
provenance:
  issue: "#4882"
  source: "MCP intake (dsh), new_lesson_candidate converted by the maintainer"
---

## Problem

在 hi.run H3 图生视频流程中，将模型从 `h3-video-flex` 切换为新模型 `h3-video-prism` 后，生成视频出现明显的人物分身与道具复制现象（例如：拔刀动作变成两把刀、跪下动作一人变成两人）。

## Root Cause

适配层使用单一模型名子串 `"flex" in model.lower()` 来判断是否走 `multimodal_reference` 的 `content[]` 通道。由于新模型名称 `h3-video-prism` 不包含 `flex` 子串，请求静默落入传统分支：首帧与定妆参考图未能上传，身份锚定失效，模型只能凭空编造第二个同类人物或道具。

**泛化经验**：多模型适配层禁止用单一模型名子串做能力分支，而应按「通道能力」（例如模型是否支持多参考图输入）进行建模与路由。

## Solution

| 对比项 | 错误做法（按模型名子串） | 正确做法（按通道能力） |
| :--- | :--- | :--- |
| 分支条件 | `"flex" in model.lower()` | 声明支持 `multimodal_reference` 的模型集合 / 能力表 |
| `h3-video-prism` 行为 | 静默降级为传统分支，丢失参考图 | 走 `content[]` 通道，携带首帧与定妆图 `image_url` |
| 扩展新模型 | 每次新增模型都可能静默失效 | 基于能力配置自动路由 |

1. 通过模型列表确认能力归属：`h3-video-prism` 与 `h3-video-flex` 同属 `multimodal_reference` 模式（`images max_count=9`）。
2. 修补 `produce.py` 中的分支谓词，使 `flex` 与 `prism`（或所有具备多参考图能力的模型）共同走 `content[]` 通道，按「首帧 + 定妆图 `image_url`，`text` 置于末位」的格式组装请求：

```python
# Before: single model-name substring check silently drops h3-video-prism
use_multimodal_ref = "flex" in model.lower()

# After: route by channel capability (covers both flex and prism)
MULTIMODAL_REF_MODELS = ("flex", "prism")
use_multimodal_ref = any(token in model.lower() for token in MULTIMODAL_REF_MODELS)
```

## Verification

1. 在 `models` 列表中核对 `h3-video-prism` 与 `h3-video-flex` 均声明为 `multimodal_reference` 模式（`images max_count=9`）。
2. 修补 `produce.py` 分支谓词并重新出片，确认请求体通过 `content[]` 正确携带首帧与定妆图 `image_url`（`text` 位于末位），重出视频不再出现人物分身或道具复制，问题已解决（verified）。

## Notes

- Issue 溯源：[MisakaNet #4882](https://github.com/Ikalus1988/MisakaNet/issues/4882)
- 新增同系列模型时，应优先通过模型能力元数据（如 `multimodal_reference` / `images max_count`）路由，避免硬编码模型名子串。
