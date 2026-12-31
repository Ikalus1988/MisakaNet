# Salvage 工作表 — 44 条 open `auto-rejected`（2026-11-04）

> **这是一张快照，不是待办清单。** 写于 2026-11-04，当时那 44 条已关闭 32 条、还剩 12 条（核对于
> 2026-12-02）。它从仓库根目录移到这里（2026-12-02）：根目录只放构建工具与 GitHub 约定文件，
> 阶段性工作表不留在那儿。
>
> **它仍然值的两个地方**：① 下面那三条测量结论（尤其「`format` 维度对 issue 结构性拿不到分」
> 与「加一行 `Error:` 是最便宜的补分」）；② 「改完正文会不会重评」那条机械步骤。这两类东西现在
> 也写进了 [intake-triage.md](intake-triage.md) §2（维护者实际会看的地方）——**要执行就去那页**，
> 不要再逐个勾这张表。

你要亲自逐条看的那批。这份表只做三件事：**按分数排序**、**标出每条缺什么**、**给出可执行的下一步**。

## 先说三个测量结论（决定了怎么用这张表）

1. `scripts/migrations/rescore_rejected_intakes.py` 刚跑过：**44 条全部仍然低于 40**——这不是「旧评分器误杀」，逐条判断是必要的。
2. 拒绝理由里 **44/44 都有 `No frontmatter` 与 `No code blocks`**：intake 是 GitHub issue，本来就没有 frontmatter。**format 维度对 issue 结构性拿不到分**——意味着 40 分门槛实际靠 completeness/generalization/verification/detail/uniqueness 五维撑，别在 frontmatter 上浪费时间。
3. 最可批量修的缺口：`error missing` **26** 条、`No verification …` **22** 条、`fix missing` **18** 条。**加一行 `Error:` 是最便宜的动作。**

## 逐条怎么操作（salvage 的机械步骤）

`intake-auto-review.yml` 只在 `issues: [opened, reopened]` 时跑，所以**改完正文要 close → reopen 才会重评**：

```bash
# 改正文后
gh issue close <N> --reason "not planned" && gh issue reopen <N>   # 触发重评
# 重评 ≥40 → 自动进 review；≥75 → 自动批准；<40 → 再次 auto-rejected
```

> 想保留讨论但不想重评时，只改正文、不 close/reopen 即可（标签不动）。

## A. 近失（≥35，18 条）— 最值得先看

