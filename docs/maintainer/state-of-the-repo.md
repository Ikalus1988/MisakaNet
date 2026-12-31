# 仓库现状（state of the repo）：一个**不在 gitignore 里**的交接面

> **这份文件为什么存在**：`docs/maintainer/handoff-*.md` 是逐轮交接与待办快照，但**最近几篇只存在
> owner 的机器上**（见 §1.4），所以"第二个人"接手时读不到当前在飞的东西、待决策项、门禁的信任边界。
> 这份文件把**可以公开**的那部分固定下来，敏感的部分（凭据线索、主机路径）继续留在本地 handoff 里。
> 背景：issue #2044；同类产物：`docs/maintainer/credentials-and-environments.md`（凭据放在哪个 environment）。

- **快照时间**：2026-12-17T15:38Z（未认证 GitHub API 读数；本轮后续调用触发未认证限流，数字取自限流前）
- **快照对象**：`main` @ `f336c6d490ef000295e6533183d53feccb84e12c`（2026-12-17T13:34:32Z）；
  `origin/data` @ `2fa89c6d634486808a269cbeb6641b9bc934b8cf`（2026-12-17T15:24:26Z）
- **可公开性**：本文件不含任何凭据值、不含任何本机路径或主机名、不含只存在于 owner 机器上的文件内容。
  §6 里的 `<your own credential>` 是占位符——**不要**把真值写进这份文件。
- **怎么用**：只看 §4（现在需要谁拍板）和 §2.1（哪些门禁可以信）就能接手一次值班；历史交接留在文末，
  不要当当前事实。
- **更新触发**在 §5；**所有数字的复现命令**在 §6，数字与命令不一致时**先信命令**。
- **历史**：文末保留 2026-09-22 / 2026-09-23 两篇会话交接原文；旧版 2026-09-22 当前状态快照见本文件
  git 历史。本文件已按 2026-12-17 的 `origin/main` 事实刷新。

## TL;DR (English)

- 97 workflow files on `main`; 46 carry a `schedule`; 7 declare `environment: release`, whose only
  required reviewer is the owner (`Ikalus1988`); 14 reference `secrets.SHELDON_PAT`; 4 use
  `pull_request_target`, and issue **#6192** reports every `pull_request_target` run failing at
  startup since 2026-12-03.
- `main`'s ruleset `23826057` (**`main: the deterministic gates`**, `active`, target `branch`)
  requires the five contexts `DCO / Signed-off-by`, `test (ubuntu-latest, 3.11)`,
  `test (windows-latest, 3.11)`, `gate`, and `audit` — `docs/ci-gates.md` is the single statement
  of the set, with the command that re-reads it from the ruleset.
- 8 runs were `waiting` at snapshot time, all `Publish @misaka-net/misakanet-setup` runs created
  2026-12-05T19:15:33Z → 2026-12-06T06:11:54Z. `approval-watch.yml` now watches runs that wait on
  `release` and updates a tracking issue (it never approves).
- Backlog at snapshot: **390 open issues / 3 open PRs / 2,718 closed issues / 2,678 merged PRs**;
  **26 branches**. Labels on open issues: `intake` 286, `question` 216, `ready` 28, `needs-ac` 18,
  `needs-human-review` 1. Last 100 merged PRs: `Ikalus1988` 96, `dependabot[bot]` 3, one other.
- This document is a snapshot. Re-measure with §6, do not trust a stale number.

---

## 1. 什么在自动跑，什么在等人

### 1.1 不需要人就会发生的（推 main / 定时 / 事件触发）

`main` 上共 **97 个 workflow 文件**（`.github/workflows/*.yml`），其中 **46 个**带 `schedule`
（2026-12-17 测量；数量会随新增 workflow 漂移，复现见 §6）。带定时的主要有：

- **数据/站点**：`update-lessons.yml`、`sync-d1.yml`、`build-feed.yml`、`sync-question-answers.yml`、
  `publish-dataset.yml`、`d1-backup.yml`、`nightly-mirror-consistency.yml`、`update-badges.yml`。
