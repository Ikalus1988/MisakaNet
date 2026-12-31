# 仓库操作手册（在本仓工作的 agent）

> `AGENTS.md` 只保留**每次会话都必须知道**的红线；这里是完整细节——改代码、跑测试、
> 部署、排错时按需查阅。使用方 agent（只是来检索/贡献知识）不需要读本文件。
>
> **当前语料口径（Stage 4，2026-12-31）**：D1 是唯一可编辑的权威课程源；仓库不再分发课程，
> `lessons/` 只是只读归档，Stage 5 才删除；Git `lessons/` PR 入口关闭（`lesson-gate.yml` 的入口
> 守卫会拒绝变更并提示改用 MCP）。新/改课程走 `misakanet_write_lesson` / `misakanet_submit_intake`
> → GitHub issue 人审（`lesson-review.yml` 上 `/lesson-review evaluate|approve|reject`）→ D1 发布。
> 当前 `CORPUS_FREEZE=1` 保持 Git→D1 写回冻结；`publish-dist.yml` 使用独立
> `SITE_PUBLISH_FREEZE`（§3「写回与站点发布冻结开关」），写回冻结期间仍可从 D1 发布站点。迁移决策见
> `docs/maintainer/decision-2026-12-27-d1-sole-source.md`，执行计划见
> `docs/maintainer/plan-2026-12-31-stage4-stage5.md`，贡献 runbook 见
> `docs/agents/retrieval-and-contribution.md`。

## 1. 环境与构建

```bash
git clone https://github.com/Ikalus1988/MisakaNet.git && cd MisakaNet
pip install -r requirements.txt        # core deps **and this checkout** (`-e .`): misakanet-core, jsonschema, mcp, pyyaml
npm install                            # devDep: wrangler（部署 worker 用）
```

- **Python ≥ 3.11**（库、脚本、stdio server 与测试套件的下限——现在是同一个数字；ruff 的 `target-version` 也是 `py311`）。Python 3.10 已于 2026-10-01 EOL，所以地板抬到了 3.11；`tests/` 里那个 `import tomllib`（3.11 才进标准库）曾经把**套件**的地板抬得比**库**高，于是 3.10 环境能 `pip install` 却连一个测试都跑不起来（pytest 在**收集阶段**就退出，`ModuleNotFoundError`，exit 2）：那不是「测试失败」，而是「一个都没跑」。CI 的必需矩阵是 3.11 / 3.12 / 3.13 × ubuntu / macos / windows。⚠️ 这个下限是**推导**出来的，**不要手写数字**：`tests/test_workflow_python_floors.py` 从 `tests/` 的导入里算出它，并断言每个跑 pytest 的 job 都不低于它（2026-09-25：`pr-checks.yml` 曾钉 3.10，于是**每个 PR** 都带着红的 auditor，3 个待合 PR 因此卡住）
- Python 侧**零外部依赖**是核心设计目标（`requirements.txt` 就那四个包）——新增依赖前先问是否必要
- **Worker 侧是纯 JS**（Cloudflare Workers，无构建步骤、无 bundler）。不要试图在 worker 里
  import Python；Python 脚本若要在 worker 复用逻辑，只能移植（见 `injection_scan.py` → worker
  的 `INTAKE_INJECTION_RULES` 这个先例）
- 需要跑测试时另装：`pip install pytest pytest-cov`
- 自检：`python3 scripts/doctor.py`（三条检查：wrangler 配置无占位符 id、`misakanet_core` 可导入、远端
  `/mcp` 能完成 MCP 握手）。两个子集标志给调用方用：`--kv-only <path>` 只查配置（部署前）、
  `--remote-only` 只探远端（部署后）——**每个检查都必须有 CI 调用点**，
  `tests/test_doctor_reach.py` 从 workflow 的命令行里反推并断言这一点（#1822）
- 动手前同步：`git pull --ff-only`（在**你的** clone 目录里执行）

### 目录导航

| 路径 | 内容 |
|---|---|
| `workers/register-proxy-sw.js` | **主 worker**（`misakanet.org` 的 `/mcp`、`/api/*`、cron）；绝大多数线上行为在这里 |
| `workers/**/*.test.mjs` | worker 的 `node:test` 测试（无框架依赖，直接 `node --test`）；文件数会随新增测试漂移，用 `ls workers/*.test.mjs workers/*/*.test.mjs \| wc -l` 自己数，含嵌套的 `workers/email-register/email-utils.test.mjs` |
| `workers/email-register/` | 邮件 intake worker（独立部署） |
| `scripts/` | 维护/分析脚本（`lesson_gate.py`、`injection_scan.py`、`cf_mcp_auth.py`、`doctor.py` …） |
| `lessons/` | **只读课程归档**（迁移前语料；仓库不再分发，Stage 5 删除；不是贡献入口——新课程走 MCP → issue 人审 → D1） |
| `data/` | 生成物：`lessons.json`、`leaderboard*.json` 等（`counter.json` 已于 2026-09-28 删除，连同它的镜像 workflow；那个数字的单一来源是 worker 的 D1/KV 计数器）|
| `docs/` | 站点静态资源（`docs/` 就是 misakanet-web 的 assets 目录）+ 面向人的文档 |
| `.github/workflows/` | CI（门禁见 §2） |

## 2. 测试与门禁

### 本地必须跑的

```bash
# Python 测试（与 CI 同命令）
pytest tests/ -v --tb=short

# Worker / Node 测试（纯 node:test）
node --test 'workers/**/*.test.mjs'   # 引号必须保留：不加引号 shell 只展开到嵌套文件
node --test packages/fatal-guard/tests/*.js

# 改安装器（packages/misakanet-setup/**）：先跑单测，再跑**打包产物**的 e2e
node --test workers/misakanet-setup.test.mjs
npm pack --pack-destination /tmp --cache .npm-cache   # 在 packages/misakanet-setup 下
npm install -g --prefix /tmp/mn-prefix /tmp/misaka-net-misakanet-setup-*.tgz
node packages/misakanet-setup/scripts/e2e-packaged-install.mjs --prefix /tmp/mn-prefix --live

# DSH 客户端半身：真宿主 + 真浏览器的行为回归（来源门禁只看"注册了什么"，
# 这条才看"到底发生了什么"）。一次性 DSH_HOME，库请求被拦截，不依赖公网。
# 2026-10-02 起随 PR 跑（客户端半身改动才跑，判定在 job 内部）；
# 仍不在必需检查里（要装一份钉住的 DSH + Chromium）；`--keep` 会保留宿主供排查。
LD_LIBRARY_PATH=/snap/chromium/current/usr/lib/x86_64-linux-gnu \
  python3 tests/e2e/run_client_e2e.py --out /tmp/e2e-shots --keep

# 每个断言都必须能变红：--inject 会故意破坏一条承诺并要求对应检查失败
node packages/misakanet-setup/scripts/e2e-packaged-install.mjs --prefix /tmp/mn-prefix --inject leftover-temp

# 只读归档/迁移检查（不是贡献入口；新/改课程走 MCP → issue 人审 → D1，Git lessons PR 会被拒）
python3 scripts/lesson_gate.py lessons/contrib/your-lesson.md
python3 scripts/injection_scan.py --dir lessons        # high 级发现 → 退出码 1

# 提交前的本地钩子（`.pre-commit-config.yaml`）：**只管异物**，风格类只打 warning
# 硬编码家目录、别人的用户名、废弃项目前缀、缺必填字段 → 挡提交；命名/中文标题/Verification 形态 → 不挡
# （2026-11-30 重新划定的理由见文件开头的 #6028 说明；判据全在一张 `ERROR_CODES` 表里）
python3 scripts/check_lesson_quality.py lessons/contrib/your-lesson.md

# 改了任何公开计数 / 站点文案：计数 SSOT 门禁（快，无依赖）
python3 scripts/sync_lesson_count.py --check

# 改了 legacy 课程生成物 / data/lessons.json：生成页面门禁（Stage 4 迁移期仍保留，Stage 5 删除/改构建生成）
python3 scripts/build_lesson_pages.py --check    # 不一致时：跑不带 --check 的同一命令

# 改了 legacy 课程生成物 / data/lessons.json：全量页面索引门禁（每条课程 URL 必须有本地页、计数==canonical）
python3 scripts/build_llms_full.py --check      # 不一致时：跑不带 --check 的同一命令

# 改 workflow：YAML 解析 + 内嵌 JS 语法
python3 -c "import yaml; yaml.safe_load(open('.github/workflows/x.yml'))"
node --check <(sed -n '/script: |/,/^$/p' .github/workflows/x.yml)

# 改了任何自动化写入（workflow 里的 git push / 落盘通道）
python3 -m pytest tests/test_no_workflow_pushes_to_main.py -q
```

