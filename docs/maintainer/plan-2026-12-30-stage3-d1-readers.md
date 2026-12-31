# Stage 3 分面计划：读取与派生发布改源 D1（2026-12-30）

> 决策真源：`docs/maintainer/decision-2026-12-27-d1-sole-source.md`（阶段 3 定义）与
> `docs/maintainer/handoff-2026-12-30-vol79.md`（阶段 2 生产 canary 证据）。
> 本计划不解除 `CORPUS_FREEZE=1`；在阶段 3 完成并确认 `sync-d1` 不再覆盖 D1 写入前保持冻结。

## 0. 当前门禁与入口状态

- 切换冻结：`CORPUS_FREEZE=1`（2026-12-29T16:31:29Z 起，覆盖 `sync-d1` / `update-lessons` /
  `build-feed` / `publish-dist` / `intake-batch-convert` / `auto-merge-lessons` / `auto-draft`）。
- `lessons/` PR 入口：存量 #7085 已关闭并留言改用 `misakanet_write_lesson` / `submit_intake`；
  新 PR 由 `.github/workflows/lesson-gate.yml` 的必填检查 `gate` 直接拒绝并提示迁移（见下）。
- 阶段 2 生产闭环证据：canary #7367 的提交/审批/发布/公开 MCP 读取/roundtrip/备份 manifest
  已通过（vol79）；生产三表随备份 schema 2 断言。
- **G4（不能提前做）**：`workers/register-proxy-sw.js` 的 `SNAPSHOT_URLS`、
  `workers/lib/handlers.js` 的 `PUBLIC_DATA_BASE`、以及 `full_content_url` 三处切到 R2/站点
  并线上验证前，不得停生成 `data/lessons.json` 与 `docs/data/lessons-lite.json`。
- **G5（不能提前做）**：删 `lessons/` 必须同 PR 改 `sync-d1.yml` 的 `paths: lessons/**`，否则每日
  `sync-d1` 会因缺目录 exit 3 变红；本计划不包含删除 Git 语料（阶段 5）。

## 0.1 切片状态（2026-12-31 更新）

- **#1 `full_content_url`：已完成并线上验证。** PR #7383（commit `f5e980ba3`，04:34:49Z 合并）
  上线 `GET /api/lessons/raw?path=...`，`full_content_url` 改为该站点路由；`deploy-worker.yml`
  run `52680010077` success（04:35:56Z），`/api/health` commit_sha=`f5e980ba326...`。
  线上取 `go-linter-cleanup-go-fix`（`content_length=26435`，`truncated=true`）：
  `full_content_url=https://misakanet.org/api/lessons/raw?path=lessons%2Fcontrib%2Fgo-linter-cleanup-go-fix.md`，
  GET 返回 200，`sha256=6010da9e393e8153025bc3976b671e2091dd565cdbc9a0acf311ba45fbd22e1c` 与生产 D1
  `lesson_source.source_sha256` 字节一致。
- **Git `lessons/` PR 入口守卫已生效**：`lesson-gate.yml` 必填 `gate` 拒绝任何 `lessons/**/*.md`
  改动并给出迁移提示；#7085 已关闭并评论；贡献指南更新；新增回归测试 `tests/test_lessons_pr_entry_closed.py`。
- **扫描器误报清理**：code scanning 告警 #442–#450 是 3 处重复的测试夹具假阳性；PR #7384
  （commit `c8c2da794`）改写夹具字面量后零命中，告警均已按 false positive 关闭，当前 open 告警 0。