- **监控/值守**：`approval-watch.yml`、`pr-audit-watch.yml`、`seo-watch.yml`、`site-health.yml`、
  `ttfb.yml`、`deploy-freshness.yml`、`dsh-client-e2e.yml`、`workers-builds-watch.yml`、
  `registry-drift-watch.yml`、`portfolio-drift-watch.yml`、`guarded-repository.yml`。
- **分诊/内容流程**：`auto-accept-answers.yml`、`auto-merge-sweep.yml`、`auto-sync-prs.yml`、
  `intake-batch-convert.yml`、`intake-salvage-digest.yml`、`intake-review-band.yml`、
  `decision-queue-digest.yml`、`stale.yml`、`claim-enforcer.yml`、`question-autopilot.yml`、
  `consolidate-question-clusters.yml`、`lesson-authors.yml`。
- **质量/安全**：`codeql.yml`、`dependency-vuln-audit.yml`、`external-asset-integrity.yml`、
  `field-report-schema.yml`、`gate-mutation-audit.yml`、`provenance-gate.yml`、`check-documented-gates.yml`、
  `heartbeat.yml`、`misakanet-setup-ci.yml`（仅 drift 作业在定时触发时跑，其余矩阵跳过）。

除定时之外，**推 main 就会自己动**的主要有：`deploy-worker.yml`（worker 路径变化时，走 `worker-deploy`
环境，无必需审批人——审批已前移到合并前的 5 条必需检查，见 workflow 注释 2026-12-06）、Cloudflare
Workers Builds（git 集成，任何 push 都会跑并留下 `Workers Builds: misakanet-web` check）、
`release-please.yml`、`auto-sync-prs.yml`、`docs.yml`（GitHub Pages）、`codeql.yml`、
`guarded-repository.yml`、`sync-d1.yml`、`update-badges.yml`。

PR / issue 事件上自己动的：`auto-merge-docs.yml`（`pull_request_target` + 标签）、
`auto-merge-lessons.yml`（`pull_request` + 标签）、`pr-audit-watch.yml`、`intake-auto-review.yml`、
`issue-intake-triage.yml`、`pr-shape.yml` / `pr-shape-notify.yml`、`newbie-welcome.yml`、
`approval-watch.yml`（`workflow_run: [requested]`）等。

### 1.2 environment、审批人与当前等待

2026-12-17 公开 API 读到的 environment 共 **7 个**：`automation`、`copilot`、`github-pages`、
`npm-release`、`pypi`、`release`、`worker-deploy`。**只有 `release` 配了 required reviewer
（`Ikalus1988`）**；`automation` / `github-pages` / `npm-release` / `release` / `worker-deploy`
有 branch policy，`copilot` / `pypi` 未列出 protection rules。

| environment | 使用它的 workflow（按 `environment:` 行测到） | 保护（公开 API 读数） |
|---|---|---|
| `release` | `apply-d1-schema.yml` · `cf-diagnostics.yml` · `d1-bootstrap.yml` · `d1-counters-report.yml` · `fatal-guard-publish.yml` · `intake-pipeline-test.yml` · `misakanet-setup-publish.yml` | branch policy + required reviewer `Ikalus1988` |
| `automation` | `auto-accept-answers.yml` · `d1-backup.yml` · `heartbeat.yml` · `lesson-authors.yml` · `misakanet-setup-publish.yml` · `publish-dataset.yml` · `question-autopilot.yml` · `sync-d1.yml` · `sync-question-answers.yml` | branch policy，无审批人 |
| `npm-release` | `misakanet-publish.yml` | branch policy，无审批人（发布走 OIDC；见凭据文档） |
| `worker-deploy` | `deploy-worker.yml` | branch policy，无审批人（2026-12-06 从 `release` 拆出） |
| `pypi` | `release-pypi.yml` | 未列出保护规则 |
| `github-pages` | `docs.yml`（deploy job） | branch policy |
| `copilot` | 未测到 workflow 使用 | 未列出保护规则 |

