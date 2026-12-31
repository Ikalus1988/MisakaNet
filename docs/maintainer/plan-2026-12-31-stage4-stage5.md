# Stage 4 / Stage 5 执行计划（2026-12-31）

> 决策真源：`docs/maintainer/decision-2026-12-27-d1-sole-source.md`（阶段 4/5 定义与 owner 决策）。
> 前置状态：阶段 3 #1–#8 已合并并留证（`docs/maintainer/plan-2026-12-30-stage3-d1-readers.md` §0.1、
> `docs/maintainer/evidence-2026-12-31-stage3-closeout.md`）；`CORPUS_FREEZE=1` 保持。
> **本计划只写方案，不改代码、不删 `lessons/`、不在 Stage 5 之前停 `sync-d1` 的 Git 语料源。**
> Stage 4 先实施并验收；Stage 5 以单独 PR 落地（含 `lessons/` 删除与 `sync-d1.yml` 处置，满足 G5）。

## 0. 当前入口与硬约束（2026-12-31 现查）

- **冻结开关**：`CORPUS_FREEZE=1` 同时挡住 8 个 workflow（`sync-d1.yml`、`update-lessons.yml`、
  `build-feed.yml`、`publish-dist.yml`、`intake-batch-convert.yml`、`auto-merge-lessons.yml`、
  `auto-draft.yml`、`lesson-gate.yml` 相关路径）。其中 `publish-dist.yml` 已改为临时构建直接部署、
  不写 Git；`sync-d1.yml` 仍带每日 `03:00 UTC` cron 与 `paths: ["lessons/**"]`，解冻即可能把 Git
  旧版 upsert 覆写 D1 审核写入。
- **防回流缺口（必须先补）**：`.github/workflows/lesson-gate.yml` 的 `tj-actions/changed-files`
  只列 `lessons/**/*.md`，漏掉顶层 `lessons/*.md`（后面的 `classify` diff 已同时列
  `lessons/**/*.md` 与 `lessons/*.md`）。阶段 4 先补 `files:` 两行并加回归测试。
- **已存在但需收尾**：`scripts/lesson_gate_server.py`、`scripts/d1_revisions.py`、
  `tests/d1_snapshot_fixture.py` / `tests/d1_publish_fixture.py` 已存在；阶段 2 生产审核/发布链已走
  D1，阶段 4 不再重做，只做依赖 Git 语料的 CI/工具/文档剥离。
- **Git 语料派生面仍在 main 跟踪**（`git ls-files` 2343 条 `lessons/`、`docs/lessons/`、`docs/topics/`）：
  - `DIST_ONLY`（`scripts/ci/check_dist_diff.py`）：`docs/lessons/**`、`docs/topics/**`、
    `docs/sitemap.xml`、`docs/_redirects`、`docs/.generated-pages.json`、`docs/data/lessons.json`、
    `docs/data/lessons-lite.json`；
  - `MAIN_SIDE`：`data/lessons.json`、`data/okf/lessons.jsonl`、`docs/index.html`、`docs/llms.txt`、
    `docs/.well-known/llms.txt`、`docs/llms-full.txt`、`docs/_lessons_count.txt`、`lessons/index.md`、
    `tests/fixtures/ranking-snapshot.json`、`data/public-vocabulary.json`、`docs/trust-semantics.md`；
  - 文档入口 `CONTRIBUTING.md` 仍把 `lessons/**` PR 写成贡献路径（第 66 行附近）；`docs/agents/`
    与 `AGENTS.md` 需逐处核对迁移提示。
- **测试与真实语料耦合**：`tests/conftest.py` 会在导入时从仓库 `lessons/` 构建 D1 snapshot fixture；
  约 94 个 `tests/*.py` 命中 `lessons/` 字面量（实施前用清单脚本精确列出）。Stage 4 必须把这些
  依赖拆成合成 fixture 单测，只保留显式、非必需的线上语料集成检查，且 fixture 显式断言非空。
- **G4/G5 不变**：G4 三处已在阶段 3 切完；**G5**：删除 `lessons/` 必须同 PR 改/删
  `sync-d1.yml` 的 `paths: lessons/**`（否则每日 `sync-d1` 因缺目录 exit 3 变红）。Stage 5 之前不
  删 `lessons/`、不删 `data/lessons.json` / `docs/data/lessons-lite.json` 依赖的生产兜底，不关备份/演练。

## 1. Stage 4：CI / 工具 / 文档（不动语料、不解除冻结）

### S4-1 防回流入口与 `lesson-gate` 路径补齐