**上线后（需要线上服务，不进 CI）**：检索改动合并并部署后，用同一份基准表对**线上**跑一遍，看
它和本地地板差多少——地板的语料是仓内 `data/lessons.json`（418 课、`summary+preview`），线上是 D1
的 426 课、`rich` 投影，**两者本来就不该相等**。实测 2026-09-28：线上英文 13/20 · 18/20、中文
11/22 · 14/22，对应地板 16/19 与 11/15。

```bash
python3 scripts/bench_production_recall.py            # 打印两边 + 两份语料的规模（差异的混淆项）
python3 scripts/bench_production_recall.py --json     # 机器可读
```

> 本地 `pytest` 若报 `mcp.server.mcpserver` 之类导入错误，多半是**本地依赖漂移**（本地 mcp 版本
> 与 `requirements.txt` 不符），不是代码坏了——以 CI 为准。

> **测试不得改写仓库里已发布的面**（2026-09-26）：`tests/conftest.py` 在 import 期把索引生成器的输出
> 重定向到临时目录，并在**每个测试**前后对「已发布面」（计数 SSOT 注册表里的文件 + `data/lessons.json`
> + `docs/_lessons_count.txt`）取 `(size, mtime_ns)` 快照；谁改了就以**测试 nodeid** 报错。写测试时
> 不要「快照-还原」——那会掩盖写入；要么给它一个重定向路径（env / `tmp_path`），要么把调用打桩。

### PR 上的硬阻断门禁

> 本表说的是「失败会不会拦合并」，不是「会不会跑」。只有 ruleset `23826057` 里的那**五**项是硬阻断
> （DCO / `test (ubuntu-latest, 3.11)` / `test (windows-latest, 3.11)` / `gate` / `audit`，用
> `gh api repos/Ikalus1988/MisakaNet/rulesets/23826057` 自己读，不要信本文档）。
> `docs/ci-gates.md` 的 *Soft Gates* 表列了完整清单和每一条为什么软。

| 门禁 | 何时跑 | 失败原因示例 |
|---|---|---|
| **DCO** | 所有 PR | 提交缺 `Signed-off-by:`（用 `git commit --signoff`） |
| **audit** | 所有 PR | DCO 违规、secret 扫描（`scripts/check_worker_secrets.py`）、依赖审计、PR 体积超限 |
| **audit-shape**（`pr-shape.yml`） | 所有 PR（opened/synchronize/reopened/edited） | 在源码/测试里粘贴 diff 或 markdown；改动越出标题声称的范围。**2026-12-07 起跑在 `pull_request` 上**（此前那个特权事件在本仓全部 `startup_failure`，见 #6192），所以 check run 挂在 PR head、fork 也拿得到。评论与打标是另一半：`pr-shape-notify.yml`（`workflow_run`，只交付不裁决）。它是 lesson 自动合入通道的必需检查（`scripts/lesson_pr_mergeable.py`） |
| **lesson-gate** | 变更只读归档 `lessons/` | Git lessons PR 入口关闭守卫（拒绝并提示改用 misakanet_write_lesson / submit_intake）；历史 frontmatter/标题/domain/正文检查仅迁移期遗留 |
| **lesson-security** | 变更只读归档 `lessons/` | 历史危险命令/注入扫描（新贡献走服务端 gate，不依赖此 PR 门） |
| **tests** | 所有 PR | ubuntu/macos/windows × 3.11–3.13 任一失败——**但只有 `test (ubuntu-latest, 3.11)` 是硬阻断**，其余腿红不拦合并 |
| **unit / e2e**（`misakanet-setup-ci.yml`） | 变更 `packages/misakanet-setup/**`、`workers/misakanet-setup.test.mjs`、`integrations/agent-autostart/**` | 安装器单测或打包产物 e2e 任一失败；某个 `--inject` 没能让对应检查变红 |
| **CodeQL** | push main + PR + 每周 | 安全查询命中——**不阻断合并**（soft gate）|
| `pr-genius` | 所有 PR | **非阻断**（评审参考）。`pr-agent` 2026-11-16 退役 |

### 加 CI 之前：三问（2026-10-17 起）

> 背景与实录：`docs/maintainer/ci-inventory-first-principles-2026-10-17.md`（84 个 workflow，
> 实测约 20 种失败面）。**默认答案是"不加"**；要加，先回答：

1. **它防哪一种具体的失败？** 说得出名字，不是"多加一道保险"。答不出就不加。
2. **有没有红夹具证明它能在该失败出现时变红？** 没有夹具的门禁，和没有门禁从外面看一模一样
   ——2026-10-07 的两个 workflow（`provenance-gate.yml`、`guarded-repository.yml`）就是这样
   在 `main` 上死了八天：GitHub 拒绝整个文件、只留一个零 check run 的失败 check suite。
3. **它会不会阻断合并？** 会（进 ruleset）的话，它必须在**每一个** PR 上都给出结论：
   不要给必需检查加 `paths:` 过滤，否则 PR 永远停在 "Expected — waiting for status to be
   reported"（#1920）。不会阻断的，就在文件头写明**谁读它的输出**——没人读的绿等于没跑。

#### 定时监控：三问之后还有三件（2026-12-02）

上面的三问是给**门禁**的，它对判的是“这一次改动对不对”。**定时监控**判的是另一件事——
“这段时间有没有坏事发生”——而它多一个失败面：**它自己可能根本没跑**。一个从不触发的定时任务与一个
每次通过的定时任务，在每一个面板上都长得一样。所以除三问之外，加一个定时监控还必须答上这三件，
缺一件就不要加：

| # | 要求 | 不做的后果 |
|---|---|---|
| 1 | **心跳**：断言“上一次读数/运行”的**年龄**，而不只是这次的结果 | 一份停了三天的监控与一份一切正常的监控不可区分 |
| 2 | **读者**：一个 open issue，或人已经在看的面板上的一个 check——不是 job log | 没人读的绿等于没跑；红灯变成一种装饰 |
| 3 | **陈旧度自己是一个判决**：“最新读数已 N 小时”必须能**变红**，不能只写在注释或摘要里 | “没有新读数”被当成“没有坏消息”，而这正是需要报的那一种 |

三条的现成样板是 `.github/workflows/ttfb.yml` 的“Open or close the one issue”一步：它开/关
**同一个** issue，所以“问题消失”也会被说出来。**拄它，不要从零设计**。

**但第 1 条有一道容易被漏掉的递归：心跳不能由它自己发。** 如果“我还在跑”是那个 workflow 自己在
日志里写的，那它与“我死了”完全无法区分——死掉的 workflow 写不出任何东西。今晚看到两次：intake
批次被 hold 三天、`intake-batch-convert` 的 `cron` 实测只交付 22% 的声明次数。两次都是
**负责宣布坏消息的那个东西自己坏了**。

所以心跳必须是一个**独立的观察者**：另一个 workflow / 一个外部探针 / 一个人已经会打开的面板，
去读它**最后更新时间的年龄**。`ttfb.yml` 之所以合格，是因为那一步虽然跑在它自己里面，但**产出物
是 issue 的一条评论**——那一行时间戳是给读者看的，而不是它自己写给自己的。

一个自问就够：**这个心跳如果停了，谁会知道？** 如果答案是“它自己”，那就是答案里的问题。

反过来，一个定时监控**只有当三条都答得上时**才值得存在。这就是 2026-12-02 把
`bench_live_267.py`（线上检索基准，**至今没有任何 workflow 调用它**）从“直接上线”改为
“先单独开票”的理由：它答得上第三条，但答不上第一条。完整讨论在 #6127。

另有一条与它同类、但属于**门禁**的静默：`pr-checks.yml` 的八条跳过全部以 `exit 0` 结束，
所以「拒绝动作」会被报成 success。那一条记在 `docs/maintainer/automation-lands-via-pr.md`
的 *A skip is silent* 一节。

### 三类改动的标准步骤

- **改 worker**：改 `workers/register-proxy-sw.js` → `node --check` → `node --test 'workers/**/*.test.mjs'`
  → 提交（DCO）→ PR → 合并后**自动部署**（`deploy-worker.yml`）
- **改课程/投稿**：不走 Git lesson PR；用 MCP `misakanet_write_lesson` / `misakanet_submit_intake`
  → GitHub issue 人审（`/lesson-review evaluate|approve|reject`）→ D1 发布（见
  `docs/agents/retrieval-and-contribution.md`）；`lessons/` 只读归档，变更会被 `lesson-gate` 守卫拒绝