**审批等待已经有可见通道，但仍在发生**：`approval-watch.yml`（`17,47 * * * *` 定时 +
`workflow_run: [requested]`）只报告等待/排队过久的 run，**从不批准**（`tests/test_approval_watch.py`
断言其覆盖所有 `environment: release` workflow 且无批准调用）。2026-12-17 读到 **8 个 `waiting`
run，全部是 `Publish @misaka-net/misakanet-setup`（分支 `misakanet-setup-v0.10.2` 及 `main`），
创建时间从 2026-12-05T19:15:33Z 到 2026-12-06T06:11:54Z**。为什么停在这里本快照未判定（需看
这些 run 的日志/审批记录；不要只看 run 数）。

`automation` 环境**故意没有审批人**：在 cron 上挂审批会让同步停摆；它的安全来自凭据作用域
（只做它需要的事），完整凭据表与政策见 `docs/maintainer/credentials-and-environments.md`。

### 1.3 走仓库级 PAT 与 `pull_request_target` 的链

**14 个 workflow** 出现 `secrets.SHELDON_PAT`：`adopt-pr.yml` · `auto-merge-docs.yml` ·
`auto-merge-sweep.yml` · `auto-sync-prs.yml` · `benchmark-workers-ai.yml` · `build-feed.yml` ·
`check-documented-gates.yml` · `d1-bootstrap.yml` · `fix-dco.yml` · `intake-batch-convert.yml` ·
`pr-checks.yml` · `pr-shape-notify.yml` · `release-please.yml` · `update-lessons.yml`。
（名字是公开的，它写在公开的 workflow 文件里；值不在仓库里。）

**4 个 workflow** 用 `pull_request_target`：`auto-merge-docs.yml` · `pr-merged-thank.yml` ·
`pr-thank-you.yml` · `pr-welcome.yml`。**注意当前故障**：issue **#6192（open）** 记录
`pull_request_target` 全仓自 2026-12-03 起 `startup_failure`（GitHub 侧问题；不要通过改
release-please 配置绕过，细节见最新 handoff）。这条意味着这几条自动化目前可能**存在但不产出**。

### 1.4 这造成的失效模式（点名，不是泛泛而谈）

1. **发布/部署仍可能停在人的审批上**。`release` 的必需审批人只有一个人，目前有 8 个
   `Publish @misaka-net/misakanet-setup` run 处于 `waiting`；`approval-watch.yml` 让等待可见，
   但不会替人批准。
2. **`pull_request_target` 链的全局故障（#6192）**：workflow 文件存在不等于它在跑；当前 4 条链
   可能全部在启动阶段失败。判据要看 run 的 conclusion 与产出（评论/合并是否真的发生），不要看
   文件存在或旧运行记录。
3. **PAT 缺失时是静默降级**：`auto-sync-prs.yml` 等在 `SHELDON_PAT` 为空时打 `::warning::` 然后跳过；
   warning 不是失败，"同步链停了"可以很久没有红灯。
4. **bus factor 可量化**：最近 100 个 merged PR 中 **96 个**是 `Ikalus1988` 提交，
   `dependabot[bot]` 3 个，其他 1 个（窗口为快照时刻的最近 100 个 merged PR）。环境审批人也只有
   `Ikalus1988`。
5. **交接文件**：`docs/maintainer/handoff-*.md` 在快照时仓库里有 **93 篇**且全部 tracked；
   最新为 `docs/maintainer/handoff-2026-12-16-vol69.md`。本轮未检查 owner 机器上的
   `.git/info/exclude` 是否有本地-only 版本。

---

## 2. 门禁在哪里，哪些值得信任

### 2.1 `main` 的必需检查（2026-12-17 公开 API 读取 ruleset `23826057`）

ruleset **`23826057`「main: the deterministic gates」**（`enforcement: active`，`target: branch`）
的 required status checks 上下文（**5 条**）：

```
DCO / Signed-off-by
test (ubuntu-latest, 3.11)
test (windows-latest, 3.11)
gate
audit
```

- **单一声明处**：`docs/ci-gates.md` 的 Hard Gates 表；`tests/test_check_documented_gates.py`
  用保存的 ruleset 响应与实表比对（并断言不能靠手写数量蒙混），`scripts/check_documented_gates.py`
  每周核对线上 ruleset。
