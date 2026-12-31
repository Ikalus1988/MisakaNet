# Stage 4 / S4-5 证据：写回冻结与站点发布解耦，`sync-d1` 退役前置（2026-12-31）

> 决策真源：`docs/maintainer/decision-2026-12-27-d1-sole-source.md`；执行计划：
> `docs/maintainer/plan-2026-12-31-stage4-stage5.md` §S4-5。本切片不改 `lessons/`、不改
> `sync-d1.yml` 的 `paths: lessons/**` / cron（G5 留给 Stage 5 同 PR 删除），不改生产 D1/R2/Git
> 内容，不改任何仓库 variable。

## 1. 冻结语义拆分

`CORPUS_FREEZE` 原先同时挡住 Git→D1 写回与 `publish-dist.yml`，导致写回冻结期间站点无法从
D1 snapshot 发布。S4-5 改为两组独立守卫（都只在变量**精确等于 `'1'`** 时冻结；缺省/空/`0`/
`false` 不冻结）：

| 语义 | 变量 | 覆盖 workflow |
|---|---|---|
| Git→D1 写回冻结 | `CORPUS_FREEZE`（旧，当前生产仍为 `1`，fail-closed 保留）<br>`CORPUS_WRITE_FREEZE`（新名） | `sync-d1.yml`、`update-lessons.yml`、`build-feed.yml`、`intake-batch-convert.yml`、`auto-merge-lessons.yml`、`auto-draft.yml` |
| D1→站点发布冻结 | `SITE_PUBLISH_FREEZE`（新） | `publish-dist.yml`（唯一） |

- 写回 workflow 的作业级 `if:` 同时检查 `vars.CORPUS_FREEZE != '1' && vars.CORPUS_WRITE_FREEZE != '1'`。
  当前生产 `CORPUS_FREEZE=1` 在滚动发布期间继续挡住全部 6 个写回任务；只有先设
  `CORPUS_WRITE_FREEZE=1` 后才可安全删除旧变量，避免换名窗口把写回打开。
- `publish-dist.yml` 的作业级 `if:` 只检查 `vars.SITE_PUBLISH_FREEZE != '1'`，不再检查写回变量。
  该 workflow 只读已校验的 D1 `lesson_source` snapshot、在临时 runner 构建、`wrangler deploy`
  直接部署站点，不写 `main`、不推 `dist`，所以可在写回冻结期间独立运行。
- 不冻结的 workflow 保持无任何冻结变量：`d1-backup.yml`、`d1-restore-drill.yml`、
  `intake-auto-review.yml`、`issue-intake-triage.yml`、`publish-snapshots.yml`、`lesson-review.yml`。
- 回滚：revert 本改动恢复单一 `CORPUS_FREEZE` 守卫；需要同时停止写回与发布时，同时设置
  `CORPUS_FREEZE=1`（或 `CORPUS_WRITE_FREEZE=1`）与 `SITE_PUBLISH_FREEZE=1`。
- 本机只读 `gh variable list`（2026-12-31）当前只有 `CORPUS_FREEZE=1`，未设置
  `SITE_PUBLISH_FREEZE`；因此本 PR 合并后，`push main` 的 `publish-dist` 将按解耦后的语义运行
  （若 owner 要先暂停站点发布，合并前设置 `SITE_PUBLISH_FREEZE=1` 即可）。合并本 PR 不由本切片
  执行生产变量修改或部署。

## 2. `sync-d1.yml` Stage 5 退役前置确认

### Schema 应用仍被覆盖

- `.github/workflows/apply-d1-schema.yml`：`workflow_dispatch` + `release` environment 审批，
  幂等执行 `wrangler d1 execute misakanet-db --remote --file=d1/schema.sql`，并读回
  `sqlite_master` 断言 `counters` 表存在（不凭 exit 0 宣告成功）；不受任何冻结变量影响。
- Stage 5 删除 `sync-d1.yml` 后，schema 应用由该既有 workflow 负责，无需把 `sync-d1` 的
  create/apply 步骤迁入其它写回任务。

### 退役后仍必须保留的 D1 健康检查 / 备份断言

1. **每日私有备份（`d1-backup.yml`）**：导出 `lessons`、`lesson_source`、`lesson_sync_log`、
   `lesson_drafts`、`lesson_usage`、`questions`、`kv_store`、`lesson_revisions`、
   `lesson_revision_decisions`、`lesson_audit_log` 以及 ops 库 `counters`、`search_signals`；
   manifest 断言 `COUNT(*) AS lessons`、`MAX(synced_at)`、`lesson_source` 行数/摘要、
   revisions 三表计数、schema sha256、源 commit；断言 R2 桶私有（r2.dev 关、无自定义域）；
   快照不可覆盖；30 天+月首保留策略 fail-closed；失败开 issue 告警。