- **改 workflow**：YAML + 内嵌 JS 双重检查 → 注意 shape guard 对 workflow 改动会标 `workflow-change`
  并要求更严格的评审 → 若这个 workflow 会往 `main` 写东西，用 `scripts/ci/land_change.py`
  （**不要**写 `git push`：ruleset 会拒，`tests/test_no_workflow_pushes_to_main.py` 也会拦住你）
  → 改到**生成站点的生成/发布**（`build_lesson_pages.py`、`docs/**` 的产物、
  `publish-dist.yml`）时先读 `docs/maintainer/dist-branch-cutover.md`：哪些路径属于 `main`、
  哪些属于 `dist`，以及为什么 `dist` 的提交里**不能**有 `[skip ci]`

## 3. 部署与数据生成

> **`main` 不能直接 push——对任何人都不行（2026-09-23 起）**。ruleset
> `23826057 main: the deterministic gates` 要求**四个**状态检查（`DCO / Signed-off-by`、
> `test (ubuntu-latest, 3.11)`、`gate`、**`audit`**），且 `bypass_actors` 是**空的**：GitHub 对 push
> 也评估这些检查，新提交没有它们就被拒。实测（用维护者自己的 PAT，同一个 token，**2026-09-23，
> 当时 ruleset 只有三项**）：
> `remote: - 3 of 3 required status checks are expected.` / `! [remote rejected] main -> main`。
>
> 上面那句 `3 of 3` 是当时量到的，不是现在。核对方式（`ci-gates.md` 是权威表，本段不是）：
>
> ```bash
> gh api repos/Ikalus1988/MisakaNet/rulesets/23826057 \
>   --jq '.rules[]|select(.type=="required_status_checks")
>          |.parameters.required_status_checks[].context'
> ```
>
> 实测 2026-10-07 返回四项；**2026-11-03 返回五项**（`test (windows-latest, 3.11)` 是 2026-11-01
> 加进 ruleset 的，见 `ci-gates.md`）。本段更早时写「三个」，而 `ci-gates.md` 一直写四个——同一件
> 事在仓内有两个版本，而错的那个在维护者操作手册里。教训不是「数会变」，是**数必须每次从 API 读**：
> 这一轮它又漂了一次，而漂的方向是「少算一条必需检查」。
>
> 所以人类和自动化的固定动作都是**开 PR**：
>
> ```bash
> git commit --signoff -m "…"          # DCO 是必需检查之一
> git push origin HEAD:refs/heads/<branch>
> gh pr create --base main --fill       # 然后等必需检查变绿再合并
> ```
>
> 自动化写入**不用**手写这段：调 `scripts/ci/land_change.py`（分支 → PR → 开启 squash
> auto-merge，检查一变绿 GitHub 自己合并），完整说明与故障对照表见
> **`docs/maintainer/automation-lands-via-pr.md`**。`tests/test_no_workflow_pushes_to_main.py`
> 会拦住"又回去 push main"的 workflow。

| 对象 | 方式 | 备注 |
|---|---|---|
| `misakanet-register-proxy`（主 worker，含 `/mcp`）| **push main 自动部署** | `deploy-worker.yml`：wrangler + `workers/wrangler.toml`（含 `[triggers]` cron 定义）。部署时带 `--var COMMIT_SHA:${GITHUB_SHA}`，落到 `/api/health` 的 `commit_sha`（#2779）——**判断线上新不新鲜要读这个 SHA，不要读版本号**：release-please 只在发版时 bump，所以 `fix:`/`feat:` 提交期间线上和 main 长期同号，同号不等于新 |
| 部署新鲜度（不是部署，是**看住部署**）| `deploy-freshness.yml`（每日 04:53 UTC）| 跑 `python3 scripts/doctor.py --deploy-freshness`：把 `/api/health` 的 `commit_sha` 与 checkout 的 HEAD 比，不一致就报"线上落后 N 个提交"。**这一条是 #2779 的关键**：post-deploy 校验只能发现"部署错了"，发现不了"部署压根没发生"——而 `deploy-worker.yml` 的 `environment: release` 需人工审批 + `concurrency.cancel-in-progress: true`（新 push 会取消上一条还在等审批的 run）正是"三天没人知道"的成因。`commit_sha` 为 `unknown`（本地 `make deploy-api` 部署的）报**无法验证**而不是报新 |
| `misakanet-web`（站点，assets = `docs/`）| **自动**：Cloudflare **Workers Builds**（Git 集成，**任何 push `dist` 都触发**，不是 GitHub Actions；2026-10-17 起，此前是 `main`） | 结果看 commit 上的 `Workers Builds: misakanet-web` check-run（由 Cloudflare app 发出，含 Version ID）；配置在 CF 控制台，不在仓库里。手工 `npx wrangler deploy`（根 `wrangler.jsonc`）只当应急/本地预览用。**这条流水线不在规则集必查项里，check-run 又不带日志与 annotations** → 它红了没人必须看：`workers-builds-watch.yml` 在它红时开 issue（标签 `site-build-red`，只报**状态变化**、不刷屏；它只看 `dist`）；要读构建日志则 dispatch `cf-diagnostics`（其中 `Workers Builds` 步骤打印 trigger + 最近构建 + 失败构建的日志，凭据见 credentials 文档 §4.4/§4.5）。**已切换（2026-10-17）**：production branch = `dist`；`publish-dist.yml` 每次 push `main` 重生成并 force-push `dist` 一棵新树；清单/验证/回滚见 `docs/maintainer/dist-branch-cutover.md` |
| `email-register` worker | `npm run deploy:email` | 独立 worker |
| `Makefile` 的 `deploy-api` / `deploy-email`（本地手工）| `make deploy-api` / `make deploy-email`（`make deploy` = 两者 + 一条警告）| **本地直推生产、不经 CI**（审计 A10）：`deploy-api` 跑的就是 `deploy-worker.yml` 那份 `workers/wrangler.toml`，但它不读 PR 门禁。站点**没有** `make deploy-web`：`web/` **曾存在**（`web/package.json`、`web/package-lock.json`、`web/vitest.config.js`、`web/wrangler.jsonc`，见 `v2.23.0`），**2026-08-31 由 739cae4d9 删除**（"drop web/ shell"，含在 v2.23.1 / v2.24.0 / misakanet-v2.30.0 等 14 个 tag 里），`deploy-web` 是**残留目标**。`git log origin/main -- web/` 为空**不代表它从未存在**：共享 checkout 是 **shallow**（`.git/shallow`，`git rev-parse --is-shallow-repository` 为 `true`），这个 ref 的历史被截断了；完整 clone 里能看到删除提交，GitHub compare API 给出的 merge base 就是 `739cae4d9`（main 有 **4,638** 个提交、根提交 2026-05-20，**从未被压平**）。要查旧历史用 `git log --all` 或具体 tag。`deploy:web` / 死掉的 `deploy:api` 路径在 npm 侧由 #2150 修掉，Makefile 侧同批修；`tests/test_makefile_targets_resolve.py` 是这两类引用的门禁 |
| `docs/lessons/`（生成页）、`docs/topics/**`、`docs/sitemap.xml` | `python3 scripts/build_lesson_pages.py`（幂等；`--check` 是门禁；Stage 4 迁移期仍保留，Stage 5 删除/改构建生成） | **生成物自己的清单**是 `docs/.generated-pages.json`：脚本只会删自己生成的页面（带 `Back to MisakaNet` 标记），手写文件永不删除。接线前它没人跑，站点因此有 205/378 个课程页、88 个失效页、主题页计数停在 176（实际 330）——见 handoff-2026-09-12。**页面地址靠钉子粘住**，钉子按 `id`（= 文件名 stem）与 **标题** 两个键匹配（标题键于 2026-11-30 补上）：只有「同一个提交里又改名又改标题」才会换 URL。所以批量改文件名后要**对比 `docs/.generated-pages.json` 的 `slugs` 是否逐条不变**——判据与理由见 `docs/maintainer/lesson-url-pinning.md`（修之前 325 个改名里换了 36 条 URL，修之后是 0） |
| `data/lessons.json` | `python3 scripts/update_lessons_json.py` | **不要**用 `scripts/misakanet-index.py`：它缺 `preview/triggers/verified` 等字段，会静默回滚线上统计（#1374；CI 已有 schema 校验） |
| `docs/llms-full.txt`（`agent.json` 的 `endpoints.llmsFull`）| `python3 scripts/build_llms_full.py`（幂等；`--check` 是门禁） | 由 `update_lessons_json.py` 在已发布索引分支自动调用（`update-lessons.yml` / `publish-dist.yml` / `lesson-gate.yml` 均覆盖）；`--check` 校验每条 lesson URL 对应 `docs/lessons/<slug>/index.html`、标题计数等于 canonical count、指南/Section 目标存在。计数不手写，slug 复用 `build_lesson_pages.assign_slugs()` 的粘性规则；说明见 `docs/maintainer/llms-full-index-generator-2026-12-28.md` |
| 公开计数：只有 `docs/index.html`（meta + 首屏降级）与两份 `llms.txt` 保留字面 | `python3 scripts/sync_lesson_count.py`（幂等）· 门禁 `--check` | `docs/.well-known/llms.txt` 是 `docs/llms.txt` 的生成副本（整文件同步，非计数段落如 Collection boundary 也不再漂移）；由 `update_lessons_json.py` 在每日 `update-lessons.yml` 里自动跑；其余表面（README×3、ARCHITECTURE、ROADMAP、JOIN、skill.md、integrations、`.well-known/*.json`、issue 模板…）改**指向**：GitHub 渲染的用 shields 动态徽章，其余在散文里写来源。`tests/test_lesson_count_ssot.py` 锁住"能重复刷新"、"改写就报错"、**面数上限**（8 行 / 3 文件，防止面数再长回去）与"已去数字的表面不得把数字写回来"四条不变量；要加面先改那个上限并写明理由 |
| `data/badges/*.json` | 由各 badge workflow 生成到 `data` 分支 | 例：计数徽章由 `update-badges.yml` 产出（`update-smithery-badge.yml` 曾产出 smithery 徽章，列表 404 后于 2026-11-14 删除；没有 README 引用它） |
| 版本发布 | release-please 自动开 release PR | **不要手改** `.release-please-manifest.json`；PyPI 另走 `release-pypi.yml` 的 workflow_dispatch。**合并后加一步**：`python3 scripts/doctor.py --deploy-freshness` —— 一次被 **cancelled** 的 `deploy-worker.yml` 在 PR 上不留任何红色，`approval-watch` 也只有"等批准"这一种状态可报；实测 2026-11-23，线上 `commit_sha` 停在 11-18，05:06 那次部署是 **cancelled**、13:47 那次在等批准，中间 3 个提交（含 3.20.0 的版本注解）都没上线，全程只有 `deploy-freshness` 一条日报在红 |
| CF MCP 凭证（查 worker 日志等）| `python3 scripts/cf_mcp_auth.py --server cloudflare-observability [--refresh\|--verify]` | 一键完成 discovery/DCR/PKCE/换 token/验证 |