- **来源**：`DCO / Signed-off-by` 与 `audit` 由 `pr-checks.yml` 上报（`audit` 跑全量测试 +
  DCO 审计 + secret 扫描 + lesson schema + worker `node --test` 套件 + coverage floor + field-report
  gate）；`test (ubuntu-latest, 3.11)` 与 `test (windows-latest, 3.11)` 来自 `ci-cross-platform.yml`
  （矩阵其余腿只报告、不阻塞合并）；`gate` 来自 `lesson-gate.yml`（刻意没有 `paths:` 过滤）。
- **本轮未核实的细项**：分支保护的其余字段（`enforce_admins`、PR review 要求、force push 等）需要
  认证 API，本轮未重读；ruleset 的 `bypass_actors` 在未认证读取里也没有可靠值，因此**不在此声称
  它为空或非空**。需要时用凭据复现 §6 的 ruleset/branch protection 命令。
- **已知副作用（历史记录，仍值得先看）**：`required_status_checks` 对直接 push 也生效，所以
  "跑完写回 main"的自动化必须走分支 + PR（`scripts/ci/land_change.py` 与
  `docs/maintainer/automation-lands-via-pr.md`）；判据是看受管表面最后一次真实提交时间，不是 run
  颜色。

### 2.2 PR 上会跑、但**不是**必需检查的门禁

| 门禁 | 工作流 | 跑什么 |
|---|---|---|
| `unit` / `e2e` / `pack` / `drift` | `misakanet-setup-ci.yml` | 安装器源码单测（`workers/misakanet-setup.test.mjs`，3 OS × Node 18/20/22）、打包 tarball 的 e2e 与 `--inject` 注入、以及 npm 已发布包与仓库的 drift 对比 |
| `lesson-gate` / `lesson-security` | `lesson-gate.yml` / `lesson-security.yml` | frontmatter 必填字段、标题重复、domain 白名单；危险命令与 `injection_scan.py --dir lessons` |
| `CodeQL` | `codeql.yml` | 安全查询 |
| `audit-shape` | `pr-shape.yml`（交付 `pr-shape-notify.yml`） | 把 diff/markdown 粘进源码、改动越出标题范围 |
| `pr-genius` | `pr-genius-check.yml` | 明确非阻断，只做评审参考（`pr-agent` 已于 2026-11-16 退役） |
| `PR Quality Gate` 等其余标签/提示类 | 各自 workflow | 只打标签/提示，不阻塞合并 |

**必需检查之外没有任何一条（advisory）阻塞合并。** 完整门禁表与失败示例在
`docs/agents/repo-operations.md` §2。

### 2.3 "绿了但什么都没验证"的历史与当前例子

- **历史（2026-09）**：`pr-genius-check.yml` 长期 1,459 runs / 0 评论（403 被吞）；`intake-bot-demo.yml`
  21,126 runs / 98.1% skipped；`arch-review.yml` 排期却从未跑过；根因都是"没有检查看运行数/产出比"。
  `guarded-repository.yml` 的每周 `automation-output-audit` 仍是本仓唯一会因自动化空转而变红的机制。
- **2026-12-01（#2074）**：`/api/health` 的 KV 面板曾把一个数字用于两个问题（isolate×key 写入尝试 vs
  按天不同键）；现在 `attempts_by_family` 与 `distinct_keys_by_family` 分开，门禁在
  `tests/test_kv_panel_and_families.py` 与 `workers/kv-write-family.test.mjs`。
- **当前例子（#6192）**：`pull_request_target` 全仓启动失败，说明"workflow 存在 + 旧 run 绿"不能
  证明今天还在产出；要以 run 结论与真实产出为准。
- **注入扫描只盖 `lessons/`**：CI 里唯一调用是 `lesson-security.yml` 的
  `python3 scripts/injection_scan.py --dir lessons`。`docs/` **不在扫描范围**，且本轮未重跑
  `--dir docs`（历史读数曾为 high，勿当新快照引用）。

### 2.4 所以现在哪些门禁可以信（诚实结论）

- **可以信的**：5 条必需检查（`DCO / Signed-off-by`、`test (ubuntu-latest, 3.11)`、
  `test (windows-latest, 3.11)`、`gate`、`audit`）——它们由 ruleset 强制，"没跑"会变成永久 pending
  而不是绿色伪装。`audit` 作业里的 worker `node --test 'workers/**/*.test.mjs'` 是必需的（注意引号），
  所以 worker 套件失败会真的拦住合并。