- 范围：
  - `lesson-gate.yml` 的 `changed-files` `files:` 同时列 `lessons/**/*.md` 与 `lessons/*.md`；
  - 回归测试覆盖顶层 `lessons/<name>.md` 也会被入口守卫拒绝（现有
    `tests/test_lessons_pr_entry_closed.py` 扩展）；
  - 额外检查：任何 PR 重新引入 `lessons/` 或内容派生产物（阶段 5 清单）时给出明确拒绝（先以
    测试/非阻断提示起步，Stage 5 改为硬门禁，避免提前误伤仍在迁移的工作流）。
- 验收：新增/修改 `lessons/*.md`（含顶层）的本地 fixture 测试返回拒绝；`pytest tests/test_lessons_pr_entry_closed.py`
  通过；workflow 形状测试通过。
- 回滚：revert 该 workflow/测试改动；不影响生产。

### S4-2 测试 fixture 拆分（去掉 Git `lessons/` 隐式真源）

- 范围：
  - 盘点 `tests/` 对仓库 `lessons/` / `data/lessons.json` / `docs/lessons/**` 的依赖，按
    `scripts/ci/check_dist_diff.py` 的 owner 归属分组；
  - `tests/conftest.py` 改为从合成 fixture（`tests/d1_snapshot_fixture.py` /
    `tests/d1_publish_fixture.py`）构建 D1 snapshot，不再以仓库 `lessons/` 为默认输入；任何
    fixture 为空时显式 `assert` 非空（fail-closed，防止“空语料也全绿”）；
  - 必须读取真实语料的检查改为显式 opt-in 集成测试（例如环境变量/独立 pytest marker），默认
    offline 套件在无 `lessons/` 的 checkout 也能通过；
  - `tests/fixtures/ranking-snapshot.json` 与计数/评分基线改为由合成 fixture 确定或由生成器显式
    对齐，不依赖 Git 语料漂移。
- 验收：在**临时副本/沙箱**里把 `lessons/` 移走后跑默认测试矩阵通过（至少 `tests/` 全量 offline
  子集 + `node --test` 相关 worker 测试）；fixture 非空断言有测试覆盖；`check_dist_diff.py main-side`
  通过（若仍保留 main 生成物）；不留下 `lessons/` 变动或未跟踪文件。
- 回滚：保留旧 conftest/fixture 路径（revert PR 即可）；不改生产数据。

### S4-3 `lesson-gate` 服务端化收尾与 CI 职责收口

- 范围：
  - 确认服务端评估 `scripts/lesson_gate_server.py` 的门禁分类与 owner 裁决一致（硬阻断不可
    override / 可 override 仅 owner + 审计 / `provenance_network` 仅提示 / 缺失配置 fail-closed），
    现有 parity 测试继续通过；
  - 停用只服务 `lessons/` Git PR 流程的 CI 逻辑（`lesson-gate.yml` 中的 Git 语料质量门分支、
    `ci_only_unported` shell 正则路径、依赖 `lessons/` 的生成器校验），保留必填 `gate` 状态检查
    的“始终报告”行为与迁移/防回流提示；
  - 不在服务端评估里新增网络或 git 调用。
- 验收：`tests/test_lesson_gate_server_parity.py`、相关 revisor 测试通过；workflow 形状/必填检查
  测试通过；PR 无 `lessons/` 时 `gate` 仍正常报告 success + 说明。
- 回滚：revert workflow/脚本改动；生产审核链不受影响。

### S4-4 文档与贡献入口更新

- 范围：
  - `CONTRIBUTING.md`：删除 `lessons/**` PR 作为贡献路径的说明，改为 `misakanet_write_lesson` /
    `submit_intake` → GitHub issue 人审 → D1 发布；保留应急说明（只读/反馈/许可）；
  - `AGENTS.md`、`docs/agents/retrieval-and-contribution.md`、`docs/agents/repo-operations.md`、
    `docs/CI.md`：同步“仓库不再分发课程 / `lessons/` 只读 archive 至阶段 5 删除 / 写入冻结与解冻
    流程”；
  - 更新 `docs/maintainer/decision-...` 或新增迁移说明链接，避免旧文档误导贡献者。
- 验收：相关文档/链接测试通过；`grep -rn "lessons/\*\*" CONTRIBUTING.md AGENTS.md docs/agents/`
  不残留贡献路径承诺（迁移说明除外）；新的贡献 runbook 可从 MCP 入口一路走到审核发布。
- 回滚：revert 文档改动。

### S4-5 冻结解耦与 `sync-d1` 退役前置（不动生产语料）

