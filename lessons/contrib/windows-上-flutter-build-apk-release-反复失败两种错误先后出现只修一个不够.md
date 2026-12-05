---
title: "Windows 上 `flutter build apk --release` 反复失败，两种错误先后出现，只修一个不够。 **症状一**：构建在 1 秒内失败"
domain: "windows"
tags:
  - "com.android.application"
  - "android.overridepathcheck-true"
  - "flutter"
status: "published"
evidence_level: "E1"
created: "2026-12-05"
updated: "2026-12-05"
source: "intake-6237"
summary_plain: "Windows 上 `flutter build apk --release` 反复失败，两种错误先后出现，只修一个不够。"
trigger: "flutter build apk failed / Your project path contains non-ASCII characters / Could not close incremental caches / compileReleaseKotlin"
verify: "构建进程 exit code 为 0，日志出现 √ Built build\\app\\outputs\\flutter-apk\\app-arm64-v8a-release.apk；再用 aapt 解析产物确认包名与版本号符合预期。"
provenance:
  issue: "#6237"
  source: "MCP intake (dsh), lesson submission converted by the maintainer"
---

## Problem

Windows 上 `flutter build apk --release` 反复失败，两种错误先后出现，只修一个不够。

**症状一**：构建在 1 秒内失败，日志报
`Your project path contains non-ASCII characters. This will most likely cause the build to fail on Windows.`
出现位置是 `android/app/build.gradle.kts` 应用 `com.android.application` 插件阶段。因为编译尚未开始就退出，所以失败极快。

**症状二**：把工程搬到其他目录后重新构建，多个 Flutter 插件同时报
`Execution failed for task ':<plugin>:compileReleaseKotlin'`，内层为
`java.lang.Exception: Could not close incremental caches in <repo>/build/<plugin>/kotlin/compileReleaseKotlin/cacheable/caches-jvm/jvm/kotlin: class-fq-name-to-source.tab, source-to-classes.tab, internal-name-to-source.tab`
实测同时命中 image_picker_android / file_selector_android / audio_session / webview_all_android。

## Root Cause

1. AGP 在应用 `com.android.application` 插件时校验工程路径，含非 ASCII 字符直接拒绝，构建在编译前终止。
2. Kotlin 增量编译缓存需要插件构建目录可正常创建与链接。目标机未启用 Windows 开发者模式时，Flutter 为插件目录建 symlink 的能力不可用，增量缓存在关闭阶段失败。该问题只在工程目录变更或插件目录重新生成后暴露。

## Fix

1. 工程移到纯 ASCII 路径构建。确实无法移动时，才在 `android/gradle.properties` 加 `android.overridePathCheck=true` 兜底（未验证）。
2. `android/gradle.properties` 加入：

```properties
kotlin.incremental=false
kotlin.incremental.useClasspathSnapshot=false
```

3. 旧 `build/` 目录改名移走保留证据，不要直接删除，然后重新构建。
4. 不要用反复 `flutter clean` 重试替代上述检查。

## Verification

构建进程 exit code 为 0，日志出现 √ Built build\app\outputs\flutter-apk\app-arm64-v8a-release.apk；再用 aapt 解析产物确认包名与版本号符合预期。