- **不能当作"全仓都验过"的**：矩阵里其余平台/版本腿只报告不阻塞；`docs/` 注入扫描不覆盖；
  `misakanet-setup-ci.yml` 只按路径触发（`packages/misakanet-setup/**` 等），且只直接跑
  `workers/misakanet-setup.test.mjs` 与 `workers/agent-autostart-hook.test.mjs`——包内
  `npm test` 还会跑 `packages/misakanet-setup/test/verify-offline.test.mjs`（纯离线 `--verify`
  三态/代理提示/钩子归属/幂等卸载测试），但该文件不在 workflow 的直接命令里，合并前需本地跑。
- **审批等待**：`approval-watch.yml` 负责报告等待（不批准）；当前仍有 8 个 setup publish run waiting，
  这是可行动的状态，不是"门禁坏了"。
- **`pull_request_target` 链**：#6192 未关闭前，不能信这几条自动化仍在运行。

---

## 3. 积压的形状（数字 + 口径）

2026-12-17T15:38Z 未认证 GitHub API 读数：

| 指标 | 值 | 口径 |
|---|---|---|
| open issues | **390** | `search/issues?q=repo:...+is:open+is:issue` |
| open PRs | **3** | `...is:open+is:pr` |
| closed issues | **2,718** | `...is:closed+is:issue` |
| merged PRs（累计） | **2,678** | `...is:pr+is:merged` |
| 远端分支 | **26** | `branches?per_page=1` 的 `Link` 头最后一页为 `page=26` |
| waiting runs | **8** | `actions/runs?status=waiting`，全部 `Publish @misaka-net/misakanet-setup`，最早 2026-12-05T19:15:33Z |

### 3.1 诚实拆分

- **open issue 标签（重叠，可多个）**：`intake` **286** · `question` **216** · `ready` **28** ·
  `needs-ac` **18** · `needs-human-review` **1**。口径是 `search/issues?...+is:open+is:issue+label:<name>`，
  在限流前逐个读数；`decision` 标签的读数因限流未取得，本轮不填。
- **最近 100 个 merged PR 作者**：`Ikalus1988` **96** · `dependabot[bot]` **3** · 其他 **1**。
- **`done_but_open.py`（"已完成但没说"）**：本轮未取得新读数（本地脚本运行超时/需要凭据）；
  历史结论与双向测试仍在仓库里，下次有凭据时重跑，不要把旧数字当今天的结果。
- **分支数已从 2026-09 的 304 降到 26**；清分支仍遵守"有开放 PR 的一律不碰"。

---

## 4. 只有 owner 或外部动作能推进的事（一行一个问题）

**当前公开可见的**（细节以最新 `docs/maintainer/handoff-2026-12-16-vol69.md` 与对应 issue 为准）：

1. **#6192（external / owner）**：`pull_request_target` 全仓 `startup_failure` 自 2026-12-03，需
   GitHub 侧处理；不要改 release-please 配置绕过。
2. **8 个 waiting 的 `Publish @misaka-net/misakanet-setup` run**： oldest 2026-12-05T19:15:33Z；
   需要 owner 在 `release` environment 上批准或确认这些 run 是否应取消/重跑（`approval-watch` 已让
   等待可见，但不会替 owner 批准）。
3. **B 端到端晋升卡真实数据（handoff vol69）**：隔离 2 条真实评论、晋升 0 条；手动
   `promote/recheck` dispatch 默认 dry-run，等合格志愿者答案。**不要造生产测试题/评论/确认，也不降阈值**；
   若要做受控测试先由 planner/owner 决定。
4. **SEO 单页实验（handoff vol69）**：`docker-compose-basics` 只加 `seo_title`/`seo_description` 覆盖，
   title/H1/slug/正文未动；等 14 天 CTR 观察后再决定是否扩展；**不建教程站、不批量铺开**。
5. **凭据/环境政策**：任何改 environment/凭据作用域的动作按 `docs/maintainer/credentials-and-environments.md`
   与 `tests/test_secret_scoping.py` 执行（例如 `worker-deploy` 与 `npm-release` 的边界不是可随意合并的
   workflow 改动）。