- 范围：
  - 拆分 `CORPUS_FREEZE` 的两种语义：**Git→D1 写回冻结**（`sync-d1.yml`、`update-lessons.yml`、
    `build-feed.yml`、`intake-batch-convert.yml`、`auto-draft.yml`、`auto-merge-lessons.yml`）与
    **D1→站点发布**（`publish-dist.yml` 已不写 Git，可在写回冻结期间独立运行）；用独立变量/守卫
    表达，保持 default fail-closed；
  - 为 `sync-d1.yml` 的 Stage 5 退役做准备：确认 schema 应用能力仍由 `apply-d1-schema.yml`（或
    迁出的只读/运维步骤）覆盖，列出退役后仍需要的 D1 健康检查/备份断言；
  - 形状测试覆盖：冻结时写回任务仍被挡，`publish-dist` 的发布条件不被写回冻结误挡；解冻窗口/
    回滚开关明确。
- 验收：`tests/test_corpus_freeze.py` 等形状测试扩展通过；默认生产变量下不产生任何 Git→D1 写入；
  `publish-dist` 在写回冻结下可安全运行且不写 main（临时构建路径）。
- 回滚：恢复单一 `CORPUS_FREEZE` 守卫/revert 变更；`CORPUS_FREEZE=1` 保持可一键停全部写入与发布。

### S4-6 Stage 4 出口检查

- 默认 offline 测试矩阵（Python + worker node）通过，沙箱无 `lessons/` 可跑；所有新改动不改生产
  D1/R2/Git 内容；`CORPUS_FREEZE=1` 仍生效；文档/入口/防回流测试完成。
- **出口判据**：Stage 5 删除清单已由 `git ls-files` 与生成器归属逐路径确认并记录在 PR 描述中；
  `sync-d1.yml` 退役方式、冻结解耦开关、`data/public-vocabulary.json` / `docs/trust-semantics.md`
  等 gate/文档生成物的处置已明确（见 §3 待拍板），否则不进入 Stage 5。

## 2. Stage 5：删除 Git 语料与含内容派生产物（最后一步，单独 PR）

### S5-1 删除清单（同 PR 执行，逐路径校验）

- 必删：`lessons/` 全部（含 `lessons/index.md`、drafts/等；删除前用 `git ls-files` 锁定清单与 sha，
  任何未归类文件先停下评审）。
- 从 `main` 删除、改为 CI/构建时从 D1 快照生成的含内容派生产物（按阶段 3 已切的生成器归属）：
  - `DIST_ONLY`：`docs/lessons/**`、`docs/topics/**`、`docs/sitemap.xml`、`docs/_redirects`、
    `docs/.generated-pages.json`、`docs/data/lessons.json`、`docs/data/lessons-lite.json`；
  - 其他含课程内容的生成物：`data/lessons.json`、`data/okf/lessons.jsonl`、`docs/llms-full.txt`
    （若其内容/生成链仍依赖 Git 语料，先由 Stage 4 拆分并改为构建时生成）；`lessons/index.md` 随
    `lessons/` 一并删。
  - 需按 Stage 4 出口决定保留/改造的派生输入：`data/public-vocabulary.json`（gate 词表或改为变更时
    生成）、`docs/trust-semantics.md` 的生成块、`tests/fixtures/ranking-snapshot.json`、
    `docs/index.html` / `docs/llms.txt` / `docs/_lessons_count.txt` 中的课程计数句子；
    未决前不得先删。
- 保留（不属于课程内容）：`data/lesson_redirects.json`（历史 slug 映射元数据）、`data/domains.json` /
  `data/provenance-baseline.json` 等门禁配置、`docs/` 文档与站点静态资源（除非单独评估）。
- 验收：`git ls-files lessons docs/lessons docs/topics ...` 无课程/内容派生产物；`publish-dist` 临时
  构建仍生成站点并线上抽查（页面/assets/301/data 快照）；`publish-dataset` 仍发布；`data`/MCP/站点
  读取正常；仓库不再包含课程正文派生物。

### S5-2 停回写任务与 workflow 处置

- `sync-d1.yml`：**删除**（或同 PR 改为仅保留必要 D1 运维/健康只读职责）；必须同时去掉
  `paths: lessons/**` 与每日 cron（G5）；schema 应用由既有 `apply-d1-schema.yml` 或迁出步骤承担。
- `update-lessons.yml`：停写 main 生成物（删除或改为不再修改 tracked files 的只读校验）；计数/文档
  面如仍需刷新，由允许的生成路径处理。
- `build-feed.yml`：停止把 `docs/data/lessons.json` 等写回 main；活动 feed 若保留改由构建时生成/
  发布，否则退役。
- `intake-batch-convert.yml`：退役（Git `lessons/` PR 流程已取消，贡献走 intake / `write_lesson` →
  issue 人审 → D1）。