### 写回与站点发布冻结开关（`vars.CORPUS_FREEZE` / `CORPUS_WRITE_FREEZE` / `SITE_PUBLISH_FREEZE`）

两个语义、两套独立守卫（都是仓库级 variable，不是 secret）；每个作业级 `if:` 只在对应变量**精确
等于 `'1'`** 时跳过，未设置/空/`0`/`false` 均不冻结——拼写错误不会悄悄停掉对应面。

- **Git→D1 写回冻结**：检查 `vars.CORPUS_FREEZE != '1' && vars.CORPUS_WRITE_FREEZE != '1'`，任一个为 `1`
  就冻结 6 个仍会写 Git/D1 语料的旧 workflow：`sync-d1.yml`（`sync`）、`update-lessons.yml`
  （`update`）、`build-feed.yml`（`build-feed`）、`intake-batch-convert.yml`（`convert`）、
  `auto-merge-lessons.yml`（`auto-merge-lessons`）、`auto-draft.yml`（`auto-draft`）。
  `CORPUS_WRITE_FREEZE` 是新名字；旧 `CORPUS_FREEZE` 继续被检查，保证当前生产值
  `CORPUS_FREEZE=1` 在滚动发布期间仍 fail-closed 地挡住写回（**2026-12-31 Stage 4 现状**）。
- **D1→站点发布冻结**：只检查 `vars.SITE_PUBLISH_FREEZE != '1'`，仅作用于 `publish-dist.yml`
  （`publish`）。它不检查写回变量，因为该 workflow 只读已校验的 D1 snapshot、在临时 runner 构建并
  直接部署站点，**不写 `main`**；写回冻结期间发布仍可独立运行。
- **当前生产变量**：`CORPUS_FREEZE=1`（写回冻结，自 2026-12-29），`SITE_PUBLISH_FREEZE` 未设置
  （站点发布可用）。只有确认 D1 审核发布链可用、且 `sync-d1` 不再用 Git 覆盖 D1 后才解冻写回
  （见 `docs/maintainer/decision-2026-12-27-d1-sole-source.md`、
  `docs/maintainer/plan-2026-12-31-stage4-stage5.md`）。

```bash
gh variable set CORPUS_WRITE_FREEZE --body 1   # 新写回冻结开关（推荐逐步迁移到此名）
gh variable set CORPUS_FREEZE --body 1        # 旧写回冻结开关（当前生产值，继续生效）
gh variable set SITE_PUBLISH_FREEZE --body 1  # 单独暂停站点发布
gh variable list                               # 查看当前值
gh variable delete CORPUS_WRITE_FREEZE         # 解冻写回（若旧变量仍为 1 则仍冻结）
gh variable delete SITE_PUBLISH_FREEZE         # 恢复站点发布
```

- **迁移命名**：先设 `CORPUS_WRITE_FREEZE=1`，再按 owner 授权删除旧 `CORPUS_FREEZE`；在删除旧变量前
  两者任一为 `1` 都冻结，避免删除旧变量时意外打开写回。
- **`sync-d1` 必须纳入写回冻结**：它每日 03:00 按 Git 内容 upsert 语料，不冻结就会把审核写入覆盖掉。
- **冻结期间手动 dispatch 也会被跳过**（作业级 `if:` 优先级高于触发方式）；需要跑其中任何一个，先解冻。
- **冻结不阻止 intake、审核发布、备份与 D1 发布**：worker 的 `submit_intake` / `write_lesson` 收件路径不改，
  仍返回 `status: pending_review` 并创建 issue 留痕；`intake-auto-review.yml` /
  `issue-intake-triage.yml`、`lesson-review.yml`（直接写 D1 审核表/发布）、`d1-backup.yml` /
  `d1-restore-drill.yml`、`publish-snapshots.yml` 均不含任何冻结变量，仍可正常执行；
  `publish-dist.yml` 只受 `SITE_PUBLISH_FREEZE` 控制。被写回冻结的唯一 intake 写语料入口是
  `intake-batch-convert.yml`（它会开 PR 写只读归档 `lessons/`）。
- **Git `lessons/` PR 入口关闭**：`lesson-gate.yml` 的入口守卫独立于变量值，任何变更只读归档的 PR
  都会被拒绝并提示改用 `misakanet_write_lesson` / `submit_intake`；不是“冻结时才关”的临时提示。
- **解冻流程**：仅在 D1 审核发布链验证通过、且 `sync-d1` 不再把 Git 旧版覆盖 D1 之后（Stage 5 出口
  判据）执行 `gh variable delete CORPUS_FREEZE` 与 `gh variable delete CORPUS_WRITE_FREEZE`（或设为
  `0`）；这是仓库级共享状态变更，需按 owner 授权执行。解冻后先跑
  `python3 scripts/unfreeze_intake_backlog.py` 查看只读计划，对 `pending-review`
  停留超过 7 天的 intake 默认打 `needs-human-review`、去掉 `pending-review`（按最老优先、默认每次
  最多 50 条，问题类入队由既有 policy 排除）。`--apply` 在 `CORPUS_FREEZE=1` 或
  `CORPUS_WRITE_FREEZE=1` 时会拒绝（exit 2）；实际改 issue 标签前仍需按外部写入确认。若解冻后出现
  非预期课程写入，立即 `gh variable set CORPUS_WRITE_FREEZE --body 1`（或旧名）回滚写回冻结。
- **一键全停 / 回滚**：写回与发布都需要暂停时，同时设置 `CORPUS_FREEZE=1`（或
  `CORPUS_WRITE_FREEZE=1`）与 `SITE_PUBLISH_FREEZE=1`。若本解耦改动出问题，revert 对应提交即可
  恢复单一 `CORPUS_FREEZE` 守卫（原先 `CORPUS_FREEZE=1` 会一并停掉写回与发布）。
- 形状由 `tests/test_corpus_freeze.py` 钉住（两组守卫、解耦、原条件保留、备份/演练/审核不受影响、
  fail-safe 方向）；本地回归见 `tests/test_unfreeze_intake_backlog.py` 与
  `workers/intake-freeze.test.mjs`。

### 部署后的验证习惯

- 主 worker：改完可 `curl https://misakanet.org/api/health`；MCP 改动直接发一次 JSON-RPC 探针
- 站点：`curl -sI https://misakanet.org/<新页面>/` 应 200
  - **注意尾斜杠**：目录式路径 `curl .../privacy` 会返回 **307**（跳 `/privacy/`），这不是 404。
    判断"页面没上线"前先加 `-L` 或补上尾斜杠，否则会得出错误结论（本仓真实踩过）
  - 静态 md（如 `docs/agents/repo-operations.md`）会直接以 `/agents/repo-operations.md` 提供，
    是检验"push 后站点是否真的重新部署了"的最快探针