- **#2 降级快照（G4）：已完成并线上验证。** PR #7397（commit `93548818c`，06:03:39Z 合并）上线
  `scripts/export_d1_snapshots.py` 与 `publish-snapshots.yml`（`automation` 环境、每 6h + 手动，
  D1 `lesson_source` 逐行验 sha 后经同一投影生成 rich/lite，上传 R2 后回读字节校验）；手动触发
  workflow run `52693764744` success（06:21:21Z）。PR #7398（commit `34265bc00`，05:37:29Z 合并）
  将 `PUBLIC_DATA_BASE` 与 `SNAPSHOT_URLS` 指向 `https://data.misakanet.org/data`；
  `deploy-worker.yml` run `52688171656` success（05:38:10Z），生产 `/api/health` commit_sha=`34265bc003...`。
  快照导出 1534 source rows → 1500 lessons / 1500 lite（含 stage2 canary），线上
  `data.misakanet.org/data/lessons.json` 200 5,112,783 B、`lessons-lite.json` 200 782,796 B，均 1500 行；
  worker 全量 node 测试 1565 pass / 0 fail / 6 skipped，相关 Python 75 passed。G4 三处已全部切换。
- **#3 站点页与站点数据：已合并并线上验证。** PR #7415（commit `c273d559d`，08:31:30Z 合并）把
  `update_lessons_json.py` / `build_lesson_pages.py` / `export_okf.py` / `evidence_distribution.py` /
  `gen_ranking_snapshot.py` / `sync_lesson_count.py` 统一切到 D1 快照（`--corpus-dir` /
  `MISAKANET_D1_CORPUS_DIR`，缺失或篡改即 fail-closed，不回退 Git）；与 #7414 的发布链整合后由
  #7444（commit `f49243978`）修正部署后探测非 ASCII lesson slug 的百分号编码。`publish-dist` run
  `52768433556`（head `f49243978`）success，实际部署了 D1 派生的站点产物。
- **#4 Dataset R2 发布：已合并并线上验证。** PR #7431（commit `f6702e1d5`，10:33:32Z 合并）让
  `build_dataset_bundle.py` 从 D1 快照生成 bundle；`publish-dataset` 定时 run `52754007016`
  （head `a8d73a88d`）success，版本 `v2026-12-30-a8d73a8-d1d359125`，线上
  `data.misakanet.org/latest.json` 实测 `source_rows=1534 / lessons=1500 / lite=1500`，远端 manifest/
  lessons/latest 对账通过。该次运行早于 12-30 13:48–14:10Z 的 stage2 合成 canary；当前生产 D1 为
  `lessons=1501 / lesson_source=1535`，下一次定时发布会自然带上 canary 行。
- **#5 BigQuery 发布：已合并并完成只读对账。** PR #7431 把 `publish_bigquery.py` 输入改源 D1
  快照；2026-12-30T16:40Z 前后（本地 12-31 00:40）以
  `MISAKANET_D1_WRANGLER=1 python3 scripts/publish_bigquery.py --check` 实测
  `lessons=1501 / benchmark_queries=267 / source_rows=1535`，statuses
  `draft=36 / published=1462 / superseded=3`，并记录 `corpus_sha256` / `lessons_json_sha256` /
  `rows_sha256`（完整值见 `evidence-2026-12-31-stage3-closeout.md`）。仍无 workflow，发布保持手工/受控。
- **#6 派生索引/词表：已合并。** PR #7414（commit `02945395f`，07:46:26Z 合并）新增
  `scripts/d1_lesson_snapshot.py`，`rebuild_lessons_index.py` / `export_public_vocabulary.py` /
  `build_sag_index.py` / `build_worker_index.py` / `sync_index_to_kv.py` 统一读 D1 快照（或 live D1）；
  `data/public-vocabulary.json` 已由 D1 快照重生（1500 rows / 36044 tokens）；相关测试 157 + 1129 passed
  （PR 自述）及 `tests/test_stage3_d1_derived_indexes.py` 覆盖 fail-closed。
- **#7 `dist` 发布：已合并并线上验证。** PR #7414 让 `publish-dist.yml` 在临时 runner workspace
  物化 D1 快照、按顺序生成站点并直接用锁版本 `wrangler deploy`（`worker-deploy` 环境）部署 `docs/`，
  不再 push/依赖 `dist` 分支；保留 `CORPUS_FREEZE` 与 fork 守卫。run `52768433556` success 即该路径的
  实际发布；#7444 修正了部署后非 ASCII lesson slug 探测的编码。