- `auto-draft.yml`：退役或明确改走 D1 审核队列（不再向 Git `lessons/drafts/` 开 PR）。
- `auto-merge-lessons.yml`：退役/禁用。
- `lesson-gate.yml`：保留必填 `gate` 状态检查，但职责切换为“防回流 + 迁移提示”，不再依赖 Git
  语料生成器；所有 PR（含无 lesson 改动）继续有结果。
- 验收：`grep -rn "lessons/" .github/workflows` 无写回/构建依赖（迁移拒绝与文档示例除外）；相关
  workflow 形状测试更新通过；无任何 workflow 能重新生成/覆盖 D1 课程或向 main 写回课程派生物。

### S5-3 防回流 CI 硬门禁

- 新增/强化必填检查：拒绝向仓库新增或恢复 `lessons/**`、内容派生生成路径、以及恢复 Git→D1 同步
  写回任务；给出迁移提示；检查失败时 fail-closed，同时仍保证必填状态始终报告。
- 验收：临时 fixture 分支/本地测试验证三条路径均被拒绝且正常 PR 通过；与 `gate`/`audit` 必填
  检查集成测试通过。

### S5-4 删除后完整每日周期观察（≥1 个完整周期）

- 触发/观察至少一个完整每日周期（含 scheduled 时刻）：
  - `d1-backup` 成功且新快照 manifest schema 2 含 revisions 三计数、`lesson_source` 摘要；
  - `d1-restore-drill` success：按表恢复 + manifest 断言 + 本地 selfcontained
    `verified=... blocking=0`；
  - `publish-dist` 从 D1 快照临时构建部署成功，线上页面/数据/301 探针通过；
  - `publish-dataset` 从 D1 快照发布成功，远端 manifest/lessons/latest 对账一致；
  - 无 `sync-d1` 等写回任务运行；`intake` 收件/审核仍可用；`CORPUS_FREEZE` 的最终状态与解冻决策
    记录清楚。
- 回滚：revert Stage 5 PR（Git 历史恢复文件，不重写历史/不 force push）；D1/R2 快照与备份不动；
  若只是某发布 workflow 失败，先按对应阶段回滚配置/暂停 workflow，不恢复 Git 作为真源。

## 3. 进入 Stage 5 前需要 owner/Planner 明确的点（2026-12-31 Planner 裁定）

1. `data/public-vocabulary.json`：**保留**为 `main` 静态门禁词表；`corpus` 仅在语料变化时从 D1
   快照通过 `scripts/export_public_vocabulary.py --snapshot-dir` 重新生成，保留 `allowlist` 与
   fail-closed，绝不读 Git `lessons/`。`update-lessons.yml` 退役后必须有快照驱动的刷新路径
   （已落地为每日 `refresh-static-metadata.yml`）。
2. `docs/trust-semantics.md` 计数块、`docs/index.html` / `docs/llms.txt` /
   `docs/.well-known/llms.txt` / `docs/_lessons_count.txt`：**继续留 `main` 但由 D1 快照生成**
   （非手写）；课程内容派生产物（`data/lessons.json`、`docs/lessons/**`、`docs/topics/**`、
   `docs/llms-full.txt`、`docs/sitemap.xml`、`docs/_redirects`、`docs/data/lessons*.json`）按
   S5-1 删除。
3. `build-feed.yml` 活动 feed：**保留 feed/活动数据功能，退役写回 `main` 的旧路径**；改到
   `publish-dist.yml` 临时构建/发布链生成并直接部署，补定时刷新（每三小时）。
4. `sync-d1.yml`：**Stage 5 同 PR 整份删除，不保留壳**；`apply-d1-schema.yml` 继续负责 schema
   应用，`d1-backup.yml` / `d1-restore-drill.yml` 保留每日备份与每周恢复断言；同 PR 清理引用/测试。
5. `publish-dist.yml` 解耦：**确认 S4-5 方案**——`SITE_PUBLISH_FREEZE` 独立控制发布；
   `CORPUS_WRITE_FREEZE` 兼容旧 `CORPUS_FREEZE`。回滚 = revert 相关 PR。

## 4. 建议实施顺序与判据

1. **S4-1** 防回流路径补齐 → **S4-2** fixture 拆分 → **S4-3** 服务端化收口 → **S4-4** 文档 →
   **S4-5** 冻结解耦/sync-d1 退役前置 → **S4-6** 出口检查。
2. 每个 Stage 4 切片独立小 PR（或按依赖合并成 2–3 个 PR），每次保留 `CORPUS_FREEZE=1` 与现有
   Git 兜底，直至出口判据全部满足。
3. **Stage 5 单独 PR** 同时完成 S5-1/S5-2/S5-3，合并后观察 S5-4 完整每日周期；期间任何备份/恢复/
   发布/门禁红先回滚对应改动，不重写历史、不 `force push`。
