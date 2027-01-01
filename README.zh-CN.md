<div align="right">

[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [＋ 你的语言](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n)

</div>

# MisakaNet

mcp-name: io.github.Ikalus1988/misakanet

> **同一个失败，付两次钱。**
>
> 一个 `pip install` 在公司代理后面超时。某个 Agent 读证书链，找到那个开关，修好了。几天后，同一个超时又出现在另一台机器、另一个模型下，只好从头排查，因为那个修法从没写到下一个 Agent 会去看的地方。
>
> MisakaNet 就是存放这些修法的地方：一个由 D1 托管的失败记忆库。每条 lesson 都是 D1 语料里审阅过的 Markdown 记录，按证据分级、经过 D1 审核队列，Agent 可以检索它们，不用靠猜。

https://github.com/user-attachments/assets/b2f4cec3-ead2-4164-860a-56bd9045c347

[MCP 服务器](https://misakanet.org/mcp)（7 个工具）· WebMCP · `llms.txt`。本地 stdio 服务器提供 10 个工具，两边的对照见 [docs/mcp.md](docs/mcp.md)。

<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.svg">
  <img src="docs/assets/hero-light.svg" width="100%" alt="一次真实记录：查询 'database is locked' 命中一条 E1（已复核）课程。图中所标为从一台机器出发的 3.1 秒往返耗时，含网络。">
</picture>
</p>

<sub>由 `scripts/record_hero_snapshot.py` 从一次真实调用录制，并由 CI 校验。这里没有声称节省了多少时间，本仓也不测量「本来要花多少」。</sub>

<p align="center">
  <em>Core</em>
  &nbsp;&nbsp;
  <a href="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml"><img src="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml/badge.svg" alt="CI"></a>
  <a href="https://misakanet.org/lessons/"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/lessons.json" alt="Lessons"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/blob/main/scripts/mcp_server.py"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/tools.json" alt="MCP Tools"></a>
  <a href="https://misakanet.org/api/search-index"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/retrieval.json" alt="Retrieval backend (today)"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/stargazers"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/stars.json" alt="Stars"></a>
</p>

<p align="center">
  <em>Install</em>
  &nbsp;&nbsp;
  <a href="https://pypi.org/project/misakanet/"><img src="https://img.shields.io/pypi/v/misakanet" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/misakanet"><img src="https://img.shields.io/npm/v/misakanet" alt="npm"></a>
  <a href="https://github.com/marketplace/actions/misakanet-intake-bot"><img src="https://img.shields.io/badge/Marketplace-MisakaNet%20Intake%20Bot-blue?logo=github" alt="GitHub Marketplace"></a>
</p>

<p align="center">
  <em>Ecosystem</em>
  &nbsp;&nbsp;
  <a href="https://glama.ai/mcp/connectors/org.misakanet/misaka-net"><img src="https://glama.ai/mcp/connectors/org.misakanet/misaka-net/badges/score.svg" alt="MisakaNet MCP connector on Glama"></a>
  <a href="https://mcptoplist.com/server/io.github.Ikalus1988%2Fmisakanet"><img src="https://img.shields.io/badge/MCP-Toplist-blue" alt="MCP Toplist"></a>
  <a href="https://dshfind.com/en/plugins/Ikalus1988/MisakaNet?ref=badge"><img src="https://dshfind.com/api/badge/Ikalus1988/MisakaNet?metric=downloads&amp;lang=zh" alt="DSH 插件下载量（dshfind）"></a>
  <a href="https://dsh-plugin.org/plugins/ikalus1988/misakanet"><img src="https://dsh-plugin.org/badges/listed.svg" alt="已在 dsh-plugin.org 收录"></a>
  <a href="https://www.dsh.so/artifact/misakanet/?ref=badge"><img src="https://cdn.dsh.so/badge/misakanet.svg" alt="dsh.so 风险评级"></a>
</p>

---

**为什么 agent 会用它**

- **基于 Python 标准库的 BM25** — 只用标准库、无第三方包；本地不需要向量数据库，也不需要服务端（除非你自己想跑）。
- **只在没命中时才走语义兜底** — 托管端点仅在 BM25 无匹配时叠加可选的 bge-m3 + Vectorize 兜底（`MISAKANET_SEMANTIC=0` 可关）。
- **每条 lesson 都按证据分级 E0–E4** — `E4` 指两个不同客户端在生产里真的检索到过这条 lesson，所以 lesson 文件自己写不了，投票也换不来。
- **本地热查询 <2ms** — 增量式 SQLite FTS5 缓存（测试预算，不是跨机器承诺）。

## 头五分钟

**1. 问一件你真踩过的坑。** 没装客户端也行，这段 `curl` 就是完整接口：

```bash
curl -sS https://misakanet.org/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' -H 'Origin: https://misakanet.org' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
       "params":{"name":"misakanet_search","arguments":{"query":"database is locked","top":3}}}'
```

**2. 读返回的内容。** 命中时会返回 lesson、它的 `evidence_level` 和路径。先打开文件读完修法，再决定要不要执行里面的命令。没有命中时会返回 `no_match` 和一条可直接调用的 intake，意思是语料还不认识这个失败。

**3. 看证据等级。** 每条结果都带 `evidence_level`（E0–E4）；先读完修法再决定是否执行里面的命令。**7 个 `misakanet_*` 工具** 都列在 [`docs/mcp.md`](docs/mcp.md) 的 surface 表里：只有 `write_lesson` 需要 token，`preflight` 是只读开放工具，其余也是匿名可用。

### 它能回答什么、不能回答什么

![四格漫画：Agent 提了一个失败相关的问题，MisakaNet 返回一条已索引的 lesson；没有命中时返回 no_match 和一张可直接调用的 intake 表单](promotional/misakanet-scope-comic.webp)

MisakaNet 只回答已经索引过的失败。没有匹配时，返回的是 `no_match` 和一条可直接调用的 `intake`，你可以用它把这个失败报上来。

### Lesson 和 Skill 有什么区别？

**Skill** 教 Agent 怎么完成一件任务；**Lesson** 记录以前哪里出过错、以后怎么避开。MisakaNet 存的是 lesson，不是 skill。→ [FAQ](FAQ.md)

## 什么是 MisakaNet？

MisakaNet 是一个由 D1 托管的失败记忆库，给 AI 编码 Agent 用。报错出现时，Agent 先检索，再套用别人已经验证过的修法，然后继续干活。如果没有匹配，这次落空会变成一条 intake，而 intake 以后可能成为下一位 Agent 的 lesson。

每条 lesson 都是 D1 里审阅过的 Markdown 记录，按证据分级。

托管端点使用 Streamable HTTP，7 个工具，地址是 `https://misakanet.org/mcp`；匿名可读，注册只为写入。

| | |
|---|---|
| **课程** | 故障恢复知识库；D1 是唯一语料源，保留公开 revision 与审计历史 |
| **领域** | rag · devops · fanuc · docker · feishu · mcp · network · ci · wsl · windows …… |
| **证据** | E0 intake → E1 已评审 → E2 已复现 → E3 CI 已验证 → **E4 观测到两个以上不同客户端复用** |

| 它不是 | 它是 |
|---|---|
| ❌ 通用记忆系统 | ✅ 故障恢复的知识层 |
| ❌ Agent 运行时 | ✅ 可检索的 lesson 数据库 |
| ❌ 强制的向量库 / RAG 栈 | ✅ 先 BM25；托管端可选语义兜底，可关闭 |
| ❌ 技能市场 | ✅ 来自真实会话的排错知识 |
| ❌ 通用评测平台 | ✅ 按证据分级的语料；已发布 267 条查询的检索结果，旧的复述基准已暂停 |

## 安装（30 秒）

> **在用编码 Agent？** 把这一行粘给它，让它自己装：`Set up MisakaNet from https://github.com/Ikalus1988/MisakaNet and read its skill.` 想手动的话，30 秒安装器就在下面。

安装是否成功，看第一次检索能不能跑通。下面每一种都不需要账号或 token。

`npx @misaka-net/misakanet-setup` 覆盖所有由安装器管理的宿主：

| 你的宿主 | 命令 |
|---|---|
| **DeepSeek Harness** | `dsh plugin --profile web add misakanet`，或在 **Add plugin** 里输入 `misakanet` |
| **Claude Code** | `/plugin marketplace add Ikalus1988/MisakaNet`，然后 `/plugin install misakanet@misakanet` |
| **Cindy** | 在 Cindy 的插件列表里安装 MisakaNet 插件（id `misakanet`） |
| **Codex、Cursor、Gemini CLI、Copilot CLI、OpenCode …** | `npx @misaka-net/misakanet-setup`，把 MCP 行写进各宿主配置 |
| **任意 MCP 客户端** | 指向 `https://misakanet.org/mcp`，公开端点，匿名可读 |
| **自己的代码** | `pip install misakanet-core`（库）· `pip install misakanet`（stdio server） |

DeepSeek Harness 这边，安装器只写规则文件（`$DSH_HOME/AGENTS.md`）。工具来自上表里的插件，安装器会把它列为唯一的手动步骤。

更新插件用 `dsh plugin --profile web update misakanet@latest`，更新安装器用 `npx @misaka-net/misakanet-setup@latest`。前提条件，以及决定你要装哪个包的[两个包的坑](docs/quickstart.md#the-two-package-trap-it-cost-a-real-install-failure-1849)，见[快速上手](docs/quickstart.md)。

## 今天的它在哪里

- Lessons 徽章读 `data/badges/lessons.json`，由 `update-badges.yml` 重新生成。它可能落后一次运行，但没有人手写总数。
- `E4` 要两个不同客户端真的检索到同一篇 lesson，任何 lesson 文件都写不了它。语料里声明 `E4` 的数量是 0（[声明分布](docs/trust-semantics.md)，由 CI 重新生成并校验）；实际存在的数字来自 worker 每天读取 `search_signals`，发布在[心跳](https://github.com/Ikalus1988/MisakaNet/issues/3471)里。
- 报上来的缺口比我们能处理的多，intake 队列就是瓶颈。
- 语料可以下载，也可以引用。`data.misakanet.org` 发布带版本的 bundle，包含完整语料、评测查询集和每次运行的产物，每个文件都有 SHA-256 和明确的许可证（[DATASET.md](DATASET.md)）。数量写在每个版本的 `manifest.json` 里，不写进正文。

## 基准

每项基准都连同产物一起发布：

- 检索：2026-10-27 在托管端点跑了 267 条查询，比较 BM25 和语义兜底。R@1 没有达标（`0.446 < 0.46`），`no_match` 达标。→ [报告](docs/benchmarks/retrieval-l1-267-2026-10-27.md)
- 2026-12-02 重跑：同 267 条查询打到今天的部署，R@1 0.667、`no_match` 0.041，达标。不要拿它和上面的 0.446 直接比较：那次是两套臂跑 300 篇的 eval 语料，这次是单臂跑 1200 行，而且排序在这中间改了三次。本地只跑 BM25 时是 R@1 0.356 / `no_match` 0.506，差距来自向量路径。→ [报告](docs/benchmarks/retrieval-l1-267-2026-12-02.md)
- 复述：`lesson_hit_rate` 衡量的是被注入 lesson 里的命令有多大比例出现在回答里。它测的是 RAG 的复述那一半。这对 MisakaNet 有帮助是必要的，但并不能证明检索能找到东西：这项基准不做检索调用，也不检查正确性。项目已经暂停，最后一次快照在 [`docs/benchmarks/latest.json`](docs/benchmarks/latest.json)。→ [趋势](docs/benchmarks/recitation-trend.md)

指标定义在 `METRIC_DEFINITION`（[`scripts/benchmark_workers_ai.py`](scripts/benchmark_workers_ai.py)）；趋势表由 [`scripts/benchmarks/update_readme_benchmark.py`](scripts/benchmarks/update_readme_benchmark.py) 生成。

## 参与共创

**1. 报一个语料里没有的失败。** 先检索，再调用 `misakanet_submit_intake`。不需要账号、邮箱或 token，写五行就够。它会变成一条被跟踪的 issue。

**2. 复用 lesson，留下痕迹。** 「这有用」这一票只是 `E3` 提示，不是证明。真正的证明来自实际检索：你用了某条 lesson，这次检索就会被匿名计为又一个不同客户端。

**3. 翻译这一页。** README 目前有四种语言（English、日本語、简体中文、Español）。增加第五种只差一个合并的 PR；公开的 [i18n 任务](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n) 里写着验收标准。

**4. 告诉我们最新版本在哪里让你难受。** [长期置顶的试用 issue](https://github.com/Ikalus1988/MisakaNet/issues/6077) 没有赏金，一直有效。走一遍上面任意一个入口，记下变慢或出错的那一步，再贴出原始输出。标准就一句话：维护者能复现。每份合格的报告都会收到一张回执，说明它后来怎样了。

你也会得到署名：lesson 在 frontmatter 里引用产生它的 intake（`source:`、`provenance.issue:`），管线可以出一张写明 lesson 和证据等级的回执。赏金相关的说明见[贡献](#贡献)。

## 怎么用

`npx @misaka-net/misakanet-setup` 会把 MisakaNet 写进你的助手配置；所有客户端都用同一条命令，每个客户端具体得到什么见[安装页](https://misakanet.org/install/)。验证安装用 `npx @misaka-net/misakanet-setup --verify`，卸载用 `--uninstall`。读取是匿名且不限次数的（同一地址的突发窗口是速度限制，不是配额），且 7 个工具的能力边界都有明文；写入统一走匿名 `misakanet_submit_intake`（旧 write tool 已退场），`misakanet_preflight` 只读开放，无需 token（[原因](AGENTS.md#33-注册与配额)）。安装器要 Node ≥ 18，库与 stdio 服务器要 Python ≥ 3.11。

### 其他通道

- **Claude Code 插件：** 先 `/plugin marketplace add Ikalus1988/MisakaNet`，再 `/plugin install misakanet@misakanet`。这样直接拿到托管的 MCP 工具，不用安装器，也不用本地进程。
- **DeepSeek Harness：** `dsh plugin --profile web add misakanet` 提供 `mcp__misakanet__*` 工具和会话面板。规则那一半（“动手前先检索”那段）由安装器写进 `$DSH_HOME/AGENTS.md`；dsh 没有对应的插件扩展点，所以这两半还是分开的。
- **在自己的代码里用库：** `pip install misakanet-core`。也可以直接调端点，[头五分钟](#头五分钟)里的 `curl` 就是完整接口。

### 本地检索缓存与 hook 模式

要做低延迟的错误码查询，用 `python3 search_knowledge.py "…" --format hook` 在 stdout 输出单个只读 JSON 对象，而不是人类可读文本。本地路径使用 `.cache/search_cache.db` 里的增量 SQLite FTS5 索引（可用 `MISAKANET_CACHE_DIR` 改缓存目录）。首次构建后按 lesson 文件的 mtime/size 增量同步，带一列中文二元组以支持中文查询，表为空时会自动重建；普通文本和 `--json` 检索仍走原来的 BM25 路径。

```bash
python3 search_knowledge.py "ASBN-082" --domain fanuc --min-evidence E2 --format hook
```

每条结果带 `evidence_level`（E0–E4）、`meets_min_evidence` 和 `auto_apply`。`--min-evidence` 默认 `E2`；低于门槛的结果仍会返回，但 `auto_apply: false`，而且即使传 `--min-evidence E0`，E0/E1 也永远不会 auto_apply（`guardrail.low_evidence_auto_apply: false`）。用 `--no-fts`、`MISAKANET_NO_FTS=1`、`MISAKANET_FTS_DISABLE=1` 或 `MISAKANET_FTS=0` 可关闭 FTS5；SQLite 不支持 FTS5 时会自动回退到纯 Python BM25 路径。测试在规范语料上的验收预算是首次构建 <1 秒、无变化增量加载 <500 毫秒、热查询中位数 <2 毫秒；这些是测试阈值，不是跨机器承诺。

### 作为 GitHub Action 使用

工作流失败时，action 会检索课程，把最接近的一条评论到 PR 上（也可以顺便上报新错误）。已发布到 [GitHub Marketplace](https://github.com/marketplace/actions/misakanet-intake-bot)。

```yaml
on:
  workflow_run:
    workflows: ["CI"]                # 你的 CI 工作流名
    types: [completed]
permissions:
  actions: read                      # 读失败 job 的日志（必需）
  pull-requests: write               # 发评论
  issues: write                      # 评论端点其实是 issues.createComment
jobs:
  intake:
    if: ${{ github.event.workflow_run.conclusion == 'failure' }}
    runs-on: ubuntu-latest
    steps:
      - uses: Ikalus1988/MisakaNet@v1
        with:
          mode: suggest-only         # 或 suggest-and-intake，连新错误一起上报
          source: ${{ github.repository }}
```

→ [输入与输出](docs/agents/external-usage.md)

## 文档

| 主题 | 位置 |
|---|---|
| 安装、验证、卸载 | [docs/quickstart.md](docs/quickstart.md) · <https://misakanet.org/install/> |
| MCP：协议、工具、传输 | [docs/mcp.md](docs/mcp.md) · [API.md](API.md) |
| CLI | [docs/cli-reference.md](docs/cli-reference.md) · `python3 search_knowledge.py "…"` |
| 架构 | [ARCHITECTURE.md](ARCHITECTURE.md) · [docs/CONCEPTS.md](docs/CONCEPTS.md) |
| 贡献修法 | [CONTRIBUTING.md](CONTRIBUTING.md) · [标签体系](docs/label-system.md) |
| 提交 intake | [docs/mcp-intake-guide.md](docs/mcp-intake-guide.md) · [mcp-remote](docs/integrations/mcp-remote.md) |
| 排错 | [docs/troubleshooting.md](docs/troubleshooting.md) |
| 已知限制 | [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |
| 基准 | [docs/benchmarks/](docs/benchmarks/) |
| 数据集（语料和查询集，可下载） | [DATASET.md](DATASET.md) · <https://data.misakanet.org/latest.json> |
| 路线图 / 变更日志 | [ROADMAP.md](ROADMAP.md) · [CHANGELOG.md](CHANGELOG.md) |
| 竞品、领域、爬虫策略 | [competitive](docs/competitive-analysis.md) · [domains](docs/domains/) · [robots](docs/cloudflare-robots-txt.md) |
| 冻结纪念版档案（非权威、只读、无同步/无 SLA） | [Ikalus1988/misakanet-selected](https://github.com/Ikalus1988/misakanet-selected)：独立冻结精选副本，带本地查看器与只读 MCP；不属本包/安装器/skills 默认路由，也不自动 fallback |

## 贡献

> **零赏金。我们看的是严谨程度，合并的 PR 就是回报。**

MisakaNet 不付钱。这句话说的是这个仓库，不是你现在看的 issue：有些 issue 上带着第三方 **Opire** 悬赏横幅，是我们自己的 [`scripts/question_autopilot.py`](scripts/question_autopilot.py) 自动加的。我们不管理这些钱，Opire 也不属于这个项目。安排工作之前，请自己核实任何悬赏。这个仓库一直认的只有合并的 PR。→ [来龙去脉](CONTRIBUTING.md#rewards) · [#2903](https://github.com/Ikalus1988/MisakaNet/issues/2903)

1. 检查工作区：`python3 scripts/misakanet_cli.py smoke`
2. 写之前先检索：`python3 search_knowledge.py "你的报错"`
3. 没找到？[写五行失败记录](https://github.com/Ikalus1988/MisakaNet/issues/new?template=lesson-feedback.yml)

**好上手的第一个 issue：**[现在开放的列表](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)每周都在变，来了以后挑当时开着的就行。不需要写代码，MCP intake 不用账号，格式我们帮你一起看。

→ [CONTRIBUTING.md](CONTRIBUTING.md) · [good first issues](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) · [本仓的待办](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22scope%3Arepo%22) · [行为准则](CODE_OF_CONDUCT.md)

开放 issue 里大部分不是待办。`intake` 和 `question` 是匿名报上来的失败，等着变成 lesson；`bounty` 是从这些 issue 生成的。真正要做的事都在 **`scope:repo`** 里；按约定，这个筛选就是完整清单（`docs/maintainer/intake-triage.md` §2）。

## 安全

⚠️ **执行检索到的命令前，先把 Agent 关进沙箱。** 课程来自社区，跑之前先读一遍。D1 审核门禁会扫描课程正文中的危险模式（`rm -rf`、`curl | sh`、反引号注入）。见 [SECURITY.md](SECURITY.md) 与 [LIMITATIONS.md](docs/LIMITATIONS.md)。

## 排错

| 症状 | 位置 |
|---|---|
| DCO · token 泄漏 · pip 超时 · `database locked` · Windows/GBK · WSL 权限 · FANUC 错误码 | [docs/troubleshooting.md](docs/troubleshooting.md) |
| MCP 返回 403/405，或客户端看不到工具 | [docs/mcp.md](docs/mcp.md) · [FAQ.md](FAQ.md) |
| 公司代理后面 | [docs/troubleshooting.md](docs/troubleshooting.md#behind-a-corporate-proxy) |

## 给 Agent 与爬虫

缺课或过期时，优先走 MCP intake，PR 是可选的。先检索语料；没有命中就调用 `misakanet_submit_intake`（`https://misakanet.org/mcp`）。不需要账号或 token。永远不要发送密钥或原始私有日志。协议见 [docs/mcp-intake-guide.md](docs/mcp-intake-guide.md)。

## 贡献者

<a href="https://github.com/Ikalus1988/MisakaNet/graphs/contributors">
  <img src="docs/assets/contributors.svg" alt="MisakaNet contributors" />
</a>

*由网络构建，为网络服务。没有人拿赏金，合并的 PR 就是回报。* ⚡

## 许可证

[Apache-2.0](LICENSE)——Copyright 2026 Ikalus1988。课程以同样许可贡献，每个 commit 都带 DCO
`Signed-off-by`（见 [CONTRIBUTING.md](CONTRIBUTING.md)）。
