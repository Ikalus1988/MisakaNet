# Stage 5 实施证据：D1 唯一源，删除 Git 语料与内容派生产物（2026-12-31）

> 决策真源：`docs/maintainer/decision-2026-12-27-d1-sole-source.md`；执行计划：
> `docs/maintainer/plan-2026-12-31-stage4-stage5.md`（§2 S5-1/S5-2/S5-3、§3 Planner 裁定）。
> 对应 PR 分支：`feat/stage5-d1-sole-source`（单独 PR）。本切片不改生产 D1/R2 数据、不改 GitHub
> variable、不部署、不 force push。

## 1. Stage 4 出口检查（S4-6）与 Planner 裁定

Stage 4 的 S4-1～S4-5 均已合并（`#7415`、`#7488`、`#7473`、`#7471`、`#7490`）。S4-6 出口判据已满足：

- 默认 offline 测试矩阵在无 `lessons/` 的 checkout 可跑：`tests/conftest.py` 使用合成 D1 snapshot
  fixture，真实语料检查显式 opt-in（`MISAKANET_LIVE_CORPUS=1` + 本地语料，Python 用 pytest marker，
  worker node 测试用 `workers/_live-corpus.mjs`）。
- 删除清单按 `git ls-files` 与生成器归属逐路径核对（见 §2）。
- 待拍板 5 项已由 Planner 于 2026-12-31 裁定并记录在计划 §3：
  1. `data/public-vocabulary.json` 保留为 `main` 静态门禁词表，只从 D1 快照刷新（保留 allowlist、
     fail-closed），不读 Git `lessons/`；
  2. 计数面与 `docs/trust-semantics.md` 生成块继续留 `main`、由 D1 快照生成；课程内容派生产物删除；
  3. feed/活动数据功能保留，但改在 `publish-dist.yml` 临时构建/发布链生成并直接部署、保留每 3 小时
     刷新（不再写回 `main`）；
  4. `sync-d1.yml` 在 Stage 5 同 PR 整份删除；schema 应用保留 `apply-d1-schema.yml`，备份/恢复演练/
     快照发布保留；
  5. `publish-dist.yml` 只受独立 `SITE_PUBLISH_FREEZE` 控制（S4-5 已合并），回滚 = revert。

## 2. 删除清单（共移除 3134 个路径：3133 个删除 + `docs/.generated-pages.json` 重命名替换为持久 manifest）

| 分类 | 数量 | 说明 |
|---|---:|---|
| `lessons/**` | 1543 | Git 课程正文、`lessons/index.md`、模板/语言副本/README 等（D1 `lesson_source` 为唯一权威源） |
| `docs/lessons/**` | 1500 | 站点课程生成页（含 `docs/lessons/index.html` 等） |
| `docs/topics/**` | 57 | 主题生成页 |
| 课程内容派生的站点/数据文件 | 11 | `data/lessons.json`、`data/okf/lessons.jsonl`、`docs/.generated-pages.json`（替换为持久 `data/lesson-pages-manifest.json`）、`docs/_redirects`、`docs/data/{activity-series,activity,feed,lessons-lite,lessons}.json`、`docs/llms-full.txt`、`docs/sitemap.xml` |
| 已退役的 Git→D1 写回/旧合并 workflow | 7 | `sync-d1.yml`、`update-lessons.yml`、`build-feed.yml`、`intake-batch-convert.yml`、`auto-draft.yml`、`auto-merge-lessons.yml`、`auto-merge-sweep.yml` |
| 已退役的 lesson-PR 重建脚本 | 2 | `scripts/ci/rebuild_generator_only_pr.py`、`scripts/rebuild_lesson_pr.py`（只服务已关闭的 Git lessons PR 流程） |
| 旧写回/重建测试与夹具（随退役删除） | 14 | `tests/fixtures/ranking-snapshot.json` 与 13 个只测旧 Git→D1 写回/自动合并/lesson-PR 重建的测试 |

保留（非课程内容）：`data/lesson_redirects.json`、`data/lesson-pages-manifest.json`、
`data/public-vocabulary.json`、`data/domains.json` 等门禁/映射元数据、`docs/trust-semantics.md`、
`docs/index.html` / `docs/llms.txt` / `docs/.well-known/llms.txt` / `docs/_lessons_count.txt`
的静态计数句、以及备份/恢复演练/发布/审核 workflow。

## 3. 持久粘性 slug 与快照驱动刷新

- 新增 `data/lesson-pages-manifest.json`（从旧 `docs/.generated-pages.json` 提取 `slugs`/`titles`，
  1499 条已记录映射，UTF-8/LF/排序）作为持久粘性 URL 状态；`scripts/build_lesson_pages.py` 优先读取
  该文件，再回落兼容旧 manifest。`publish-dist.yml` 生成前 fail-closed 要求其存在且含 `slugs`。