- 涉及 intake 的改动：提交一个明确标注的测试 intake，确认 issue 行为（创建后关闭）——参考
  issue #1621 的探针做法

### 分支与 worktree 卫生（2026-10-17 起，每次收口做一次）

**判据**：分支本身不是资产，**"有人正在这条分支上工作"这个信号**才是。删的门槛是"它不再承载任何独有内容
或活着的意图"；留的门槛是"删了会丢东西，或让正在进行的 PR 消失"。

| 类别 | 处理 | 判据 / 命令 |
|---|---|---|
| `main` / `dist` / `data` / `release-please--*` | **永不删** | 默认分支；`dist`、`data` 由发布器 force-push（删了发布器会重建，但会制造一次假故障）；`release-please--*` 属工具 |
| 有**开放 PR**的分支 | **保留** | `gh pr list --state open --json headRefName` |
| PR 已合并 / 已关闭 | **删** | 合并后 GitHub 自动删（`delete_branch_on_merge=true`）；更早留下的手工清 |
| 无 PR，且 `git cherry origin/main <branch>` **没有 `+` 行** | **删** | 每个补丁都已在 `main` 里。**不能用 `merge-base --is-ancestor`**：本仓用 squash 合并，祖先关系从一开始就不成立 |
| 无 PR，且有 `+` 行 | **归档成 tag 再删** | `git tag -a archive/<日期>/<branch> origin/<branch>` → push → 删分支；取回 `git branch <name> archive/<日期>/<branch>` |

> ⚠️ **不要用"上游还在不在"判断"是否已落地"**（2026-10-17 的真实教训）：那次本地清理我就是用
> "上游 gone + 没被 worktree 占用"做判据，误删了 **41 条有独特提交的本地分支**。提交对象当时仍在、
> `gc.pruneExpire` 被设成 `never` 才没真丢。**落地判据只有 `git cherry`（patch-id）**，`@{upstream}`
> 既可能是 `origin/main`（永远存在），也可能是早就被 prune 掉的远端——两边都不能说明内容落没落地。

**worktree**：`/home/<user>/wt/*` 下的历史 worktree，**dirty 就不许删**（可能装着未提交的工作）；clean 的
用 `git worktree remove <path>`；目录已不存在的用 `git worktree prune` 收元数据。先体检再动手：

```bash
for w in $(git worktree list --porcelain | awk '/^worktree /{print $2}' | tail -n +2); do
  printf '%-40s dirty=%s\n' "$w" "$(git -C "$w" status --porcelain | wc -l)"
done
```

**实测基线（2026-10-17 首次执行）**：远程 **58 → 11**（删 43：合并 6 / 关闭 6 / 补丁已在 main 30 / 游离 ref 1；
归档 5）、本地 **151 → 7**、worktree **13 → 6**（保留的 5 个全是 dirty）。

## 4. 排错手册（真实踩过的坑）