**旧条目不再列为当前待办**：2026-09-22 快照里的 §4 清单（Cloudflare token #1886、release PR #2020、
分支清理、v1 tag、第二维护者席位等）已过去近三个月，**不要把它们当作仍然有效**；需要时查对应 issue
与最新 handoff。文末的历史交接保留当时的记录。

> **维护规则**：每次更新本文（§5）时，把已经拍板或关闭的条目从这里删掉，把结论写成一行事实放进 §1/§2；
> 新条目从最新 handoff 与 `needs-human-review` 的 open issue 搬进来。

---

## 5. 这份文件怎么更新（否则它会变成第 4 个"看起来在维护"的物件）

**过期判据（可自检）**：顶部"快照时间"超过 **30 天**，或 §3 的数字与 §6 命令的输出不一致 → 视为**过期**，
不是"待更新"。一份写着旧数字的现状文档比没有更危险。

三个触发，按成本排序：

1. **每次 release**（`release-please` 的 PR 合并、tag 打上之后）：更新顶部快照行与 §3 数字表（跑 §6
   的只读命令，约 2 分钟）。
2. **每周一**，`guarded-repository.yml` 跑完后看 §4：有没有已拍板/新增的需 owner 动作。
3. **任何带 `workflow-change` 标签的 PR 合并时**（门禁/环境被动过）：同步更新 §1.2、§1.3、§2.1、§2.4；
   改门禁而不改地图，等于让下一个人按错误地图操作。

**故意不写的**：每天变的东西（课程数、节点数、下载量）——那些有各自 SSOT 门禁与专门报告；写进来只会加速腐烂。
本文件只留**接手一次值班需要知道的**。

---

## 6. 复现本文所有数字

用**你自己的**只读凭据（例如 `gh auth token` 的输出）导出到环境变量；未认证请求额度很低（本轮后续
调用已触发限流，所以 §3 的数字取自限流前）。**不要**把凭据写进本文档或任何提交。

```bash
export GITHUB_TOKEN=<your own read-only credential>
API=https://api.github.com/repos/Ikalus1988/MisakaNet

# §1.1 工作流数量 / 定时数量 / release environment 使用数 / PAT 引用数 / pull_request_target 数
# （在干净 main 检出里跑；本地未合并 workflow 改动会让数字多出 1–2 个）
ls .github/workflows/*.yml | wc -l
grep -ln '^  schedule:' .github/workflows/*.yml | wc -l
grep -ln '^\s*environment:\s*release\s*$' .github/workflows/*.yml | wc -l
grep -ln 'secrets\.SHELDON_PAT' .github/workflows/*.yml | wc -l
grep -ln '^  pull_request_target:' .github/workflows/*.yml | wc -l

# §1.2 environments 与保护规则（公开端点可读；保护细节可能需要认证）
curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" "$API/environments" \
  | python3 -c 'import json,sys;[print(e["name"], [(r.get("type"), [x.get("reviewer",{}).get("login") for x in r.get("reviewers",[])]) for r in e.get("protection_rules",[])]) for e in json.load(sys.stdin)["environments"]]'
curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" "$API/actions/runs?status=waiting&per_page=20" \
  | python3 -c 'import json,sys;d=json.load(sys.stdin);print("waiting:",d["total_count"]);[print(" ",r["name"],r["head_branch"],r["created_at"]) for r in d["workflow_runs"]]'

# §2.1 必需检查（原文）+ 分支保护
curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" "$API/rulesets/23826057" | python3 -m json.tool
curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" "$API/branches/main/protection" | python3 -m json.tool

# §3 积压
for q in is:open+is:issue is:open+is:pr is:closed+is:issue is:pr+is:merged; do
  curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" \
    "https://api.github.com/search/issues?q=repo:Ikalus1988/MisakaNet+$q&per_page=1" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin)["total_count"])'
done
for label in intake question ready needs-ac needs-human-review decision; do
  QString=is:open+is:issue+label:$label
  curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" \
    "https://api.github.com/search/issues?q=repo:Ikalus1988/MisakaNet+$QString&per_page=1" \
    | python3 -c 'import json,sys;print(json.load(sys.stdin).get("total_count"))'
done
curl -sSI -H "Authorization: Bearer $GITHUB_TOKEN" "$API/branches?per_page=1" | grep -i '^link:'
python3 scripts/done_but_open.py
curl -sS -H "Authorization: Bearer $GITHUB_TOKEN" \
  "https://api.github.com/search/issues?q=repo:Ikalus1988/MisakaNet+is:pr+is:merged&sort=updated&order=desc&per_page=100" \
  | python3 -c 'import json,sys,collections;print(collections.Counter(i["user"]["login"] for i in json.load(sys.stdin)["items"]).most_common(6))'

# §1.1 数据面
git log -1 --format='%H %cI' origin/main
git log -1 --format='%H %cI' origin/data

# §2.4 注入扫描的实际覆盖面（CI 只跑 --dir lessons；--dir docs 不在门禁里）
grep -rn 'injection_scan' .github/workflows/
python3 scripts/injection_scan.py --dir docs | tail -3
```