2. **每周恢复演练（`d1-restore-drill.yml`）**：按 manifest 校验 sha256 → scratch D1 先 apply
   `workers/d1/schema.sql` 再按表导入 → `d1_backup_manifest.py compare` 断言计数/摘要 → 本地
   SQLite 重放 `verify_source_roundtrip.py --sqlite --selfcontained`（Stage 5 删 Git 语料后仍可用）
   → scratch 库 `always()` 删除、证据 artifact 无条件保留、失败/cancelled 开 issue。
3. **D1 派生发布**：`publish-dist.yml` 从 D1 snapshot 构建站点并验证线上 pages/assets/301；
   `publish-snapshots.yml` 从 D1 export `lesson_source` 到 `data.misakanet.org` R2 并回读校验；
   `lesson-review.yml` 只经 append-only revision/audit 表写 D1（不依赖 `sync-d1`）。
4. **防回流**：`lesson-gate.yml` 的必填 `gate` 保持拒绝任何 Git `lessons/` 变更并提示走 MCP。
5. `d1-backup.yml` / `d1-restore-drill.yml` 注释里仍把 `workers/d1/schema.sql` 与 `sync-d1.yml`
   的历史关系写在注释中；断言本身不依赖 `sync-d1` workflow 运行（形状测试见
   `tests/test_sync_d1_retirement_prereqs.py`）。

## 3. 改动文件

- `.github/workflows/{sync-d1,update-lessons,build-feed,intake-batch-convert,auto-merge-lessons,auto-draft}.yml`：
  写回守卫增加 `CORPUS_WRITE_FREEZE`，保留旧 `CORPUS_FREEZE`。
- `.github/workflows/publish-dist.yml`：发布守卫改为独立 `SITE_PUBLISH_FREEZE`，不再检查写回变量。
- `docs/agents/repo-operations.md`、`docs/agents/retrieval-and-contribution.md`、`docs/CI.md`：
  记录双开关语义、当前生产变量、解冻/回滚与发布解耦。
- `scripts/migrations/unfreeze_intake_backlog.py` + `tests/test_unfreeze_intake_backlog.py`：`--apply`
  在 `CORPUS_FREEZE=1` 或 `CORPUS_WRITE_FREEZE=1` 时都拒绝。
- `tests/test_corpus_freeze.py`：重写为两组守卫（写回合取、发布独立、不误伤备份/演练/审核、
  fail-safe 方向、原条件保留）。
- `tests/test_dist_publisher.py`、`tests/test_stage3_slug_redirects.py`、
  `tests/test_publish_snapshots_workflow.py`：改为断言解耦后的守卫。
- `tests/test_sync_d1_retirement_prereqs.py`：固定 schema 应用与 D1 备份/恢复断言不依赖
  `sync-d1`。

## 4. 验证

本轮在 `origin/main` `be99a4816` 上执行（`MISAKANET_TOKEN` 未设置，`PYTHONUTF8=1`）：

```bash
python3 -m pytest -q --tb=short \
  tests/test_workflow_*.py tests/test_ci_runs_what_it_claims.py tests/test_python_undefined_names.py \
  tests/test_d1_backup_r2_workflow.py tests/test_d1_restore_drill_workflow.py \
  tests/test_lessons_pr_entry_closed.py tests/test_required_checks_report_on_forks.py \
  tests/test_corpus_freeze.py tests/test_sync_d1_retirement_prereqs.py \
  tests/test_dist_publisher.py tests/test_stage3_slug_redirects.py \
  tests/test_publish_snapshots_workflow.py tests/test_unfreeze_intake_backlog.py \
  tests/test_doc_freshness.py tests/test_agent_surface_refs_resolve.py \
  tests/test_docs_data_copy.py tests/test_workflow_inventory.py
```

结果：**1271 passed, 3 skipped in 40.07s**（3 个 skipped 来自现有 live/docs op 条件）。

未做生产部署/写入、未改 GitHub variable、未删 `lessons/`、未改 `sync-d1.yml` 的 cron/paths。

## 5. 待 owner 确认的 Stage 5 决策

见 `docs/maintainer/plan-2026-12-31-stage4-stage5.md` §3；本切片不自行决定 `data/public-vocabulary.json`、
`docs/trust-semantics.md`/计数句、`build-feed.yml` feed 去留、`sync-d1.yml` 删除范围与解耦时点
（本 PR 的实现命名是 `CORPUS_WRITE_FREEZE` + 兼容 `CORPUS_FREEZE`、`SITE_PUBLISH_FREEZE`；
合并后 `publish-dist` 将不再被 `CORPUS_FREEZE` 阻挡，如要先保持暂停可先设
`SITE_PUBLISH_FREEZE=1`）。
