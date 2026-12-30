# 阶段 3 收口证据（2026-12-31）

> 对应 `docs/maintainer/plan-2026-12-30-stage3-d1-readers.md` §0.1 的三个剩余小缺口：BigQuery 只读
> 对账、非空 revision/audit 表的 D1 恢复演练、切片状态更新。全程只读或既有演练 workflow，未改
> `CORPUS_FREEZE=1`，未发布 BigQuery 表，未触碰真实 lesson 内容。

## 1. BigQuery `--check` 只读对账（2026-12-31 00:40 +08 / 2026-12-30T16:40Z 前后）

命令（经本机已登录 wrangler OAuth 读生产 D1；`--check` 不调用 gcloud/BigQuery、不发布）：

```bash
MISAKANET_D1_WRANGLER=1 python3 scripts/publish_bigquery.py --check
```

实测输出：

```text
lessons: 1501  benchmark_queries: 267
{"corpus_sha256": "3564d9be5266fc5287481632ff87591077479458001a9892f5dbdfbc4e4a71c6", "lessons": 1501, "lessons_json_sha256": "865149f2acf539268d134883abbf5435a61abf9f480293a9fbc0cccdd750094c", "queries": 267, "rows_sha256": "660ca5d937b2b30f965896f2785fbccd172fc7a2c2174cfdbf9765daa7a806a5", "source": "d1:lesson_source", "source_rows": 1535, "statuses": {"draft": 36, "published": 1462, "superseded": 3}}
```

（`lesson_index` 对导出临时目录的 `git ls-files` 非零提示属预期；导出与对账 exit 0。）

同一时间只读复核生产 D1（`wrangler d1 execute misakanet-db --remote --json`）：
`lessons=1501 / lesson_source=1535 / lesson_revisions=4 / lesson_revision_decisions=4 /
lesson_audit_log=11`，与 `--check` 的 `lessons=1501 / source_rows=1535` 一致。

结论：BigQuery 输入来自 `d1:lesson_source` 的已验证投影，行数与摘要对账一致；按阶段 3 #5 约定
未新增发布 workflow、未写 BigQuery。

## 2. 非空 revision/audit 表的恢复演练（2026-12-30T16:42–16:46Z）

为确保备份包含 stage 2 canary 之后的 revision/audit 行，先手动触发一次备份（`d1-backup.yml`
run `52794342148`，success），提升不可覆盖的新版本 `d1/2026-12-30/v52794342148-1`。其 manifest
（schema 2）记录 `lesson_source_rows=1535`，`revisions` 三计数
`lesson_revisions=4 / lesson_revision_decisions=4 / lesson_audit_log=11`。

随后触发恢复演练（`d1-restore-drill.yml` run `52794763550`，`workflow_dispatch`，success；按
`(date, 最新 version)` 默认选中上面那份快照）：

- 快照选取与 manifest 哈希核对通过；scratch D1 `misakanet-drill-94763550` 创建后按表导入：
  `lessons=1501`、`lesson_source=1535`、`lesson_revisions=4`、`lesson_revision_decisions=4`、
  `lesson_audit_log=11`；
- `scripts/d1_backup_manifest.py compare` 对 manifest 断言通过（`restored corpus matches the manifest`，
  包括 revision/audit 三计数）；
- 本地 SQLite replay + `verify_source_roundtrip.py --selfcontained` 逐行校验：
  `candidate_files=1535 d1_rows=1535 verified=1535 blocking=0 extra_in_d1=0`，各
  `missing_in_d1 / id_mismatch / roundtrip_mismatch / sha_mismatch / extra_in_d1` 均为 0；
- 证据 artifact：`restore-drill-2026-12-30-v52794342148-1-1`（含 `manifest.json`、`compare.txt`、
  `split.txt`、`roundtrip.json`）；scratch 库已按 `if: always()` 删除。

结论：备份与恢复演练已覆盖非空的 revision/audit 表，恢复后的三个计数与 manifest/生产一致；
`lessons` 语料逐行重建校验全绿。

## 3. 切片状态

`#3–#8` 的 PR、验证运行与剩余缺口收口已同步更新到
`plan-2026-12-30-stage3-d1-readers.md` §0.1。当前 `CORPUS_FREEZE=1` 保持，阶段 4/5 计划见
`plan-2026-12-31-stage4-stage5.md`。