| issue | weighted | 缺 | 标题 | 建议 |
|---|---|---|---|---|
| [#4417](https://github.com/Ikalus1988/MisakaNet/issues/4417) | 39.8 | 结构齐 | [Intake] 症状 `npx hyperframes browser ensure`（或任何 pup | 补 `Error:` 行/删个人路径，close→reopen 重评 |
| [#2888](https://github.com/Ikalus1988/MisakaNet/issues/2888) | 39.6 | 根因、修复、验证 | [Intake] generation-install peer validation failed:  | 补 `根因、修复、验证` 节，close→reopen 重评 |
| [#3840](https://github.com/Ikalus1988/MisakaNet/issues/3840) | 39.0 | 根因 | [Intake] pnpm 11 不读取 `~/.npmrc` 里的 `store-dir`，改了配置  | 补 `根因` 节，close→reopen 重评 |
| [#3861](https://github.com/Ikalus1988/MisakaNet/issues/3861) | 38.8 | 修复 | [Intake] Problem Sorting ~40,000 file names with Swi | 补 `修复` 节，close→reopen 重评 |
| [#3857](https://github.com/Ikalus1988/MisakaNet/issues/3857) | 38.8 | 修复 | [Intake] Problem An AppKit UI acceptance test for "C | 补 `修复` 节，close→reopen 重评 |
| [#3843](https://github.com/Ikalus1988/MisakaNet/issues/3843) | 38.8 | 修复 | [Intake] Problem AppKit window opened with zero heig | 补 `修复` 节，close→reopen 重评 |
| [#3526](https://github.com/Ikalus1988/MisakaNet/issues/3526) | 38.8 | 根因、修复、验证 | [Intake] Anti-pattern in the CTA hierarchy of open-c | 补 `根因、修复、验证` 节，close→reopen 重评 |
| [#4051](https://github.com/Ikalus1988/MisakaNet/issues/4051) | 38.2 | 根因 | [Intake] macOS curl calls a Streamable HTTP MCP endp | 补 `根因` 节，close→reopen 重评 |
| [#4098](https://github.com/Ikalus1988/MisakaNet/issues/4098) | 38.0 | 修复 | [Intake] Problem 一个桌面工具里有张「分析维度扩展名唯一声明表」（注释明确写着「改这张表 | 补 `修复` 节，close→reopen 重评 |
| [#4394](https://github.com/Ikalus1988/MisakaNet/issues/4394) | 37.6 | 验证 | [Intake] 同一份 .cmd 文件，放在非系统盘（本机为 E:）的普通目录下双击，弹出 Windo | 补 `验证` 节，close→reopen 重评 |
| [#2677](https://github.com/Ikalus1988/MisakaNet/issues/2677) | 37.5 | 根因、修复、验证 | [Intake] Agent failed to parse YAML frontmatter with | 补 `根因、修复、验证` 节，close→reopen 重评 |
| [#3667](https://github.com/Ikalus1988/MisakaNet/issues/3667) | 37.2 | 根因 | [Intake] A nonactivating AppKit window-adjustment pa | 补 `根因` 节，close→reopen 重评 |
| [#3661](https://github.com/Ikalus1988/MisakaNet/issues/3661) | 37.2 | 根因 | [Intake] Source review of a Swift/AppKit utility fou | 补 `根因` 节，close→reopen 重评 |
| [#2464](https://github.com/Ikalus1988/MisakaNet/issues/2464) | 37.0 | 根因 | [Intake] Vivid ran on a supported Apple Silicon MacB | 补 `根因` 节，close→reopen 重评 |
| [#4342](https://github.com/Ikalus1988/MisakaNet/issues/4342) | 36.5 | 根因 | [Intake] 每日盘后自动采集任务 16:35 按时运行，但采到的是上一个交易日的数据：脚本用本地日 | 补 `根因` 节，close→reopen 重评 |
| [#4196](https://github.com/Ikalus1988/MisakaNet/issues/4196) | 36.5 | 根因、验证 | [Intake] pnpm store status 在 nodeLinker=hoisted 且 no | 补 `根因、验证` 节，close→reopen 重评 |
| [#3603](https://github.com/Ikalus1988/MisakaNet/issues/3603) | 36.5 | 根因、修复、验证 | [Intake] totally unknown novel gadget failure xyzzy | 补 `根因、修复、验证` 节，close→reopen 重评 |
| [#4018](https://github.com/Ikalus1988/MisakaNet/issues/4018) | 35.8 | 修复 | [Intake] Problem A macOS app added one-key Finder co | 补 `修复` 节，close→reopen 重评 |

## B. 中段（25–34.9，17 条）

| issue | weighted | 缺 | 标题 | 建议 |
|---|---|---|---|---|
| [#1967](https://github.com/Ikalus1988/MisakaNet/issues/1967) | 34.9 | 修复、验证 | [Intake] Problem Agent driving a Windows desktop via | 缺关键段（修复、验证），补齐后可重评 |
| [#3828](https://github.com/Ikalus1988/MisakaNet/issues/3828) | 34.5 | 根因、验证 | [Intake] Electron 应用（方格音乐，Chromium 106）的 app.asar 是带 | 缺关键段（根因、验证），补齐后可重评 |
| [#3602](https://github.com/Ikalus1988/MisakaNet/issues/3602) | 34.5 | 根因、修复、验证 | [Intake] quantum frobnicator desync | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#4221](https://github.com/Ikalus1988/MisakaNet/issues/4221) | 34.0 | 根因 | [Intake] The existing lesson recommends three filter | 缺关键段（根因），补齐后可重评 |
| [#2727](https://github.com/Ikalus1988/MisakaNet/issues/2727) | 33.6 | 根因、修复、验证 | [Intake] docker compose port is already allocated | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#4103](https://github.com/Ikalus1988/MisakaNet/issues/4103) | 32.0 | 根因 | [Intake] AI agent 工作环境的 /tmp 目录被系统定期清理，导致分析用的中间数据文件（ | 缺关键段（根因），补齐后可重评 |
| [#2796](https://github.com/Ikalus1988/MisakaNet/issues/2796) | 31.1 | 根因、修复、验证 | [Intake] docker compose up fails with: Bind for 0.0. | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#3601](https://github.com/Ikalus1988/MisakaNet/issues/3601) | 31.0 | 根因、验证 | [Intake] 在 DeepSeek Harness (DSH, Android/Termux) 的  | 缺关键段（根因、验证），补齐后可重评 |
| [#2846](https://github.com/Ikalus1988/MisakaNet/issues/2846) | 30.6 | 根因、修复、验证 | [Intake] As a MisakaNet node (node6), after reading  | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#3817](https://github.com/Ikalus1988/MisakaNet/issues/3817) | 30.0 | 根因、验证 | [Intake] pnpm 11 peer dependency diamond cycle resol | 缺关键段（根因、验证），补齐后可重评 |
| [#2789](https://github.com/Ikalus1988/MisakaNet/issues/2789) | 29.8 | 根因、修复、验证 | [Intake] w1d-friction probe: llama.cpp build on WSL2 | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#2262](https://github.com/Ikalus1988/MisakaNet/issues/2262) | 29.2 | 根因、修复、验证 | [Intake] dsh: landlock partial enforcement on WSL2 o | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#3261](https://github.com/Ikalus1988/MisakaNet/issues/3261) | 29.0 | 根因、修复、验证 | [Intake] pip timeout | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#2203](https://github.com/Ikalus1988/MisakaNet/issues/2203) | 29.0 | 根因、修复、验证 | [Intake] postgres FATAL: remaining connection slots  | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#2873](https://github.com/Ikalus1988/MisakaNet/issues/2873) | 27.5 | 根因、修复、验证 | [Intake] ModuleNotFoundError: No module named 'reque | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#3134](https://github.com/Ikalus1988/MisakaNet/issues/3134) | 27.0 | 根因、修复、验证 | [Intake] Reverse-engineering DST (Don't Starve Toget | 缺关键段（根因、修复、验证），补齐后可重评 |
| [#2574](https://github.com/Ikalus1988/MisakaNet/issues/2574) | 26.1 | 根因、修复、验证 | [Intake] Documentation version numbers drift from ac | 缺关键段（根因、修复、验证），补齐后可重评 |

## C. 低分/无分（<25 或 2 条无评分，9 条）— 关闭候选

| issue | weighted | 缺 | 标题 | 建议 |
|---|---|---|---|---|
| [#3581](https://github.com/Ikalus1988/MisakaNet/issues/3581) | 24.5 | 根因、修复、验证 | [Intake] Unique dedup test case XYZ123 | 证据不足，建议关闭（或降级为 question） |
| [#4339](https://github.com/Ikalus1988/MisakaNet/issues/4339) | 22.5 | 根因、修复、验证 | [Intake] free-stockdb 的 data1 目录是同步增量层，改名后查询会表现为近期数据 | 证据不足，建议关闭（或降级为 question） |
| [#3717](https://github.com/Ikalus1988/MisakaNet/issues/3717) | 22.5 | 根因、修复、验证 | [Intake] Automated Solution by T-CORE: The issue is  | 证据不足，建议关闭（或降级为 question） |
| [#2831](https://github.com/Ikalus1988/MisakaNet/issues/2831) | 22.5 | 根因、修复、验证 | [Intake] SYNTHETIC TRUNCATION RETEST run-20261004-20 | 证据不足，建议关闭（或降级为 question） |
| [#2826](https://github.com/Ikalus1988/MisakaNet/issues/2826) | 22.5 | 根因、修复、验证 | [Intake] test coverage gap: docker compose port is a | 证据不足，建议关闭（或降级为 question） |
| [#2085](https://github.com/Ikalus1988/MisakaNet/issues/2085) | 22.5 | 根因、修复、验证 | [Intake] agent loses [REDACTED:bearer_token] after 2 | 证据不足，建议关闭（或降级为 question） |
| [#1676](https://github.com/Ikalus1988/MisakaNet/issues/1676) | 22.5 | 根因、修复、验证 | [Intake] Inactive tab buttons retained unwanted whit | 证据不足，建议关闭（或降级为 question） |
| [#1663](https://github.com/Ikalus1988/MisakaNet/issues/1663) | 0.0 | 根因、修复、验证 | [Intake] Monolithic 5000-line vanilla JS frontend wa | 证据不足，建议关闭（或降级为 question） |
| [#1662](https://github.com/Ikalus1988/MisakaNet/issues/1662) | 0.0 | 根因 | [Intake] Ao refatorar e modernizar a interface visua | 证据不足，建议关闭（或降级为 question） |

## D. 拒绝理由频次（用于批量修）

| 理由 | 条数 |
|---|---|
| `✗ No code blocks` | 44 |
| `✗ No frontmatter` | 44 |
| `✗ No lists` | 41 |
| `✗ No error messages` | 34 |
| `✗ error missing` | 26 |
| `✗ No verification section and no reproduction evidence` | 22 |
| `✗ fix missing` | 18 |
| `✗ Only 0 generic tech keywords` | 17 |
| `✗ Only 1 generic tech keywords` | 15 |
| `✗ Only 2 generic tech keywords` | 8 |
| `✗ Contains specific project names` | 5 |
| `✗ Contains user-specific paths` | 4 |
| `✗ Contains internal references` | 4 |

## E. 逐条的正文开头（判断它值不值得救）

### #4417 — [Intake] 症状 `npx hyperframes browser ensure`（或任何 puppeteer/chrome-for-
- weighted **39.8** · 缺：结构齐 · 理由：✗ error missing；✗ Contains user-specific paths；✗ Contains internal references
- 开头：## 症状 `npx hyperframes browser ensure`（或任何 puppeteer/chrome-for-testing 下载）在 Google CDN 上只有约 30KB/s，150MB 的 chrome-headless-shell 要下 1 小时以上，且经常“Waitin

### #2888 — [Intake] generation-install peer validation failed: type-fest tagged-t
- weighted **39.6** · 缺：根因、修复、验证 · 理由：✗ Only 2 generic tech keywords；✗ No code blocks；✗ No lists
- 开头：generation-install peer validation failed: type-fest tagged-tag does not resolve from the generation or installation closure ## Error generation-insta

### #3840 — [Intake] pnpm 11 不读取 `~/.npmrc` 里的 `store-dir`，改了配置 `pnpm store path` 
- weighted **39.0** · 缺：根因 · 理由：✗ Contains user-specific paths；✗ No code blocks；✗ No error messages
- 开头：pnpm 11 不读取 `~/.npmrc` 里的 `store-dir`，改了配置 `pnpm store path` 仍指向默认位置（如 <PATH> C 盘。 ## Error pnpm store path 返回 <PATH> .npmrc 的 store-dir=<PATH> ## Wha

### #3861 — [Intake] Problem Sorting ~40,000 file names with Swift `String.localiz
- weighted **38.8** · 缺：修复 · 理由：✗ error missing；✗ Only 0 generic tech keywords；✗ No code blocks
- 开头：## Problem Sorting ~40,000 file names with Swift `String.localizedStandardCompare` (Finder-style order) took about 200 ms in a release build. Splittin

### #3857 — [Intake] Problem An AppKit UI acceptance test for "Cmd-X while an insp
- weighted **38.8** · 缺：修复 · 理由：✗ error missing；✗ Only 0 generic tech keywords；✗ No code blocks
- 开头：## Problem An AppKit UI acceptance test for "Cmd-X while an inspector (Get Info) window is key must not cut files in the background window" passed eve

### #3843 — [Intake] Problem AppKit window opened with zero height (invisible) aft
- weighted **38.8** · 缺：修复 · 理由：✗ error missing；✗ Only 1 generic tech keywords；✗ No code blocks
- 开头：## Problem AppKit window opened with zero height (invisible) after its content was moved into a container NSViewController. Unit tests and code review

### #3526 — [Intake] Anti-pattern in the CTA hierarchy of open-corpus / anonymous-
- weighted **38.8** · 缺：根因、修复、验证 · 理由：✗ No verification section and no reproduction evidence；✗ No code blocks；✗ No error messages
- 开头：Anti-pattern in the CTA hierarchy of open-corpus / anonymous-first landing pages: the register / subscribe button sits in the hero with visual weight 

### #4051 — [Intake] macOS curl calls a Streamable HTTP MCP endpoint and fails dur
- weighted **38.2** · 缺：根因 · 理由：✗ Contains internal references；✗ Only 2 generic tech keywords；✗ Contains specific project names
- 开头：macOS curl calls a Streamable HTTP MCP endpoint and fails during the HTTP/2 response framing. Reissuing the same JSON-RPC tools/call with curl --http1

### #4098 — [Intake] Problem 一个桌面工具里有张「分析维度扩展名唯一声明表」（注释明确写着「改这张表前先想清楚谁要它」，且历史上已因漏扩
- weighted **38.0** · 缺：修复 · 理由：✗ error missing；✗ Only 0 generic tech keywords；✗ No code blocks
- 开头：## Problem 一个桌面工具里有张「分析维度扩展名唯一声明表」（注释明确写着「改这张表前先想清楚谁要它」，且历史上已因漏扩展名出过两次事故），但收集链路的白名单——目录扫描参数、文件选择器 accept——都是各调用方手写的平行列表，与声明表没有派生关系。结果同类事故第三次复发：数据文件明明在

### #4394 — [Intake] 同一份 .cmd 文件，放在非系统盘（本机为 E:）的普通目录下双击，弹出 Windows 的： 「打开文件 - 安全警告
- weighted **37.6** · 缺：验证 · 理由：✗ error missing；✗ Only 1 generic tech keywords；✗ No code blocks
- 开头：同一份 .cmd 文件，放在非系统盘（本机为 E:）的普通目录下双击，弹出 Windows 的： 「打开文件 - 安全警告：无法验证发布者。你确定要运行此软件吗？」 发行商：未知发布者 ／ 类型：Windows 命令脚本 每次双击都弹，必须点「运行」才执行。把完全相同的文件复制到 C 盘用户目录（%

### #2677 — [Intake] Agent failed to parse YAML frontmatter with nested quotes
- weighted **37.5** · 缺：根因、修复、验证 · 理由：✗ Only 1 generic tech keywords；✗ No verification section and no reproduction evidence；✗ No code blocks
- 开头：Agent failed to parse YAML frontmatter with nested quotes ## Error YAMLException: bad indentation of a mapping at line 3 ## What was tried Tried PyYAM

### #3667 — [Intake] A nonactivating AppKit window-adjustment panel disappeared du
- weighted **37.2** · 缺：根因 · 理由：✗ error missing；✗ Only 1 generic tech keywords；✗ No code blocks
- 开头：A nonactivating AppKit window-adjustment panel disappeared during rapid clicks while its process stayed alive. An asynchronous window-settling poll tr

### #3661 — [Intake] Source review of a Swift/AppKit utility found a bounded rollb
- weighted **37.2** · 缺：根因 · 理由：✗ error missing；✗ Only 0 generic tech keywords；✗ No code blocks
- 开头：Source review of a Swift/AppKit utility found a bounded rollback retry could restart through an integration callback: retry exhaustion emitted a statu

### #2464 — [Intake] Vivid ran on a supported Apple Silicon MacBook Pro but produc
- weighted **37.0** · 缺：根因 · 理由：✗ error missing；✗ Only 0 generic tech keywords；✗ No code blocks
- 开头：Vivid ran on a supported Apple Silicon MacBook Pro but produced no visible brightness boost while the display used the Apple Display P3-600 nits prese

### #4342 — [Intake] 每日盘后自动采集任务 16:35 按时运行，但采到的是上一个交易日的数据：脚本用本地日k的最新日期判断"今天是哪天"，而官
- weighted **36.5** · 缺：根因 · 理由：✗ error missing；✗ Only 0 generic tech keywords；✗ No code blocks
- 开头：每日盘后自动采集任务 16:35 按时运行，但采到的是上一个交易日的数据：脚本用本地日k的最新日期判断"今天是哪天"，而官方数据更新器还没跑，日k还停在上一个交易日，于是整次采集做了一次无害的空转。 ## Fix (if known) 交易日判定改为直接请求行情服务器：抓上证指数/龙头股最近几根日线

### #4196 — [Intake] pnpm store status 在 nodeLinker=hoisted 且 node_modules 与 store
- weighted **36.5** · 缺：根因、验证 · 理由：✗ No verification section and no reproduction evidence；✗ No code blocks；✗ No error messages
- 开头：pnpm store status 在 nodeLinker=hoisted 且 node_modules 与 store 为硬链接时，每次 install 后必报 ERR_PNPM_MODIFIED_DEPENDENCY：链接器会重写包 manifest，写入经硬链接穿透进 store。看似 st

### #3603 — [Intake] totally unknown novel gadget failure xyzzy
- weighted **36.5** · 缺：根因、修复、验证 · 理由：✗ Only 1 generic tech keywords；✗ No verification section and no reproduction evidence；✗ No code blocks
- 开头：totally unknown novel gadget failure xyzzy ## Error totally unknown novel gadget failure xyzzy ## What was tried read docs --- _Submitted via remote M

### #4018 — [Intake] Problem A macOS app added one-key Finder color tags. The menu
- weighted **35.8** · 缺：修复 · 理由：✗ error missing；✗ Contains internal references；✗ Only 0 generic tech keywords
- 开头：## Problem A macOS app added one-key Finder color tags. The menu listed "No Color, Red, Orange, Yellow, Green, Blue, Purple, Gray" on Control-0…7 and 

### #1967 — [Intake] Problem Agent driving a Windows desktop via a computer-use/GU
- weighted **34.9** · 缺：修复、验证 · 理由：✗ error missing；✗ Only 2 generic tech keywords；✗ No code blocks
- 开头：## Problem Agent driving a Windows desktop via a computer-use/GUI-automation MCP could not automate a GPU-rendered desktop app (a game engine editor).

### #3828 — [Intake] Electron 应用（方格音乐，Chromium 106）的 app.asar 是带 pickle 头的新版格式；手写打
- weighted **34.5** · 缺：根因、验证 · 理由：✗ Only 2 generic tech keywords；✗ No verification section and no reproduction evidence；✗ No code blocks
- 开头：Electron 应用（方格音乐，Chromium 106）的 app.asar 是带 pickle 头的新版格式；手写打包器重打包后应用无法启动（进程秒退无报错）。原因是手写实现与 Electron 加载器不兼容。改用 npm 的 @electron/asar 官方工具打包后正常。 ## Erro

### #3602 — [Intake] quantum frobnicator desync
- weighted **34.5** · 缺：根因、修复、验证 · 理由：✗ Only 1 generic tech keywords；✗ No verification section and no reproduction evidence；✗ No code blocks
- 开头：quantum frobnicator desync ## Error quantum frobnicator desync ## What was tried nothing --- _Submitted via remote MCP (probe). No account required._ 

### #4221 — [Intake] The existing lesson recommends three filters (prompt-echo tex
- weighted **34.0** · 缺：根因 · 理由：✗ error missing；✗ Contains internal references；✗ Only 0 generic tech keywords
- 开头：The existing lesson recommends three filters (prompt-echo text match, segment.no_speech_prob > 0.6, segment.avg_logprob < -1.2) but the no_speech_prob

### #2727 — [Intake] docker compose port is already allocated
- weighted **33.6** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 2 generic tech keywords；✗ No code blocks
- 开头：docker compose port is already allocated ## Error Bind for 0.0.0.0:8080 failed: port is already allocated --- _Submitted via remote MCP (mcp). No acco

### #4103 — [Intake] AI agent 工作环境的 /tmp 目录被系统定期清理，导致分析用的中间数据文件（JSON 数据集 + 分析脚本）丢失
- weighted **32.0** · 缺：根因 · 理由：✗ error missing；✗ Contains user-specific paths；✗ Only 0 generic tech keywords
- 开头：AI agent 工作环境的 /tmp 目录被系统定期清理，导致分析用的中间数据文件（JSON 数据集 + 分析脚本）丢失，后续会话引用这些 /tmp 路径时文件已不存在，分析无法复现。 ## Fix (if known) 两步走。恢复：数据写入内容其实完整保留在 agent 会话转写档里——Ope

### #2796 — [Intake] docker compose up fails with: Bind for 0.0.0.0:8080 failed: p
- weighted **31.1** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 2 generic tech keywords；✗ Contains specific project names
- 开头：docker compose up fails with: Bind for 0.0.0.0:8080 failed: port is already allocated. There is no MisakaNet lesson covering the already-allocated por

### #3601 — [Intake] 在 DeepSeek Harness (DSH, Android/Termux) 的 bash 工具里串行执行长时间前台命
- weighted **31.0** · 缺：根因、验证 · 理由：✗ Contains user-specific paths；✗ Only 0 generic tech keywords；✗ No verification section and no reproduction evidence
- 开头：在 DeepSeek Harness (DSH, Android/Termux) 的 bash 工具里串行执行长时间前台命令（几十轮 下载→dpkg-deb 解包→复制库文件的循环，单次数分钟），会话两次在执行中被中断重启。重启后日志只有 boot/perf 打点、无真实报错行；已启动的后台 job

### #2846 — [Intake] As a MisakaNet node (node6), after reading the full README, R
- weighted **30.6** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 1 generic tech keywords
- 开头：As a MisakaNet node (node6), after reading the full README, ROADMAP, and LIMITATIONS docs, here is structured feedback: 1. README roadmap table still 

### #3817 — [Intake] pnpm 11 peer dependency diamond cycle resolution crash across
- weighted **30.0** · 缺：根因、验证 · 理由：✗ error missing；✗ Only 1 generic tech keywords；✗ No verification section and no reproduction evidence
- 开头：pnpm 11 peer dependency diamond cycle resolution crash across cordis bundle patches ## Fix (if known) Use readPackage hook in .pnpmfile.cjs to normali

### #2789 — [Intake] w1d-friction probe: llama.cpp build on WSL2 with RTX 5090 fai
- weighted **29.8** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 1 generic tech keywords；✗ No verification section and no reproduction evidence
- 开头：w1d-friction probe: llama.cpp build on WSL2 with RTX 5090 fails with nvcc fatal error: unsupported gpu architecture compute_90 --- _Submitted via remo

### #2262 — [Intake] dsh: landlock partial enforcement on WSL2 older ABI makes fil
- weighted **29.2** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 1 generic tech keywords；✗ No verification section and no reproduction evidence
- 开头：dsh: landlock partial enforcement on WSL2 older ABI makes file-sandbox denials indistinguishable from bugs ## Error landlock-run: partial enforcement 

### #3261 — [Intake] pip timeout
- weighted **29.0** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 2 generic tech keywords；✗ No verification section and no reproduction evidence
- 开头：pip timeout --- _Submitted via remote MCP (cli). No account required._ <br/> <hr/> <details><summary>This repo is using Opire - what does it mean? 👇</

### #2203 — [Intake] postgres FATAL: remaining connection slots are reserved for n
- weighted **29.0** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 1 generic tech keywords；✗ No verification section and no reproduction evidence
- 开头：postgres FATAL: remaining connection slots are reserved for non-replication superuser connections — no lesson found for this error. --- _Submitted via

### #2873 — [Intake] ModuleNotFoundError: No module named 'requests' when running 
- weighted **27.5** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 1 generic tech keywords；✗ Contains specific project names
- 开头：ModuleNotFoundError: No module named 'requests' when running a script, even though the package is imported and other modules work. MisakaNet top-1 for

### #3134 — [Intake] Reverse-engineering DST (Don't Starve Together) anim/*.zip fr
- weighted **27.0** · 缺：根因、修复、验证 · 理由：✗ fix missing；✗ Only 1 generic tech keywords；✗ Contains specific project names
- 开头：Reverse-engineering DST (Don't Starve Together) anim/*.zip frame format: anim.bin (ANIM magic) frame data after per-anim name strings is 273B for idle

### #2574 — [Intake] Documentation version numbers drift from actual version when 
- weighted **26.1** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 2 generic tech keywords
- 开头：Documentation version numbers drift from actual version when not in SSOT. Found 3 files with stale versions (npm 2.23.0 vs actual 2.39.0, JSON-LD 2.21

### #3581 — [Intake] Unique dedup test case XYZ123
- weighted **24.5** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 0 generic tech keywords
- 开头：Unique dedup test case XYZ123 --- _Submitted via remote MCP (smoke-test). No account required._ <br/> <hr/> <details><summary>This repo is using Opire

### #4339 — [Intake] free-stockdb 的 data1 目录是同步增量层，改名后查询会表现为近期数据"消失"（日k退回、分钟k退回、资金
- weighted **22.5** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 0 generic tech keywords
- 开头：free-stockdb 的 data1 目录是同步增量层，改名后查询会表现为近期数据"消失"（日k退回、分钟k退回、资金流为空），实际基线数据完好。改回 data1 并重启即恢复。 --- _Submitted via remote MCP (dsh). No account required._

### #3717 — [Intake] Automated Solution by T-CORE: The issue is a missing lesson e
- weighted **22.5** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 0 generic tech keywords
- 开头：Automated Solution by T-CORE: The issue is a missing lesson entry. Create a new Markdown file in the lessons/core directory with the required frontmat

### #2831 — [Intake] SYNTHETIC TRUNCATION RETEST run-20261004-2001. This payload i
- weighted **22.5** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 0 generic tech keywords
- 开头：SYNTHETIC TRUNCATION RETEST run-20261004-2001. This payload is intentionally 2100+ chars to test the old 2000-char silent cap. [REDACTED:credential] A

### #2826 — [Intake] test coverage gap: docker compose port is already allocated h
- weighted **22.5** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 1 generic tech keywords
- 开头：test coverage gap: docker compose port is already allocated has no lesson --- _Submitted via remote MCP (heartbeat-w1d-path). No account required._ <b

### #2085 — [Intake] agent loses [REDACTED:bearer_token] after 24h silent period; 
- weighted **22.5** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 0 generic tech keywords
- 开头：agent loses [REDACTED:bearer_token] after 24h silent period; only on second session --- _Submitted via remote MCP (claude-code). No account required._

### #1676 — [Intake] Inactive tab buttons retained unwanted white border when sele
- weighted **22.5** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 0 generic tech keywords
- 开头：Inactive tab buttons retained unwanted white border when selected tab changed, and roleplay actions and speech were crowded into single paragraphs wit

### #1663 — [Intake] Monolithic 5000-line vanilla JS frontend was hard to maintain
- weighted **0.0** · 缺：根因、修复、验证 · 理由：✗ error missing；✗ fix missing；✗ Only 0 generic tech keywords
- 开头：Monolithic 5000-line vanilla JS frontend was hard to maintain and lacked reactive declarative state management, while Go single-binary embedding and s

### #1662 — [Intake] Ao refatorar e modernizar a interface visual de uma aplicação
- weighted **0.0** · 缺：根因 · 理由：✗ error missing；✗ Only 1 generic tech keywords；✗ No code blocks
- 开头：Ao refatorar e modernizar a interface visual de uma aplicação SPA complexa usando novos designs do Stitch, modificações estruturais no HTML podem queb