- 新增 `scripts/update_lesson_pages_manifest.py`：只从已验证 D1 corpus snapshot 的 `lessons.json`
  刷新 `data/lesson-pages-manifest.json`，保留已有 slug（`plan_with_slugs` 的粘性规则），不读 Git
  `lessons/`、不写页面。
- 新增 `.github/workflows/refresh-static-metadata.yml`：每日 `0 0 * * *` + `workflow_dispatch`，
  导出 D1 快照（`--with-corpus`）后刷新 `data/public-vocabulary.json`、
  `docs/trust-semantics.md` 生成块、`data/lesson-pages-manifest.json` 与计数面，经
  `scripts/ci/land_change.py --branch bot/static-metadata` 自合并落 `main`。不写课程正文/页面/索引。
- `publish-dist.yml` 改为 `push main` + `*/3` 定时 + `workflow_dispatch`（去掉旧
  `workflow_run: Auto-Merge Lessons`）；在临时 runner 里由 D1 快照生成全部站点/索引/OKF/llms-full/
  feed/活动快照并直接 `wrangler deploy`，不写 `main`；发布守卫只检查
  `vars.SITE_PUBLISH_FREEZE != '1'`。
- 防回流：`lesson-gate.yml` 必填 `gate` 的过滤清单覆盖 `lessons/**`、`docs/lessons/**`、
  `docs/topics/**`、站点派生 JSON/页面、`data/lessons.json`、`data/okf/lessons.jsonl`、
  `docs/llms-full.txt`、`docs/.generated-pages.json`、`tests/fixtures/ranking-snapshot.json` 及
  7 个退役 workflow；命中即 fail-closed 并给出 MCP 迁移提示。
- 其他同步：`update-badges.yml` 改为从 D1 快照取计数；`docs.yml`/`pr-checks.yml` 去掉已删除
  `docs/llms-full.txt` 的跟踪校验；`cite-lesson.yml` 改读线上 `/data/lessons.json` 快照；
  `check_dist_diff.py` 的 `MAIN_SIDE` 更新为仍留在 `main` 的 7 个静态元数据路径；
  `sync_lesson_count.py` 支持 `--corpus-dir` 并保留离线静态回落；`check_doc_freshness.py` 通过该
  SSOT 离线路径继续可用。

## 4. 测试/验证证据

本轮在工作树 `feat/stage5-d1-sole-source`（基于 `origin/main` `31896e2ba`）执行；`MISAKANET_TOKEN`
未设置、`PYTHONUTF8=1`：

```bash
# Python 全量 offline 套件（无 lessons/、无 data/lessons.json）
env -u MISAKANET_TOKEN PYTHONUTF8=1 PYTHONIOENCODING=utf-8 python -m pytest tests/ -q --tb=short
# => 8166 passed, 395 skipped, 2 warnings, 49 subtests passed in 615.52s

# Worker / Node 全量套件
node --test 'workers/**/*.test.mjs'
# => tests 1552 / pass 1526 / fail 0 / skipped 26 (38.2s)

# 形状/集成定向（Stage 5 + 防回流 + 冻结 + 发布）
env -u MISAKANET_TOKEN PYTHONUTF8=1 PYTHONIOENCODING=utf-8 python -m pytest   tests/test_stage5_d1_sole_source.py tests/test_corpus_freeze.py   tests/test_sync_d1_retirement_prereqs.py tests/test_lessons_pr_entry_closed.py   tests/test_dist_publisher.py tests/test_docs_data_copy.py tests/test_okf_export_freshness.py   tests/test_llms_full.py tests/test_workflow_checkout_is_pinned.py -q
```

说明：真实语料检索基准（`relevance-floor-calibration`、`search-dual-floor`、`search-cjk-recall`、
`search-floor-real-corpus`、`search-low-relevance-queries`、`search-term-postings`、`index-and-trust-shape`
的 live 部分等）在 `MISAKANET_LIVE_CORPUS=1` + 本地 `data/lessons.json` 时运行；默认跳过（skip 不计通过）。
`git diff --check` clean；临时构建/发布/备份 workflow 未触发，未改生产 D1/R2/Git 内容、未改 variable。

## 5. Stage 5 S5-4 尚未完成的观察项（合并后观察，不得声称已完成）

- 需观察至少 1 个完整每日周期内：`d1-backup` 产物/manifest、`d1-restore-drill` 成功、
  `publish-dist` 临时构建部署与线上探针、`publish-dataset` 对账、`refresh-static-metadata` 自合并、
  无 `sync-d1` 等写回任务运行、`intake` 收件/审核仍可用。
- 未做生产写入/部署/variable 修改；`SITE_PUBLISH_FREEZE` 未设置，合并后 `publish-dist` 会按
  S4-5 语义可在发布冻结变量缺席时运行。若需先暂停发布，合并前设置 `SITE_PUBLISH_FREEZE=1`。