| 症状 | 原因 / 处理 |
|---|---|
| MCP 请求 `403 Forbidden: invalid Origin` | **值不被接受**（MCP 规范要求，防 DNS rebinding）。实测 2026-09-12：**缺席=200 放行**，只有带**非法值**（如 `https://evil.example.com`）才 403——别把「没带」当成故障在查；照标准写法带 `-H 'Origin: https://misakanet.org'` 即可 |
| 探针脚本 `403` 而同样的 `curl` 是 `200` | 边缘对 **Python urllib 的默认 UA**（`Python-urllib/3.x`）直接 403。实测 2026-09-28：同一 URL、同一段 urllib 代码，**只把 UA 换成 `misakanet-maintainer/1.0` 就从 403 变 200**（另测 `python-requests/2.31.0`、`curl/*`、空 UA 均 200，所以不是"非浏览器 UA 一律拦"）。**手搓探针一律显式设 `User-Agent`**。仓内已发布的客户端都设了（`misakanet/remote.py` 的 `misakanet-cli/*`、`scripts/site_health_check.py`、`scripts/cf_mcp_auth.py`——后者注释记的是同一类 WAF 规则），所以这是**手搓探针的坑，不是产品缺陷**；不知道这条时，一个跑满基准表的脚本会安静地每行"失败" |
| MCP 请求 `405` | 方法用错：写操作用 `POST`；SSE 长连接用 `GET` + `Accept: text/event-stream`（响应会提示正确用法） |
| 工具输出被客户端拒绝 `missing required property "value.structuredContent"` | 客户端（如 DSH/cordis harness）校验结构化输出。worker 已按 MCP 2025-06-18 同时返回 `structuredContent`；若复现，检查是否走了旧的部署版本 |
| `ImportError: cannot import name 'Client' from 'mcp'` / `No module named 'mcp.server.mcpserver'` | 本地依赖漂移（本地 mcp 版本 ≠ `requirements.txt`）。以 CI 为准；本地要复现就先按 requirements 装 |
| **MCP 客户端连不上，但 `curl` 用同一个 URL 是 200**（症状常被报成 "DNS 不可解析" / `fetch failed` / `UND_ERR_CONNECT_TIMEOUT`） | **云侧的 IPv6 通不了，而客户端只试了它。** 实测 2026-11-02：`misakanet.org` 有 A 也有 AAAA（Cloudflare），本机 `curl -6` → `Couldn't connect to server`（黑洞，不是拒绝），而 `curl`（Happy Eyeballs）与 `curl -4` 都是 200。Node 的 `fetch`（undici，也就是 MCP 客户端走的那条路）在 IPv6 上挂住并超时：`node -e "fetch('https://misakanet.org/mcp',…)` → `UND_ERR_CONNECT_TIMEOUT`，而同一台机器上 `example.com` / `api.github.com` 都 200 —— **所以这不是 DNS 坏了，是这台机器到 Cloudflare 的 v6 路径坏了，而 undici 的 happy-eyeballs 没能在超时前切到 v4**。三种已实测的绕法：①`http_proxy/https_proxy` + `NODE_USE_ENV_PROXY=1`（走代理，HTTP 200）；②`NODE_OPTIONS=--network-family-autoselection-attempt-timeout=100`（HTTP 200；默认 250ms 在这条链路上不够）；③直接连 IPv4 字面量（SNI 仍写域名）→ HTTP 200。**反证也有用**：`--dns-result-order=ipv4first` 对 `https.request` 有效（3342ms 拿到 200），对 `fetch` **无效**（仍超时）；`--no-network-family-autoselection` 也无效。**注意 `scripts/doctor.py --remote-only` 会报 OK**——它走 Python `urllib`，按地址逐个试，所以"服务端活着"和"这台机器的 Node 客户端够得着"是两个结论 |
| `npm`/`npx` 报 `EACCES ... /.npm/_cacache` | 受限环境写不了 `~/.npm`：加 `--cache ./.npm-cache` |
| `git push` 挂起 / `GnuTLS recv error (-110)` / 连接超时 | git 协议对 github.com 不稳（REST 通常仍可用）。**Git Data API 推送法**：`POST /git/blobs`（内容 base64；用 `curl --data-binary @file`，否则会 `Argument list too long`）→ `POST /git/trees`（`base_tree` = main 的 tree）→ `POST /git/commits`（parent = main head，message 带 sign-off）→ `POST /git/refs` 建分支 |
| CF MCP / MCP registry 授权反复失败 | **每个 CF MCP 产品有独立 OAuth 域**（`observability.mcp.cloudflare.com` 自带 authorize/token/register），token 绑 audience 不可混用；WSL 下浏览器回调到不了 WSL，需从地址栏抓 `code` 再手工换 token。用 `scripts/cf_mcp_auth.py` 一步完成，别手搓（详 `lessons/contrib/cloudflare-observability-mcp-oauth-separate-domain.md`） |
| **MCP 报 `server is disconnected`、插件提供的工具/界面消失、插件页关掉再打开也救不回来** | **两种机制产生同一组症状，修法都是重启 `dsh web`，但诊断不同——先确认你是哪一种，否则会误判成"与我无关"**。① **运行中用 CLI 改过 profile**（实测 2026-10-01）：`dsh plugin --profile web add …` 绕过运行中的宿主直接改 `package.json` 与 `node_modules`，此后宿主不再加载该插件，GUI 开关无法恢复（`dsh.profile.bundles` 里仍有它，**容易误判为已启用**）。**运行中的宿主用 GUI 装/卸插件，CLI 只用于已停止的宿主。**② **启动窗口内的网络抖动耗尽了重连预算**（#2915，dsh 0.2.0-rc.2 实测）：上游 `dsh-mcp-client` 的重连预算是**有限且不重置**的，耗尽后打印 `giving up after N consecutive failed reconnect attempts — tools unregistered` 并**终生不再重试**。所以**你可能根本没碰过 profile**，只是在启动后那几十秒里代理/网络/Worker 冷启抖了一下，插件就被永久打死了。**判据**：宿主启动日志里有没有 `giving up after … reconnect attempts` 那行——有就是②（上游缺陷，本仓改不了，往 `docs/agents/repo-operations.md` 上游 issue 提），没有就是①。**修复：重启 `dsh web`**（先停止旧进程；见下一条）。**重启只是重置了预算，不是根除**——把它当标准处置会把根因固化下来 |
| 重启 `dsh web` 报 **`dsh: startup failed: N required plugins did not activate`** 起不来 | 先抓**报错原文**再判断：宿主 stdout，或 `~/.dsh/logs/startup-*.log`（该文件顶部就写着 「Raw diagnostics …」）。已记录的两种真实原因：① **旧进程仍占着端口** → `Failed plugins (1): Error: listen EADDRINUSE: address already in use 127.0.0.1:3080`（2026-09-29 的日志实例，占端口与插件无关）；② 某个 profile bundle 的激活抛错。对②，本仓已加固：`index.js` 的 `apply()` 现在整段被守卫，默认**任何失败都不会逃出去**（只 `logger.warn`），只有显式 `failOnStartupError: true` 才抛 —— 因为激活失败会连带整个宿主起不来，而我们的最坏情况应该只是「工具没挂上」。**别把「`cordis.yml` 里没有该插件的条目」当作故障证据**：健康安装里它本来也不在那儿（2026-10-01 实测，disposable profile 同样为空） |
| wrangler 登录失败（WSL 回调不通） | 同上；CF 侧也可用 API Token（`CLOUDFLARE_API_TOKEN`）替代 OAuth 登录 |
| release-please 一直不开 release PR | 看 run 日志是否 `There are untagged, merged release PRs outstanding - aborting`：某个已合并 release PR 的标签停在 `autorelease: pending`（应为 `autorelease: tagged`），且对应 GitHub Release 缺失 |
| badge 显示 `resource not found` | shields.io endpoint badge 读的 JSON 不存在（例如 workflow 从未成功产出）。先手工补数据文件，再修 workflow |
| lesson PR 被 shape-guard 拦"markdown/diff 泄露" | 测试文件里粘了 markdown/patch。把示例移入**代码围栏**，或参考 #1604 的测试文件豁免规则 |
| issue 被莫名关闭 | 某个合并的 PR 正文/提交写了 `Closes #N`。长期开放 issue（#1550/#1258）有守护 workflow 会自动 reopen；交付报告类 PR 用 `Refs #N` |
| "站点没更新/新页面 404" | 先排除**尾斜杠误判**（无尾斜杠 → 307 不是 404）；再看 commit 上有没有 `Workers Builds: misakanet-web` check-run 及其结论/Version ID。CF Workers Builds 是**异步**的，push 完立刻 curl 可能还是旧版本。**要判断"到底冻在哪一版"**：拿一个仓库里的文件去 curl（例如 `/maintainer/credentials-and-environments.md`），逐 commit `git show <sha>:<path>` 比对，能精确定位最后一个成功部署的 commit。实测 2026-09-24：站点冻结在 `7fcebbf2a`，之后 ~25 个 commit 全部没上线 |
| 站点构建全红：日志只有三行、`Failed: The build token selected for this build has been deleted or rolled` | **不是仓库的问题，是 CF 面板里的 build token 失效了**。build token 派生自 API token，**轮换 API token 会同时作废它**（2026-09-23 那次轮换就作废了，站点因此停更一天，见 #2136）。修法：Worker → `misakanet-web` → Settings → Builds → API token 重新选/建一个 build token，然后在面板重跑一次构建；再复核站点真的变了。仓库侧无法代劳（Builds API 的写操作要 Edit 权限，且它自己就是被轮换作废的那类凭据）。完整记录见 credentials 文档 §4.5 |
| git 协议连不上 github.com | 不只是慢：实测 `Failed to connect to github.com port 443 after 134359 ms`。别手搓四步 curl 了，用 `scripts/gh_push_via_api.py --branch <br> --message-file <msg> <files>`（同一套 Git Data API，带"分支不在 base 上就拒绝"的保护）；细节见上一行 |
| **用 `gh_push_via_api.py` 推完，main 上的东西被"悄悄回退"了** | 它是**内容推送器**：写的是**本地字节**。你的工作副本只要比远端旧一次（发版、bot 改计数、别的会话在写），被推文件里**任何受管行都会被静默回退**，而分支自己是自洽的 → 分支上**没有测试能看见**。已发生过两次：发版分支的 `docs/index.html` 把徽章从 2.35.0 退回 2.34.0（只有 `test_version_consistency.py` 抓到）；`workers/register-proxy-sw.js` 那行 `x-release-please-version` 带着旧值推上去而**全绿**（测试只断言注解在不在，不断言值对不对）。**固定动作**：推之前 `python3 scripts/push_preflight.py <要推的文件...>`——它逐文件打印"**main 有而你的副本没有**"的行，并对"**措辞相同、数字不同**"的行直接判红（措辞也不同 = 正常编辑，不算回退；这条区分是它能用的原因，否则改一次计数句就会被它拦住）。另有 `--all` 给全树漂移图（**2 次 API 调用**覆盖 2200+ 个 blob，本地用 `git hash-object` 对比），它会在"main 上有而本地缺"时判红——那正是"再推就危险"的状态 |
| PR 的 CI 全卡在 `action_required`（"awaiting approval"） | **根因：分支上最后一次 push 用的是 `GITHUB_TOKEN`**（内置 token 的 push 所触发的 run 会以 `actor=github-actions[bot]` 建出来并挂起等批准）。要区分两种情况：`auto-merge-docs.yml` / `auto-sync-prs.yml` 已经改用 `SHELDON_PAT`（普通用户 push → run 正常执行）；而 **`fix-dco.yml` 一直用 `GITHUB_TOKEN` force-push**，于是"签核自动修复"这个动作本身把该 PR 的 run 全部挂起——`DCO / Signed-off-by` 是**必需**检查，挂起 = 永远停在 "Expected — waiting for status"，帮人修 DCO 反而把 PR 锁死（实测 2026-09-25，PR #2201/#2202）。已修：`fix-dco.yml` 改用 `SHELDON_PAT`，秘密为空时**只警告不 push**（挂起的 head 比红的 head 更糟——红的还能手改）。**存量已挂起的 run** 仍需人工批准：Actions 页点 "Review pending deployments"，或 `POST /repos/{owner}/{repo}/actions/runs/{run_id}/approve`（owner 权限即可，本仓实测返回 201）；先查清单：`GET /repos/{owner}/{repo}/actions/runs?status=action_required&per_page=50`。⚠️ **只批同仓分支**，fork PR 的挂起是安全边界，不要批。同一形状尚未修的还有 `adopt-pr.yml`（用 `GITHUB_TOKEN` push 并 `gh pr create`，被采纳的 PR 会没有任何 run——它至今 0 次真实使用） |
| **审批了 `Deploy Cloudflare Worker`，run 仍显示 waiting/排队** | **这是审批动作自己把被审批的 run 顶掉了，不是你没批成功。** 实测 2026-10-02：`aae5c3db` 的 push run 自 10-01 16:42 等到 10-02 01:26；维护者在部署审阅流程里点了一次 → 01:26:26 新起一个 **`workflow_dispatch`** run（head=当时 main 的 HEAD），它与被审批的 push run **同属 `concurrency: group: deploy-worker`**，而该组是 `cancel-in-progress: true` → 1 秒后 **attempt 1 被取消**；随后 01:28:48 push run 被 re-run 成 attempt 2，又反过来取消了那个 dispatch run。净效果：审批看起来「没生效」，排队依旧。**正解**：只在 run 页面点 **Review pending deployments → Approve**，**不要**再走 `workflow_dispatch`（Run workflow）——它是一条会顶掉待批项的新 run。排障三步：(1) `GET /repos/{o}/{r}/actions/runs?status=waiting` 找真正的待批 run；(2) `GET /repos/{o}/{r}/actions/runs/{id}/pending_deployments` 看 `environment` 与 `current_user_can_approve` —— **`can_approve:false` 且没有 reviewer 的 `waiting` 不是人审**（那是 `automation` 环境在排队，会自解，别去批）；(3) 批准：`POST /repos/{o}/{r}/actions/runs/{id}/pending_deployments`，body `{"environment_ids":[<env id>],"state":"approved"}`（本仓实测 201，run 随即 `waiting`→`queued`→四个 step 全绿）。验证要打线上而不是相信绿：`curl -sS -D- -o /dev/null https://misakanet.org/api/lessons` 应带 `cache-control: public, max-age=120, s-maxage=120`（#2639 的边缘缓存）；第二次请求可见 `cf-cache-status: HIT`，但**浏览器侧的 `max-age` 是 CF 的 Browser Cache TTL 默认 14400**，不是 120 —— 边缘 120s 与客户端 4h 是两件事 |
| 合并报 `Required status check "DCO / Signed-off-by" is expected`，但那个 check **是绿的** | **历史形态**（2026-09-25 #2209）：规则集要的是「这个必需的 context 被报过」，而**check run 与 commit status 两种形态都可能被它接受**——head 上 `DCO / Signed-off-by` check run 成功（补报过两次也一样），规则集仍回 `405 Repository rule violations found ... is expected.`、`mergeable_state: blocked`；用状态 API 报**同一个裁决**（`POST /repos/{o}/{r}/statuses/{sha}`，`context="DCO / Signed-off-by"`、`state=success`）立刻合并成功（200, squash）。两边的 check suite 与 check run 结构完全相同，**机制未查明**。**现状（2026-12-04）**：这个 context 改成了 `pr-checks.yml` 里那个 **job 的名字**（`DCO / Signed-off-by`，GitHub 自己为 job 生成 check run 并挂在 PR 的 head commit 上），于是**只有一个生产者**，「两种形态都报」的变通被删掉——两个生产者就是两个裁决，规则集可能读到那个更宽松的。若再看到这条报错：先查 `GET /repos/{o}/{r}/commits/<head_sha>/check-runs` 里有没有名为 `DCO / Signed-off-by` 的 check run；没有就是**缺报**（看 `dco-context-watch.yml` 的跟踪 issue），有且是绿的而规则集仍说 expected，才是上面那个未查明的机制 |
| PR 一直停在 "Expected — waiting for status to be reported"（必需 context 一直不出现） | **2026-12-04 起 DCO 由 `pr-checks.yml` 的 `DCO / Signed-off-by` job 上报**（`pull_request` 事件，job 名即 context），正常几秒内就有；若一直不出现，去 `dco-context-watch.yml` 的跟踪 issue 看它列出的 PR 清单与等待时长。常见成因：① 该 PR 的分支是用 `GITHUB_TOKEN` 推的 → run 被**挂起**等批准（`action_required`），要维护者在 Actions 页批准，**只批同仓分支**；② fork PR 的 run 被挂起（安全边界，不要批）；③ 平台把 `pull_request` 的启动路径搞挂了（2026-12-03/04 就有过：`pull_request_target` 全仓 startup_failure）；④ **过渡期**：改动落地前开的 PR，它的分支里还没有那个 job（`pull_request` 用的是 **PR 自己 head 上的 workflow 定义**，不是 main 的），需要把分支更新一下（rebase/merge main 或推一次）才会有这个 context。**不要**指望补发：旧的手工 dispatch 路径已删——dispatch 出来的 job 的 check run 落在 dispatch 的 ref（默认 main）上，补不到 PR 的 head |
| 用 PAT 推分支，run 还是被挂起（`action_required`） | **`actions/checkout` 会把 `GITHUB_TOKEN` 存两处**：`http.https://github.com/.extraheader`，以及一个通过 `includeIf.gitdir:…path` 引用的 credentials 文件。只 `git config --unset-all` 掉 header **不够**——实测 2026-09-25 release PR：PAT 在 URL 里、header 也清了，那次 push 仍被算成 `github-actions[bot]`，新 head 上 13 个 run 全部挂起（含必需检查 `DCO / Signed-off-by`）。正解与 `auto-sync-prs.yml` 一致：checkout 加 **`persist-credentials: false`**，每次 push 自己带凭据——`AUTH_HEADER="AUTHORIZATION: basic $(printf 'x-access-token:%s' "$PAT" | base64 -w0)"` + `git -c http.extraheader="$AUTH_HEADER" push origin …` |
| release PR 的 DCO / audit 永远红 | release-please 生成的提交默认**不带 `Signed-off-by:`**，而 DCO 是硬门禁 → 每个 release PR 必红。`release-please-config.json` 顶层的 `signoff` 必须是**字符串** `"misakanet-bot <bot@misakanet.dev>"`（PR #1628 + `03f66f86d`）。⚠️ **不要**写成 `true`：schema 里那个 `"signoff": true` 是 JSON Schema 的**布尔子模式**（"任意值合法"），不是推荐值；填 `true` 会让 main 上每次 push 都 `release-please failed: The format of 'true' is not a valid email address with display name`（连挂四次）。改完这个文件**立刻看它自己的下一次运行**。临时救急可在 PR 里评论 `/fix-dco`（同仓 PR 会 rebase --signoff 后 force-push） |
| 贡献者排行榜不更新：Workers Logs 里没有 `[leaderboard]` 成功行，或出现 `[leaderboard] failed` | 排行榜已不由 workflow 维护（`leaderboard-watch.yml` 于 2026-10-15 删除，#1919），现在由 Worker 的每日 cron（`workers/wrangler.toml` 的 `17 3 * * *`）自己算、自己写 D1，**失败只进日志**：`refreshContributorLeaderboard` 返回摘要而不抛错，外层 `.catch` 只打一行，所以 CI 全绿而 `GET /api/leaderboard/state` 停在旧值。**三种形状分开看**：① 一行 `[leaderboard]` 都没有 → cron 被 `hasDurableStore(env)` 挡住（既无 `MISAKANET_D1` 绑定也无 `MISAKANET_KV`），它连跑都没跑；② `[leaderboard] failed <message>` → 抛错，`message` 一般是 GitHub GraphQL/REST 的 `HTTP <status>` 或超时；③ `[leaderboard] {"ok":false,...}` → 返回的失败摘要，即 `REGISTER_TOKEN not configured` 或 `computed an empty leaderboard`。**查两样东西**：`REGISTER_TOKEN`（GitHub PAT，需 `issues:write`——它既是走 commit/PR 历史的凭据，也是榜首换人时开 issue 的凭据，缺失时整轮直接返回）和 D1 绑定 `MISAKANET_D1`；正常形状是 `[leaderboard] {"ok":true,"entries":N,...}` |
| 每日 `update-lessons.yml` 在 `Commit and push` 步骤失败：`refusing to allow a GitHub App to create or update workflow ... without \`workflows\` permission` | 该 job 的提交里含 `.github/workflows/**` 文件。`GITHUB_TOKEN` **永远**没有 `workflows` 权限（设计如此），所以"用 bot 维持 workflow 文件里的某个值"必然在值变化的那天炸——而且整个重新生成都会被丢弃。修法：把值从 workflow 里搬走，改成运行时读（如 `docs/_lessons_count.txt`，见 `pr-thank-you.yml`），或给该 job 换带 `workflows` 权限的 PAT/App（属安全决策）。计数 SSOT 已把这个文件从注册表移除并写明原因 |
| 站点课程页/主题页缺失或计数陈旧（例：`docs/topics/contrib` 写 176、实际 330） | `python3 scripts/build_lesson_pages.py --check` 看清单，再跑一次不带 `--check` 的生成。生成物由每日 job 维护；**不要手改** `docs/lessons/`、`docs/topics/**`、`docs/sitemap.xml`（`docs.yml` 的 push 门禁会红）；Stage 4 迁移期这些生成物仍保留，Stage 5 删除/改构建生成 |
| **只加了 lesson 的 PR** 上 `test_repo_pages_match_the_index` 红，报 `generated pages drifted from data/lessons.json`，且点名的是**这个 PR 刚加的那几篇**页 | **不是页面漂移，是测试在写仓库**（2026-09-26 查明）：`tests/test_frontmatter_writers_agree.py` 把 `git push` 打桩成 `returncode=0`，而 `queue_lesson.write_lesson` 的**成功分支**会 `from update_lessons_json import main` 重建 `data/lessons.json`（并连带刷新 20+ 个受管计数面，实测一次套件跑完改写 **25 个 tracked 文件**）。于是**后运行**的页面门禁拿被改写的索引去比对 → 11 个"漂移"路径；**只在 PR 新增 lesson 时出现**，而 CI 的字母序保证每次都会撞上。**别照报错跑 `build_lesson_pages.py`**——那会把索引里根本没有的课程页提交上去，真因仍在。已修：生成器认 `MISAKANET_LESSONS_INDEX`（`conftest` import 期重定向，重定向时不同步计数面），`conftest` 另有逐测试的已发布面戳检查会点出**写入者**；`tests/test_no_test_writes_repo_data.py` 用 digest 锁住这两个方向 |
| 需要看某个脚本的用途 | `ls scripts/` + `<script> --help`；`scripts/doctor.py` 做整体自检 |
| 线上 `misakanet_search` 搜不到**今天刚合入的课**（但 `misakanet_get_lesson` 按 id 能取到）| **先看 `GET https://misakanet.org/api/search-index`**：`docCount` 是**已发布**的索引条数，`lastRefresh.corpusCount` 是**上一次刷新看到**的语料条数，两者不等就是「索引冻结」，`behindBy` 直接给出差值、`lastRefresh.reason` 给出原因（`storage write failed` = 行没写进去）。索引与语料都在一个 `kv_store` 行里，而 D1 单行上限 **2 MB**（实测生产形状的 rich 索引 1.63 MB ≈ 86% 上限），KV 兜底自 2026-09-22 起预算耗尽 → 写失败时**旧索引继续服务**、`builtAt` 冻结，而 `stale` 仍为 `false`（阈值 20 小时）。2026-09-26 实测：`docCount 411 / builtAt 08:16Z` 对 D1 里 417 篇。已改：索引 gzip+base64 存（1.63 MB → 0.24 MB），刷新结果写进**独立的** `worker_search_index_health` 行并作为 `lastRefresh` 暴露——诊断不能存放在「会写失败的那一行」里 |
| 站点/README 上的课程数对不上（例如 meta description 写 435、实际 378） | 跑 `python3 scripts/sync_lesson_count.py --check` 看漂移清单，再跑不带 `--check` 的同一命令修好。若某条报 `matched 0× ... The sentence was reworded`，说明受管句子被改写：改文件或更新脚本里的 `SITES` 注册表——**不要**把该行删掉当成"没事"（旧机制就是这么静默失效的，见脚本 docstring） |
| **免费档配额：先撞哪面墙，不是看数字大小** | 两套账：Workers **100,000 请求/天**（账号级，UTC 午夜重置）；D1 **500 万行读/天 + 10 万行写/天**。相除得 **50 行/请求** —— 平均每请求读到 50 行以上就**先撞 D1 读**；10 万写/天恰好等于**每请求 1 行写**。D1 超限是 **Worker 内部报错**（文档原话 "you will not be able to run queries against D1"），**fail open 救不了这一层**。本仓历史上最先爆的反而是**更小**的那个：KV 免费档只有 **1,000 次「写到不同 key」/天**（2026-09-12 `misakanet_register` 的 `KV put() limit exceeded`，见下一节）。**怎么读**：控制台 → Workers & Pages → `misakanet-register-proxy` → Metrics（请求/错误），以及 **D1 → misakanet-db → Metrics → Row Metrics**（行读/行写）；两个数各自除以请求数，就知道哪面墙先到。**`/api/lessons` 现有 120 秒边缘缓存**（`caches.default` + `Cache-Control`，`workers/lessons-cache.test.mjs` 钉住），压的就是 D1 行读 |
| **超限之后：fail open 还是 fail closed** | Workers 路由可设 fail mode（[Limits § Daily requests](https://developers.cloudflare.com/workers/platform/limits/#daily-requests)）：**fail open = 绕过 Worker**（当作没配 Worker），**fail closed = 返回 1027 错误页**；1027 就是免费档日请求超限。**fail open 只改观感、不改容量**：`misakanet.org` 上还有 assets Worker，`/api/*`、`/mcp` 会落到它那里变成 404 —— API 照样不通。它在**控制台的路由上**，不在仓库里（`workers/wrangler.toml` 没有 `routes`，`cloudflare/api-schemas` 里也搜不到 fail-mode 字段）—— **改完把路由与 fail mode 记回仓库**，否则没人能评审它 |
| 需要看 worker 线上错误 | 用 `cf_mcp_auth.py` 拿 CF 凭证（`--refresh` 可无浏览器续期）→ Cloudflare observability MCP 查。**2026-10-02 起 register-proxy 也有日志了**（`workers/wrangler.toml` 的 `[observability] enabled = true`）：在此之前它是唯一没有日志的 worker，却是承载全部动态流量的那个 —— 实测同一次 MCP 查询里 `misakanet-web` 有数据、它**零条**，于是容量问题在账号内也回答不了。免费档 **200,000 日志事件/天**、保留 3 天，当前 ~14,000 请求/天；逼近时先降 `head_sampling_rate`，再关 `invocation_logs`。⚠️ observability 是**日志**（查询窗口最长 7 天），**请求数 / 行读写的权威来源仍是控制台 Metrics** |

### 计数器：KV → D1（2026-09-13，#1647–#1649）

**为什么迁**：Cloudflare KV 免费档的限额按「每天写入的**不同 key** 数」计（1,000），而**同一 key 重写是豁免的**。
所以"每次调用都要新 key"的路径最先死——2026-09-12 线上实测：`misakanet_register` 报
`KV put() limit exceeded for the day.`，而同一时刻 cron 的索引重写却成功（索引 key 当天已存在）。
注册每次要写两个新 key（`node:<id>`、`mcp_token:<token>`），而**计数器在抢同一份额度**。

**现在的分工**

| 数据 | 去哪 | 说明 |
|---|---|---|
| 反爬突发窗口（每地址每分钟）、signal 限流 | **D1** `counters`（`scope='rate_read'` / `'signal_rate'`） | 单条原子 upsert，取代 KV 的 read-modify-write（旧实现存在并发下双读同一值）。**注意口径**：匿名读自 2026-09-18 起**不限次数**，这里限制的是突发、不是配额（旧文档写的「5 次/天/IP」已过期） |
| 未命中查询（gap 遥测） | **D1** `counters`（`scope='gap'`） | 原来每个不同查询一个新 key，是**最后一个无界来源** |
| 流量计数 | **KV**（`traffic:<class>:<date>`） | **有界**（每天每类几个 key），迁移无收益，刻意不动 |
| 注册节点/token、intake、pair 等 | **KV** | 这些是要**保护**的对象，不是要迁的计数器 |
| 代理缓存 | KV（TTL 300s） | 同一 key 重写，不吃新 key 额度 |

**回退**：D1 未绑定或出错时，`bumpCounter()` 回退到 KV，并**保留旧键名**（`rate:read:<ip>:<date>`、
`rate:signal:<ip>`）——回滚或未绑定部署看到的是同一批计数器。计数器失败一律 **fail open**（存储问题不该阻断读取），
并把失败计入 `/api/health` 的 `counters.failures`。

**怎么查（无需推理）**
```bash
# 只读、dispatch-only：打印各 scope 的桶数/总量/最后更新，并检查 rate_read/gap 是否有行
gh workflow run d1-counters-report.yml
# 应用 schema（幂等，只应用 workers/d1/schema.sql，不部署 worker）
gh workflow run apply-d1-schema.yml
```
`/api/health` 的 `counters` 是**每 isolate 的内存统计**：它能回答"这个 isolate 在用 D1 吗"，
不能回答"迁移生效了吗"——后者用上面那个 report。

**改 schema 时要记得**：`workers/d1/schema.sql` 与 worker 的 SQL 由不同机制改动（一个 workflow 应用、一个随代码部署），
`tests/test_d1_counters_schema.py` 会解析 schema 并断言 worker 用到的列都已声明——否则会以"请求路径上的运行期 SQL 错误"暴露。

## 5. 相关文档

- **CI 清点与加 CI 的判据**：`docs/maintainer/ci-inventory-first-principles-2026-10-17.md`
  （84 个 workflow 的逐文件实测清点、建议的保留/合并/移除/修，以及本节那条三问的来源）
- 使用方规则：`AGENTS.md`（§1–§5）+ `docs/agents/retrieval-and-contribution.md`
- 维护者流程：`docs/maintainer/intake-triage.md`（**修复后必须给报料者回执**）、
  `docs/maintainer/automation-lands-via-pr.md`（**自动化怎么把改动落到 main**：分支 → PR →
  auto-merge，含故障对照表与两个刻意不转换的 workflow）、
  `docs/maintainer/dist-branch-cutover.md`（**生成物搬去 `dist` 分支的切换手册**：逐路径的
  「谁读它」分类表、发布器机制、Cloudflare 控制台侧的人工步骤、验证与回滚、以及本次**没有**删除
  任何文件的理由）、
  `docs/maintainer/handoff-*.md`（逐轮交接与待办快照）
- **接手第一份**：`docs/maintainer/state-of-the-repo.md`（**可公开的仓库现状**：哪些自动化在飞、哪些等 owner 审批、门禁信任边界、积压形状、待 owner 拍板项、更新时机）
- 安全：`docs/agents/content-injection-defense.md`（威胁模型 + L1–L4 防护层）
- 架构与接口：`ARCHITECTURE.md`、`API.md`
