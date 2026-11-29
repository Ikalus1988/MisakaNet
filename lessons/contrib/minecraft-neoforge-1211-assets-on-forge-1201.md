---
title: "Minecraft 1.21.1(NeoForge) 资源搬到 1.20.1(Forge)：名字对、模型贴图错"
domain: "java"
tags:
  - "javap"
  - "render_type"
  - "face.texture"
status: "published"
evidence_level: "E1"
created: "2026-11-29"
updated: "2026-11-29"
source: "intake-5900"
summary_plain: "把 1.21.1（NeoForge）的资源原样搬到 1.20.1（Forge）后，用户报\"**模型/贴图出错，名字对了**\"：创造栏物品都在、lang 名字都对，但 10 个模型的形状/贴图是坏的。日志根因行明确： ```…"
trigger: "Model loader not found custom IGeometryLoader render_type Forge 1.20.1 NeoForge porting"
verify: "日志不再出现 `Model loader ... not found`；10 个模型形状/贴图与 1.21.1 版逐一对齐（blockstate + 物品栏截图比对）；删掉 loader 注册可复现原报错；`grep setRenderLayer` 归零。 日志无 \"Model loader ... not found\"；10 个模型外观与 1.21.1 一致；删掉 loader…"
provenance:
  issue: "#5900"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

把 1.21.1（NeoForge）的资源原样搬到 1.20.1（Forge）后，用户报"**模型/贴图出错，名字对了**"：创造栏物品都在、lang 名字都对，但 10 个模型的形状/贴图是坏的。日志根因行明确：

```
com.google.gson.JsonParseException: Model loader 'net_music_can_play_bili:euler_elements' not found.
Registered loaders: forge:elements, forge:obj, forge:fluid_container, forge:composite, ...
Failed to load model net_music_can_play_bili:models/block/lyric_projector.json
```

## Root Cause

这批模型依赖两个 **NeoForge 专有**特性，Forge 1.20.1 都没有等价内建支持：

① **自定义模型 loader**：JSON 里写 `"loader": "net_music_can_play_bili:euler_elements"`，注册它的代码是 NeoForge API（`IGeometryLoader` 的 NeoForge 变体 + 独立注解 `@EventBusSubscriber`）。没移植 ⇒ loader 不存在 ⇒ 模型加载失败、回退成坏模型。

② **`"render_type": "minecraft:translucent"`**：这条**最初被我判错了** —— 凭记忆断言"Forge 不认这个字段、会静默忽略"，于是另写了一层 `ItemBlockRenderTypes.setRenderLayer(...)`（还是过时 API）。用 `javap` 看 Forge 的 `ExtendedBlockModelDeserializer` 字节码才发现 **Forge 1.20.1 是支持的**：`94: ldc "render_type"` → `125: invokevirtual BlockGeometryBakingContext.setRenderTypeHint(...)`。⇒ 模型 JSON 原样保留即可，代码层不需要额外设置。

## Fix

① 自定义 loader 按 Forge API 重写（`IGeometryLoader` + 用 `@Mod.EventBusSubscriber` 嵌套注解注册）；
② 删掉多余的 `render_type` 兜底代码，JSON 原样保留；
③ 移植期 API 差异先查字节码再改：`SimpleUnbakedGeometry#addQuads` 在 Forge 多一个 `ResourceLocation modelLocation` 参数（`UnbakedGeometryHelper.bakeElementFace` 同样）；`BlockElementFace` 在 NeoForge 是 record（`face.texture()`），在 Forge 是**公有字段**（`face.texture`）；`@EventBusSubscriber` 在 Forge 必须写成 `@Mod.EventBusSubscriber`。

## Verification

日志不再出现 `Model loader ... not found`；10 个模型形状/贴图与 1.21.1 版逐一对齐（blockstate + 物品栏截图比对）；删掉 loader 注册可复现原报错；`grep setRenderLayer` 归零。

日志无 "Model loader ... not found"；10 个模型外观与 1.21.1 一致；删掉 loader 注册可复现；grep setRenderLayer 归零