**本次快照的实际输出**（2026-12-17T15:38Z 前后，限流前）：workflows **97** / schedule **46** /
release **7** / SHELDON **14** / pull_request_target **4**；`waiting` **8**（全部
`Publish @misaka-net/misakanet-setup`，最早 `2026-12-05T19:15:33Z`）；open issues **390** / open PRs **3** /
closed **2,718** / merged **2,678**；分支 **26**（`link` 最后一页 `page=26`）；最近 100 个 merged PR 作者
`Ikalus1988 96` · `dependabot[bot] 3` · 其他 1；open issue 标签：`intake 286` · `question 216` ·
`ready 28` · `needs-ac 18` · `needs-human-review 1`；ruleset `23826057` active/branch，必需上下文
`DCO / Signed-off-by`、`test (ubuntu-latest, 3.11)`、`test (windows-latest, 3.11)`、`gate`、`audit`；
environment 列表与 reviewer 见 §1.2。主分支 `f336c6d49` @ 2026-12-17T13:34:32Z；`origin/data`
`2fa89c6d6` @ 2026-12-17T15:24:26Z。线上 MCP `serverInfo.version` 3.30.0 见 `handoff-2026-12-16-vol69.md`
（本次未重测）。

---

## 附：历史交接（2026-09-22 / 2026-09-23，保留原文；下一次先读最新 `handoff-2026-12-16-vol69.md`）

## 附：2026-09-22 会话交接（下一次先读这里）

**本轮完成**：8 个 PR 合并（#2032 #2039 #2047 #2049 #2051 #2052 #2053 #2054）；战略审视的 7 条建议全部拆成
issue（#2040–#2046）并**全部落地**；main 的必需检查从 **0 条**变为 **3 条**（`DCO / Signed-off-by`、
`test (ubuntu-latest, 3.11)`、`gate`），ruleset `23826057`，**无人可绕过（包括 owner）**。

**新增的机制（用之前先读它们自己的文档）**
- `scripts/done_but_open.py` —— 找出"工作已在 main 上、issue 仍开着"的 intake。
- `scripts/ci/check_field_reports.py` —— field report 的 8 条结构规则（FR1/FR2 全语料，其余只门禁改动文件）。
- `scripts/bounty_claim.py` —— 悬赏认领四个判定；`ok` **绝不评论**（`__post_init__` 不变量）。
- `scripts/gate_mutation_audit.py` —— **每个 PR + 每周**变异抽查；**门禁在变异下仍绿 = 审计失败**。
- 里程碑 `v2.36` / `v2.37` / `later`（无 due date，绑定 release-please 的既有节律）。

**未决（需要 owner）**：`#1886`（Cloudflare token，已挂起）、`#2020`（release PR，`mergeable_state: blocked`）、
§4 的 12 项决定、`#1544`（赏金归属）、`#2056`（提问→反馈的 MCP 收件箱：是否做成 keyed inbox）、
`#2057`（注册页文案与节点计数的定位）。