- **#8 slug 映射与 301：已合并并线上验证。** PR #7430（commit `2a2dcdfee`，10:30:12Z 合并）+ #7444
  修正 `_redirects` 非 ASCII source 百分号编码，并固化 `data/lesson_redirects.json` 历史旧路径映射
  （245 条），`scripts/ci/check_live_redirects.py` 接入 `publish-dist` 部署后校验；手动
  `check_live_redirects.py --attempts 3 --interval 2` 两个探针 `status=301 / match=true`。
- **阶段 3 收口验证（2026-12-31 00:40–00:46 +08）**：BigQuery `--check` 只读对账通过；非空
  revision/audit 表恢复演练通过——新备份 `d1/2026-12-30/v52794342148-1`（manifest schema 2，
  `revisions=4/4/11`）→ `d1-restore-drill` run `52794763550` success，scratch D1 对 manifest 断言一致、
  本地 SQLite selfcontained `verified=1535 blocking=0 extra_in_d1=0`；证据 artifact
  `restore-drill-2026-12-30-v52794342148-1-1`。详见 `evidence-2026-12-31-stage3-closeout.md`。
  阶段 5 前仍不删 Git 语料与快照 JSON。

## 1. 分面清单（现状 → 目标 → 验收 → 回滚）

| # | 读取/派生面 | 当前真源与产出 | 阶段 3 目标 | 验收（必须实际跑） | 回滚 |
|---|---|---|---|---|---|
| 1 | `full_content_url`（MCP 截断后的全文） | `register-proxy-sw.js` 指向 `raw.githubusercontent.com/.../lessons/...` | 指向站点路由 `GET /api/lessons/raw?path=...`，从 D1 `lesson_source` 重建字节精确全文；无效路径 400、缺失 404、D1 不可用 503 | node `workers/d1-lesson-service.test.mjs` + 线上对一篇 >5000 字符 lesson 调 `misakanet_get_lesson` 验证截断 URL 返回 200 且文本等于源文件 | revert worker 提交；旧 URL 在 Git 语料删除前仍可用 |
| 2 | 降级快照（D1 不可用时的搜索/列表兜底） | `SNAPSHOT_URLS`（`docs/data/lessons-lite.json` / `data/lessons.json` raw GitHub）与 `PUBLIC_DATA_BASE`（`data` 路径 raw GitHub） | 快照改由 D1 导出并发布到 R2/站点稳定 URL；`handlers.js` 的 `PUBLIC_DATA_BASE` 同源 | worker 降级测试（`lessons-fallback` / `search-degraded-notice` / `intent-instrument` 等）；断开 D1 时 `misakanet_search` 与 `/api/lessons` 仍返回完整快照 | 保留旧 raw 快照 URL 配置回退；在 G4 验证前不停止生成两份 JSON |
| 3 | 站点页与站点数据 | `update_lessons_json.py` / `build_lesson_pages.py` / `sync_lesson_count.py` / `export_okf.py` / `rebuild_lessons_index.py` / `gen_ranking_snapshot.py` / `evidence_distribution.py` 从 Git `lessons/` 生成 `data/lessons.json`、`docs/lessons/**`、`docs/data/**`、sitemap/redirects | 改为从 D1 导出快照（`lesson_source` + `lessons` 投影）生成；派生发布只在构建 job/`dist` 临时完成 | `check_dist_diff.py`、`test_lesson_page_generator.py`、`test_docs_data_copy.py`、`test_evidence_distribution.py` 等；生成的 lesson 集合与 D1 投影逐项对账 | 保留 Git 生成路径与旧产物；冻结期间暂停写回 main |
| 4 | Dataset R2 发布 | `.github/workflows/publish-dataset.yml` + `scripts/build_dataset_bundle.py` 读 Git 语料 | 构建 job 从 D1 快照生成 bundle 并发布 R2，manifest 对账 D1 计数/摘要 | `tests/test_dataset_bundle.py` 等；R2 发布后拉 manifest 与 D1 一致 | 暂停发布/回退旧版本号对象 |
| 5 | BigQuery 发布 | `scripts/publish_bigquery.py` 从 Git/dataset 读语料 | 从 D1 快照构建输入并做 `--check` 对账；发布仍手工/受控 | `publish_bigquery.py --check` + 行数/摘要比对 | 不发布新表/回退旧表 |
| 6 | 派生索引/词表 | `rebuild_lessons_index.py`、`export_public_vocabulary.py`、`build_sag_index.py`、`build_worker_index.py`、`sync_index_to_kv.py` | 生成输入统一为 D1 快照；KV/worker 索引仍由 D1 导出驱动 | `test_public_surface_corpus_impact.py`、`test_worker*`、索引形状检查与生产查询回归 | 重建旧索引/保留上一代 KV 索引 |
| 7 | `dist` 发布 | `publish-dist.yml` 从 main tree + 生成物构建并 force-push `dist` | 改为临时构建直接部署/发布，不依赖 Git 分支 `dist` 作为生成物存储 | `test_dist_publisher.py` + 线上页面/资源核对；临时构建可清除 | 继续由 `dist` 分支装配旧方式 |
| 8 | slug 映射与 301 | `docs/_redirects`、sticky-slug manifest（`dist` 分支携带）、`build_lesson_pages.py` | 固化旧路径 → 当前 lesson id 映射，301 由站点/worker 直接读取；尽快随阶段 3 上线 | 抽样旧 URL 301 到新页；redirect 测试与线上 `curl -I` | 保留 `_redirects` 文件作为回退 |