**已知脆弱点（未修）**
- `docs/` **不在**注入扫描范围内（CI 只扫 `lessons/`），main 上有 4 处 high。
- **每个新 workflow 必须同时加它自己的 `docs/CI.md` 行，且只加自己的**（本轮我踩过两次：带了别的工作流的行；
  修正提交的分支因 422 没动而我的脚本仍打印"corrected"——两次都是"报告了没发生的事"）。
- `sync_lesson_count.py --check` 与 `injection_scan.py` 尚未纳入变异抽查（#2045 文档里列为下一步）。
- `install_misakanet_agent.py` 的 `--home` 默认值仍在解析参数时调 `Path.home()`（同一隐患，无测试覆盖）。

**收尾纪律（本轮教训，值得写进 SOP）**：我三次中止或回滚了自己的改动，原因都是**证据不足**而不是难度——
一个只改默认文本、会被 i18n 覆盖的文案编辑；一个声称成功但分支没动的推送；一个括号不匹配什么都没推的脚本。
**"看起来改了"与"确实改了"之间的差距，就是本会话一直在拆的那个病。**

**队列现状**：开放 PR 约 10（多为外部悬赏投稿）；≤1 小时的行动项约 26 条；课程类必须**攒批**后
**一次**重生成（`lessons/**` 共享生成物，一课一合会让每个 PR 都触发一次重生成）。

---

## 附：2026-09-23 会话交接（下一次先读这里）

**本轮落地**：#2069（`done_but_open` 的引用判据：裸数字 → 必须有形状）· #2065（注册页文案与 i18n）·
#2064（row-id 门禁不再扫文件系统）· #2072（补记 npm 2.34.0 的三行版本号）。
**在飞**：#2070（首页"注册记录"标签 + 客户端列表从安装器派生 + 未知类型不再显示成 Hermes）·
#2071（traffic 写入从 KV 搬到 D1 计数器，冷 isolate 不再首次请求就 flush）。
**新 issue**：#2066（纯模板 bounty PR 的机械判据）· #2073（ruleset 与回写 main 的冲突）·
#2074（KV 面板分不清"操作数/不同键"，含 10 分钟判定实验）· #2075（仍按不同键无界的家族）。

**本轮更正了本文自己的两处错**（都已在正文改掉，留痕在此）：
1. §2.1 写的"只有两条必需检查"是快照过时（`gate` 已加入，现在是三条，且 `bypass_actors: []`）；
2. §3.1 写的"4 条 open issue 的工作已经在 main 上"是**检测器误报**，真实是 **1 条**（#1555）——
   另外三条是裸数字匹配到了别人 URL 里的号码和年份。**这条值得记住：一个把误报当事实写进现状文档的
   工具，比没有工具更危险**；修完之后它才重新可信。

**KV（#1890）诊断被推翻**：面板里的 `traffic: 1,342` 是 **(isolate × key) 写入尝试**，不是不同键；
一次真实命名空间快照（685 键）里 `traffic:` 只有 **64 个**（= 4 类 × 16 天）。真正花掉额度的是
**每个冷 isolate 的第一次请求就 flush**（`trafficFlushedAt` 从 0 开始），约 1,300 次 PUT/天打在 4 个键名上。
#2071 把它改走 D1 计数器后，预期降到 0。**要不要付 $5/月，先看 #2074 的判定实验，不要先付。**

**新发现的门禁反噬**：`required_status_checks` 规则**对直接 push 也生效**，而 `bypass_actors: []` →
所有"跑完写回 main"的 workflow 都被拒。第一个撞上的是 npm 发布的记账步骤（**包发布成功、记账失败**，
run 于是显示红——"红"与"没发出去"在这里不是一回事）。受影响的还有每日的计数镜像、课程索引与徽章。
判据：**看受管表面最后一次真实提交的时间，不要看 run 的颜色**（#2073）。

**仍需 owner**：批准 #2071 的 worker 部署（`release` 环境）· 决定 #2073 走"自动化 bypass"还是"改成开 PR" ·
#2074 的判定实验窗口（UTC 00:00 之后）· 以及 §4 那张仍在等待的清单。

**未修的脆弱点（本轮更新）**：`docs/` 仍不在注入扫描范围内。
（原列在此的"`done_but_open.py` 没有任何 workflow 调用它"已于 2026-09-25 修掉，见 §3.1。）