## 2. 依赖顺序与最小切片

1. **最小切片（本 PR 已实现）＝ #1 `full_content_url`**：只改 worker 与单测，不依赖快照发布，也不
   触碰 G4 的两份 JSON 生成；是“删除 Git 语料前必须先切”的三处之一。上线用
   `deploy-worker.yml`（owner 审批 `worker-deploy`），线上取一篇 >5000 字符 lesson 验证
   `full_content_url` 指向 `/api/lessons/raw?path=...` 且内容与 Git/D1 源一致。
2. **#2 降级快照（G4 剩余两处）**：先把 `data/lessons.json` / `docs/data/lessons-lite.json` 的
   D1 导出发布到 R2/站点；同时切 `SNAPSHOT_URLS` 与 `PUBLIC_DATA_BASE`；线上模拟 D1 不可用验证
   fallback。完成前不能停生成这两份 JSON。
3. **#3 站点/派生发布**：实现 D1 快照导出器替换 Git 语料输入；先在 frozen 分支/dry-run 对账，
   再切生成工作流；此时冻结仍需保持，避免 `sync-d1` 反写覆盖 D1 revision 发布。
4. **#4–#7**：按表逐面切换，保留旧产物直到 G4/G5 验收；`dist` 临时构建放最后以免同时动两套发布。
5. **#8 slug/301**：与站点页切换同批上线，先固化映射再做任何删除。
6. **阶段 5 之前不删 Git 语料、不删 `data/lessons.json` / `docs/data/lessons-lite.json`、不改
   `sync-d1.yml` 的 `paths`（G5）**。

## 3. 风险与回滚边界

- **read-after-write**：冻结期内生产 D1 有 canary/审核发布行而 Git 没有对应文件；任何“从 Git
  重建”都会回退这些行。阶段 3 全部读取必须走 D1 快照，不再以 Git 为兜底真源。
- **D1 故障时的兜底**：`/api/lessons/raw` 在 D1 不可用时明确 503（可重试但不当成 404），普通
  lesson/search 继续走已发布的 R2/站点快照；不要为了“看起来可用”把 raw 路由回落到 Git。
- **fail-closed**：每一切片上线前保留旧配置/旧产物；发现线上读回、301 或快照对账不一致时先回滚
  切面配置/worker，再排查，不解除 `CORPUS_FREEZE` 冒险反写。
- **尚待补的决策/机制**：冻结期 intake `pending_review` 状态与解冻清积压、阶段 2 生产 reject/override
  补验，另开任务，不与阶段 3 切片混在一起。
