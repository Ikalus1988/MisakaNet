# 决策：D1 成为课程唯一源，仓库停止分发；仅保留 Streamable HTTP MCP（2026-12-27）

状态：**已由 owner 拍板**（2026-12-29 前）；**2026-12-31 Stage 4 文档口径已同步**。本记录是后续阶段拆分的依据。

## 当前文档口径与迁移入口（2026-12-31 Stage 4）

- **仓库不再分发课程**：D1 是唯一可编辑的权威课程源；`lessons/` 只是只读归档，Stage 5 才删除，
  不要把它当贡献入口或新增/修改它。Git `lessons/` PR 入口已关闭（`lesson-gate.yml` 的入口守卫
  会拒绝并提示改用 MCP）。
- **贡献路径**：`misakanet_submit_intake` → GitHub issue → 服务端门禁
  （`lesson_gate_server`）：**无 `non_overridable` / `overrideable` 发现即自动 approve 并发布 D1**
  （审计身份 `lesson-gate-auto`，绑定 revision + digest；发布后自动关闭 issue；owner 裁决 **2027-01-02**，取代 2026-12-29
  的逐条 owner 人审）。有风险或可 override 项的候选留在 `pending-review`，由 owner 评论
  `/lesson-review evaluate|approve|reject`（`lesson-review.yml` 走 `release` 环境审批与
  `author_association` 校验）→ D1 发布。没有 Git 课程 PR，也没有“合并进 `lessons/`”这一步。
- **写入冻结**：当前保持 `CORPUS_FREEZE=1`；7 个旧 Git→D1/发布 workflow 被跳过，intake 收件、
  `lesson-review.yml` 直接写 D1 审核表和备份/演练不受影响。开关、解冻与回滚命令见
  `docs/agents/repo-operations.md` §「语料写入冻结开关（`vars.CORPUS_FREEZE`）」；执行切片与 Stage 5
  出口判据见 `docs/maintainer/plan-2026-12-31-stage4-stage5.md`。
- **面向贡献者的 runbook**：`CONTRIBUTING.md` 的 *Submitting Lessons* 与
  `docs/agents/retrieval-and-contribution.md`。

## 背景

- 仓库 `lessons/` 有 1417 篇 Markdown（8.5 MB）；D1 `lessons` 表已承载线上检索/读取，但
  `scripts/sync_lessons_to_d1.py` 仍写明“Git repo stays the authoritative source; D1 is the
  serving layer”。
- 语料同时存在于 5 个公开面：公开 git 仓、站点 `docs/lessons` 页、数据集 R2/BigQuery、
  `/api/lessons`、匿名 MCP 读取。
- `stdio` MCP 仍是 PyPI wheel / Docker / `.codex-plugin` 的交付入口；HTTP 已由
  `misakanet-setup` 与 DSH 插件使用。

## owner 决策

1. **“仓库不公开、只存 D1”= 仅仓库不分发课程**：站点 `docs/lessons` 页、数据集（R2/BigQuery）、
   `/api/lessons`、匿名 MCP 读取**照旧公开**。
   - 派生产物口径选 **A**：`main` 与 `dist` 都不再跟踪课程内容——`data/lessons.json`、
     `docs/data/lessons*.json`、`docs/lessons/*.html`、`docs/topics/`、feed 等含课程内容的派生产物
     只在 CI 从 D1 生成到构建产物/站点，不入 git。
   - git 历史、旧 tag、fork、旧发行包不追删（不重写历史），本次只算“停止后续分发”。
2. **长期备份 = 每日 D1→R2 私有快照**（取代 git `lessons/**` 作为长期备份）；需带版本/校验和/
   保留策略/失败告警，并做一次真实恢复演练。
3. **社区贡献 = 只走 intake / `misakanet_write_lesson` → GitHub issue 人审 → D1 发布**；
   取消 `lessons/` PR 流程。审核需绑定候选稿 revision/内容摘要，并移植现有门禁（质量、去重、
   脱敏、注入扫描、来源/许可、回执）。
4. **stdio MCP = 先打迁移提示（stderr）保留 1 个 minor，下一个 major 删除**；只支持
   Streamable HTTP MCP。
5. **D1 成为唯一可编辑的权威课程源**；站点/数据集/备份是明确允许的派生副本。

## 关键风险（评审结论，按优先级）

- **P0 清库**：`sync-d1.yml` 每日 cron 原跑 `--execute --prune`；`lessons/` 缺失/为空时
  `sync_lessons_to_d1.py` 生成的 prune SQL 是 `DELETE FROM lessons WHERE id NOT IN ()`——
  本地 SQLite 实测合法且**删光全表**。阶段 0 先加护栏并停自动 prune（本次已做）。
- **D1 未必无损**：`sync_lessons_to_d1.py` 的 `content_md` 截断 30000 字符、章节截断 2000 字符、
  frontmatter 重新序列化、canonical 去重（排除镜像/翻译）。1417 文件 ≠ 1417 条完整可恢复记录；
  删前必须做 Git→D1 无损差异清单并补录。
- **降级源与全文链接**：`workers/register-proxy-sw.js` 的 `SNAPSHOT_URLS`（GitHub raw 的
  `data/lessons.json` / `docs/data/lessons-lite.json`）、`lib/handlers.js` 的 `PUBLIC_DATA_BASE`、
  `full_content_url`（指向 raw `lessons/` 路径）必须在删除前切到 R2/站点。
- **备份≠恢复**：现有 `d1-backup.yml` 是每周 artifact、90 天，且注释写明更久靠 git；需私有 R2 桶、
  不可覆盖日期版本、校验和、告警、恢复演练、审计 revision。
- **贡献链与门禁**：取消 PR 后需补 D1 写入/审核 API 与审计列；停掉仍回写 `lessons/` 的自动化
  （`auto-draft.yml`、`intake-batch-convert.yml`、`update-lessons.yml` 等）。
- **派生发布链**：`build_lesson_pages.py`、`build_dataset_bundle.py`、`publish_bigquery.py`、
  `build-feed.yml`、`publish-dist.yml` 需改成从 D1 一致性导出生成；失败保留上一成功版本。
- **测试**：真实语料测试拆为合成 fixture 单测 + 线上语料集成检查，fixture 显式断言非空。

## 阶段 1 B1 进展（2026-12-27）

`scripts/audit_git_d1_lossless.py`（只读，确定性 JSON，exit 0/1/2）已落地。本地 Git 侧基线
（尚未读生产 D1）：canonical 1374 篇、全部候选 1408 篇；

- `content_truncated` = 0（无正文超过 `CONTENT_MD_LIMIT`=30000 字符）
- `section_truncated` = 97（D1 的 problem/root_cause/solution/verification 列按 `SECTION_CHAR_LIMIT`=2000
  字符截断；因 `content_truncated`=0，`content_md` 仍保有全文）
- `frontmatter_reserialized` = 1374（D1 的 `frontmatter` 是规范化 JSON，不能还原原始 YAML/JSON 字节）
- `not_in_canonical` = 34（镜像/翻译等同 stem 文件被 canonical 去重排除，D1 没有这些行）

生产 D1 比对（`missing_in_d1` / `content_mismatch` / `frontmatter_mismatch` / `d1_only` 与 blocking
总数）需带 D1 凭据手动运行 `python3 scripts/audit_git_d1_lossless.py --report <path>`；本次本地未执行，
不以推测数字代替。

## 阶段 1 B2 进展（2026-12-27）

- `workers/d1/schema.sql` 新增 `lesson_source` 表（`path` 为主键，镜像与 canonical 同 stem 不能再用
  `id` 作主键；带 `has_frontmatter` 以区分重建规则，并保留 `source_sha256` 与 `archived_at`）。
- `scripts/sync_lessons_to_d1.py` 默认开启 `--archive-source`（可用 `--no-archive-source` 关闭），把
  canonical + 镜像/翻译等全部候选文件的无损原文写入 `lesson_source`；`--prune` 暂不清理
  `lesson_source` 的 stale 行（由 verify 报为 `extra_in_d1`）。
- 新增 `scripts/verify_source_roundtrip.py`：校验重建原文 == Git 文本、sha256、id、缺行与多余行。
- `.github/workflows/d1-backup.yml` 导出表加入 `lesson_source`。
- 本地验证：生成同步 SQL 16 MB，SQLite 重放 schema+SQL 成功（5.6s），落库 `lessons`=1381 /
  `lesson_source`=1415（候选文件含 34 篇镜像）；`core/` 抽样重建 0 错。单测：
  `test_d1_sync_sql_shape.py` / `test_verify_source_roundtrip.py` / `test_d1_query.py` /
  `test_audit_git_d1_lossless.py` / `test_d1_backup_guard.py` / `test_secret_scoping.py` /
  `test_sync_d1_prune_guard_workflow.py` / `test_lesson_index_*.py` 全部通过（另 1 skip）。
- 生产 D1 实际落表与 roundtrip 全量验证（2026-12-28 已做）：`lesson_source`=1427 / `lessons`=1393
  （本地语料同步增长后的数字）；`scripts/verify_source_roundtrip.py` 实测 **1427/1427 verified、
  blocking=0、extra_in_d1=0**；`scripts/audit_git_d1_lossless.py` 实测 git_canonical=1393 ==
  d1_rows=1393，missing_in_d1/content_mismatch/frontmatter_mismatch/d1_only 全为 0。
- 验证是通过 `d1_query.py` 新增的 **wrangler OAuth 后端**（`MISAKANET_D1_WRANGLER=1`，opt-in）
  完成的——本机没有 D1 API token，但有已登录的 wrangler；此前“无本地 D1 token”的阻塞就此解除。
- `audit_git_d1_lossless.py` 的 live blocking=1427 需要正确读法：它等于 frontmatter_reserialized
  (1393) + not_in_canonical (34) 的并集。其中 frontmatter_reserialized 是 D1 `lessons` 投影的
  已知有损列，**B2 的 `lesson_source` 字节级归档已闭合它**——该审计的 blocking 定义写在
  `lesson_source` 存在之前，阶段 5 删 Git 语料前需要重新定义（例如：frontmatter_reserialized 不
  再 blocking，改由 lesson_source 的 roundtrip 全绿担责）。这是遗留项，不是本轮改动。
- **2026-12-29 重定义已落地**：`scripts/audit_git_d1_lossless.py` 的 blocking 改为
  `missing_in_lesson_source` + `source_sha256_mismatch` 两类，由 `lesson_source` 全量候选字节归档
  （canonical + mirrors，`source_sha256` 口径同 `sync_lessons_to_d1.py`）担责；旧 8 类保留为
  informational（`LEGACY_CATEGORIES`），不计入 blocking。逐字节重建仍由
  `scripts/verify_source_roundtrip.py` 负责。单测覆盖见 `tests/test_audit_git_d1_lossless.py`
  （全用 fake rows/零网络）；live 验证需带 D1 凭据手动跑，本轮未跑生产。

## 阶段 1 B3/B4 进展（2026-12-28）

- **桶已建**：`misakanet-d1-backup`（私有，location APAC）已用 OAuth 在 2026-12-28 创建——决策
  文档里“唯一未实证：对新桶 create 是否 403”的疑问就此关闭：automation token 的
  `Workers R2 Storage:Edit` 对新桶创建可用。
- **B3 每日 D1→R2 私有快照**：`d1-backup.yml` 重写为每日 `10 4 * * *`；导出含 `lesson_source`；
  manifest（`scripts/d1_backup_manifest.py build`）带 sha256/bytes/COUNT(*)/MAX(synced_at)/
  lesson_source 行数+source_digest/schema sha256/source commit；上传走 `tmp/<run_id>/` 暂存→读回
  校验哈希→提升到 `d1/<日期>/`（R2 PUT 原子，暂存买的是“字节过了线”的证明）；**日期快照不可
  覆盖**——同日重跑哈希相同则跳过（并自愈丢失的 manifest），不同则报错交人决定；每次运行断言桶
  私有（r2.dev 关、无自定义域）；保留策略 30 天 + 每月最早一份 + 7 天以上 staging 清扫
  （`scripts/d1_backup_retention.py`，fail-closed：列不出清单就什么都不删）；每周 artifact 上传
  已删除（每日 14MB×90 天 ≈ 1.3GB 无人 diff 的副本，R2 才是存储）；失败自动开 issue
  （`github.token`，PAT 的教训见 d1-cost.yml）。
- **B4 恢复演练**：新 `d1-restore-drill.yml`（每周一 `40 4 * * 1` + workflow_dispatch 可指定日期）：
  取快照 → sha256 对 manifest → 建 scratch D1 库（`misakanet-drill-<runid8>`）先 apply
  `workers/d1/schema.sql` 再导入 dump → `d1_backup_manifest.py compare` 断言 COUNT(*)/
  MAX(synced_at)/lesson_source 行数/摘要 == manifest → 同一 dump 本地 SQLite 重放跑
  `verify_source_roundtrip.py --sqlite` 逐行校验（`lessons/` 删除后自动退化为 self-contained 模式：
  每行 reconstruct 后必须哈希等于存储的 source_sha256）；scratch 库 `if: always()` 删除；证据
  （manifest/compare/verifier 报告）无论成败都传 artifact；失败开 issue。
- API 形状全部实探过（2026-12-28，OAuth）：R2 REST 列对象（`/objects?per_page=`）可用；
  **无 bulk-delete 路由**（`POST .../objects/delete` = 404 no-route），retention 逐个 DELETE；
  对象 put/get/delete REST 可用，但 workflow 里的对象操作仍走 wrangler（publish-dataset 的既有
  通道，token 在 CI 的实证路径）。
- 测试：`test_d1_backup_manifest.py` / `test_d1_backup_retention.py` / `test_d1_backup_r2_workflow.py`
  / `test_d1_restore_drill_workflow.py` 新增；`test_d1_query.py`、`test_verify_source_roundtrip.py`
  扩展（wrangler 后端 fail-closed、sqlite 后端、self-contained 模式）；workflow 形状门禁全绿
  （env-output / env-is-used / inventory / secret-scoping / backup-guard 等）。
- **CI 首跑实测（2026-12-28，合并 PR #7186 后手动 dispatch）**：
  - `d1-backup.yml`：**成功**。dump 69,144,208 字节（172,322 条 INSERT；lessons=1397），manifest
    构建 → 桶私有断言 → 暂存→读回校验→提升 `d1/2026-12-28/{db.sql,ops.sql,manifest.json}` →
    retention 保留 1 目录 0 删除，全程约 90 秒。
  - `d1-restore-drill.yml`：**第一次失败（重要发现）**。69MB 全量 dump 走一次 `d1 execute --file`
    到 "Processed 20401 queries" 后停滞约 55 分钟，直到 60 分钟 job timeout 被 cancel。两条修复
    （PR #7187）：① 演练只按表导入**语料表**（`lessons` + `lesson_source`，用新
    `scripts/d1_dump_split.py` 本地切分；运营表 kv_store ~41MB/lesson_usage/questions 等留在快照
    里，需要时可单独恢复）——本地 SQLite 全量重放仍校验整份归档；② 两个 workflow 的 alert 条件
    改为 `failure() || cancelled()`（GitHub 把 timeout 报成 cancelled，`failure()` 单独会静默）。
  - 顺带确认：timeout cancel 时 `if: always()` 的 drop-scratch / keep-evidence 步骤确实会跑。
  - **第二次真跑（#7216 后）**：按表导入语料成功（lessons 1397 条 2 秒、lesson_source 1431 条
    2 秒，`restored corpus matches the manifest`），随后本地 SQLite 全量重放报
    `ValueError: embedded null character`。根因已定位：`lesson_usage` 的导出值含 **11 个 NUL 字节**
    （2026-12-28 OAuth 逐表导出实测；lessons/lesson_source/lesson_sync_log/lesson_drafts/questions/
    kv_store 都是 0 个）——这也最可能是全量导入卡在 ~20,401 语句（正好在 lesson_usage 里）的原因。
    演练的本地重放改为只重放语料表（lessons+lesson_source），完整归档的完整性仍由按表导入 D1 +
    manifest 断言 + 语料表逐行校验覆盖；运营表（含 lesson_usage）留快照内，恢复时需处理 NUL。
  - **第三次真跑（#7231 后）**：导入/manifest 断言/本地重放/逐行校验全部跑通，唯一“失败”是
    `missing_in_d1=12`——快照 04:20 UTC 落后 07:30 UTC 的 git checkout 12 篇（仓库每天新增若干篇）。
    快照是时间点，拿它对比更新的 git 只会把漂移报成损坏；演练改用 `--selfcontained`（每行
    reconstruct 后哈希 == 存储的 source_sha256），`git` 对比模式留给对生产 D1 的手动验证。
  - **第四次真跑（#7244 后，run 52253343174）：全绿。** manifest 哈希核对（69,144,208 字节）→
    scratch D1 按表导入（lessons 1397 / lesson_source 1431，秒级）→ `restored corpus matches the
    manifest` → 本地 SQLite 重放 + self-contained 逐行校验 `verified=1431 blocking=0`；证据
    artifact 保留；耗时约 40 秒。B3 与 B4 至此都在 CI 实测通过。提醒：GitHub schedule 延迟显著
    （往周的 `10 4 * * 1` 在 11:43 UTC 才出现），“当天 04:11 没看到 run”不代表 cron 坏了。
  - **同日重跑缺陷修复与实测（#7272，2026-12-28）**：首跑时 04:20 手动 dispatch 的快照与 12:58 的
    scheduled 运行字节不同，触发“日期快照不可覆盖”报错并开 issue #7266。修法：同日首次仍为
    `d1/<date>/`，同日重跑字节不同则落到 `d1/<date>/v<run_id>-<attempt>/`（同样暂存→校验→提升、
    manifest 最后、永不覆盖）；retention 的日期前缀正则天然把版本收在日期下；drill 按
    `(date, version)` 取最新。实测：同日两次 dispatch 均成功（`v52373204035-1`、`v52373670665-1`，
    根快照未动、无告警），retention 保留 3 组 0 删除，drill 选最新版本全绿（1463/1463 blocking=0，
    证据 artifact 名带版本 label）。**仍待观察**：一次干净的 scheduled 周期（12-29 04:10 UTC 起
    的 cron 在修好的 workflow 上首跑）。

- **同日重跑修复（#7266）**：2026-12-28 延迟的定时 run 与早前手动 run 落在同一 UTC 日期、字节不同，
  旧逻辑直接报错开 issue。现保留首份快照路径 `d1/<日期>/` 不变，同日字节不同写入版本目录
  `d1/<日期>/v<run_id>-<attempt>/`（同样暂存→读回校验→提升，manifest 最后），任何快照对象都不覆盖；
  演练按 manifest 候选选出最新日期的最新版本，artifact 名用 `/`→`-` 的 label。

## 阶段 2 进门前置与待 owner 拍板（Planner 评估，2026-12-29）

**结论：conditional-go。** 阶段 2 的隔离设计/实现/演练（fixture + 非生产 D1）可以开工；**生产 D1 的写入/审核 API 与阶段 2 验收暂不允许开启**，先满足以下最小必要条件（可验收）：

> **2026-12-29 更新（owner 授权 Planner 代裁）**：7 条前置已满足（逐条见下）；Planner 裁定阶段 2 生产写入/审核 API 可开门，顺序：① 完成 24h 冻结演练 → ② 接线审核 workflow 与生产审核/发布端点 → ③ 生产单篇 canary（提交→审核→发布→读取→roundtrip→备份断言）。6 个决策点裁决见「owner 决策（Planner 代裁，2026-12-29）」。


1. **B3 同日重跑修复**（首跑发现：2026-12-28 的首次 scheduled run 因当天已有不同字节的快照而失败并开了 issue #7266——cron 延迟/手动 dispatch 同日常见，守卫应允许同日多个不可覆盖版本，不能降级为 warning 丢新数据）：保留不可覆盖原则，同日多版本落独立键；联动 `d1_backup_retention.py`、`d1-restore-drill.yml`（选同日最新版本）、`scripts/d1_backup_manifest.py`、workflow 形状测试。验收：同日两次 dispatch 都成功无告警，retention 不误删，drill 能恢复最新版本。
2. **一次干净的 scheduled 备份周期**：至少一次没有手动 dispatch 干扰的 scheduled B3 成功 + retention 正常 + B4 对那份快照全绿并留证据。
   - 2026-12-29 已满足：12-29 12:25 UTC 干净 scheduled `d1-backup` 成功（run 52520146649，提升 `d1/2026-12-29/{db.sql,ops.sql,manifest.json}`，manifest schema 2 含 `revisions` 三计数 0/0/0，retention 2 dirs / delete 0）；B4 对这份快照全绿（run 52553265465）：manifest 断言通过、roundtrip 1524/1524 blocking=0 extra_in_d1=0、空的可选 revision 表跳过、证据 artifact `restore-drill-2026-12-29-1`。
3. **owner 批准审核/发布鉴权与审核面**（见下面待拍板）。
   - 2026-12-29 owner 授权 Planner 代裁：审核/发布权限只归 owner，身份 = GitHub 账号 + GitHub Actions environment 审批；审核面以 GitHub issue 人审为主（`misakanet_write_lesson`/intake 落 issue → 维护者 approval workflow 调用 `d1_revisions`），维护者静态 token API 仅作应急通道；30 天化名 MCP token 永不作审核凭据，只进 `submitted_by`。
4. **revision + 审计数据模型**：新建 append-only revision/audit 表（不改写 create-only 旧表）；审核绑定候选 revision + 全字段内容摘要（含 `lesson_source` 摘要）；旧 revision 批准被拒、并发/重试幂等、每次发布留 `lesson_id + revision/digest + reviewer + 时间 + 决策`。
   - 2026-12-29 隔离数据模型已落地：`scripts/d1_revisions.py` + `workers/d1/schema.sql` 三张 append-only 表
     （`lesson_revisions` / `lesson_revision_decisions` / `lesson_audit_log`）+ sqlite fixture 测试
     `tests/test_d1_revisions.py`；生产写入/审核端点未开启；B3 导出 `TABLES` 已纳入新表，B4 manifest 断言与隔离库 e2e 留前置 7。
5. **门禁服务端化 parity**：质量/去重/脱敏/注入扫描/来源许可/回执逐项对照 + fixture 测试；硬门禁无绕过；`check_provenance.py --strict-new` 这类依赖外网的放到审核 job/服务，不在同步路径里硬塞。
   - 2026-12-29 隔离第一步已落地：`scripts/lesson_gate_server.py` 的 `evaluate_candidate` 复用现有规则
     （structure / injection / secrets / redaction / provenance_offline；`provenance_network`=`requires_review_job`；
     `lesson-security` 的 shell 正则为 `ci_only_unported`），parity 测试 `tests/test_lesson_gate_server_parity.py`。
   - **尚未接线到 `d1_revisions` 审批路径 / 生产端点**；D1 语料去重适配与审核 job 接线留下一步。
6. **冻结开关与单写者演练**：必须覆盖 `sync-d1`（**不冻结的话它每日 03:00 会把 Git 内容 upsert 覆盖 D1 写入**）与 `update-lessons` / `build-feed` / `publish-dist` / `intake-batch-convert` / `auto-merge-lessons` / `auto-draft`；保留 `d1-backup`/`d1-restore-drill` 与 intake 收件；验收：演练期无 Git/D1 课程写入、`submit_intake` 仍收件留痕、解冻/回滚可执行。
   - 2026-12-29 第一步已实现：7 个 workflow 的作业级 `if:` 加 `vars.CORPUS_FREEZE != '1'` 守卫（仅精确 `1` 冻结，缺省/空/`0`/`false` 照常运行），形状测试 `tests/test_corpus_freeze.py`，操作说明见 `docs/agents/repo-operations.md` §3「语料写入冻结开关」。
   - 2026-12-29 15:35:19 UTC 按 Planner 代裁开启冻结演练：`gh variable set CORPUS_FREEZE --body 1`，计划 24h（覆盖 12-30 03:00 UTC `sync-d1` schedule）；手动 dispatch `sync-d1`（run 52553913200）实测 `skipped` 证明守卫生效。待观察：12-30 03:00 UTC 的 7 个守卫 workflow 跳过、`d1-backup`/`d1-restore-drill` 照常、`submit_intake` 仍收件留痕；任一异常（intake 不可收件 / 备份演练被误伤 / 出现非预期课程写入）立即 `gh variable delete CORPUS_FREEZE` 回滚。24h 观察通过后解除演练冻结；正式切换冻结在审核发布上线前再开。
7. **隔离库端到端 + 备份覆盖**：在非生产 D1 跑通「提交→审核→发布→读取→roundtrip」；新增的 audit/revision 表必须进 B3 的导出 `TABLES` 和 B4 的 manifest 断言。
   - 2026-12-29：manifest 已覆盖 revision/audit 三表（schema 2，旧快照 `revisions: null` 跳过；备份在表不存在时仍成功、表存在后自动断言），B4 导入/断言同步，隔离 e2e 测试 `tests/test_d1_stage2_isolated_e2e.py`；生产三表已由 `sync-d1` 重放 `schema.sql` 建好（原手动 dispatch `apply-d1-schema` run 52494042389 等环境审批已取消）；12-29 真备份 manifest 首次带上 `revisions` 三计数 0/0/0，B4 恢复演练对其断言通过。

**owner 决策（Planner 代裁，2026-12-29；owner 明确授权「其他待拍板的，可以让 Planner 代替我拍板」）：**

1. **审核/发布权限与身份（2026-12-29 原裁决；**2027-01-02 owner 更新**：门禁通过（无 blocking /
   overrideable 发现）的候选改为服务端自动 approve + 发布 D1，审计身份 `lesson-gate-auto`，
   写入 `lesson_revisions`/`lesson_revision_decisions`/`lesson_audit_log` 且绑定 revision + digest；
   仅风险/需 override 候选保留人工审核）：只归 owner（维护者）一人。身份使用 GitHub 账号 + GitHub Actions environment 人工审批，不新增账户体系。审核面以 **GitHub issue 人审为主**（候选由 `misakanet_write_lesson`/intake 落 issue；维护者在该 issue 上经 `author_association ∈ {OWNER, MEMBER, COLLABORATOR}` 校验 + environment 审批的 workflow 触发 approve/reject 并调用 `d1_revisions` 发布，沿用现有 `release` environment 与 secrets）。**维护者静态 token API 作应急通道**（沿用 worker 既有维护者校验，仅 owner 持有可轮换）。自注册 30 天过期化名 MCP token **永远**不能出现在 `lesson_revision_decisions.reviewer` 或作审核鉴权，只能标记 `submitted_by`。吊销 = 移除 collaborator/environment 审批人或轮换静态 token；每次 approve 必须带 `revision_id + digest`。
2. **冻结窗口/范围、`lessons/` PR 与 intake 积压**：冻结分两段——**演练冻结（本次）立即执行 24h**（`CORPUS_FREEZE=1`，覆盖次日 03:00 `sync-d1`；验证 7 个 workflow skipped、备份/演练正常、intake 仍收件留痕、无 Git 来源 upsert 写入）；**切换冻结**在首次正式生产审核发布开启前再开，且在阶段 3 完成、确认 `sync-d1` 不再用 Git 覆盖 D1 前不解除。`lessons/` PR 流程在切换冻结开启日关闭；存量 PR **#7230/#7085** 在切换冻结前 48h 内由 owner 逐条决定合入或关闭，到期未合入即关闭并评论引导改用 `misakanet_write_lesson` / `submit_intake` 重投（不静默迁移）。冻结期 intake 照常收件与 issue 留痕，回执/状态标 `pending_review`，不丢件不改契约；解冻后优先清理积压，超过 7 天转 `needs-human-review`。
3. **revision/audit 保留、全文与删改**：三表**永久保留**，不做定期删除。每次完整历史内容都保存（`content_full`、`frontmatter_raw`，每次修改产生新 revision，不改旧行；`lesson_source` 只留当前发布态）。取证/回溯走 `lesson_id + revision_id/digest + reviewer + 时间 + 决策`。纠错 = 追加新 revision 发布；隐私/授权 takedown = 追加脱敏 revision 发布 + 公共读取面下架，**禁止删 `lesson_audit_log`/决策行**，只记 `content_purged` 审计事件；确需物理清除正文时仅 owner 可一次性 purge（清空该 revision 全文与对应 `lesson_source`，保留 digest/元数据/审计并留操作记录，普通审核不得走该通道）。
4. **同日多版本备份保留语义**：**30 天窗口内同日所有版本全留**（布局与 retention 日期前缀天然兼容，不改行为）；**窗口外月首检查点只留该日期根快照**，其下额外 `v<run>-<attempt>/` 版本纳入删除（避免数月后膨胀）；drill 仍按 `(date, 最新 version)` 选择。需补小改动：retention 对超 30 天的月首日期只保留根目录/最早一份，删除前 dry-run 断言不误删日期根；保持 fail-closed。
5. **投稿凭据与 `misakanet_write_lesson` 契约**：匿名/化名 token **继续作投稿凭据**（Bearer 化名 token，仅用于 `submitted_by` 归属与限流，不赋审核/发布权）。**不做不兼容升级**：保持 `issue-N` 作为 `lesson_id`/`intake_id` 响应契约及去重、回执、`me_inbox` 路径不变；只做增量字段（响应/issue 追加 `revision_id`、`digest`、`review_status`，内部把 `issue-N` 映到 revision）。下一次破坏性改动只随 stdio MCP 移除的同一 major。
6. **硬门禁 / override / 来源许可**：**硬阻断（不可 override，owner 也不能放行）**：`secrets` 任意命中、`injection` high、`structure` 非 `[warn]` 失败、`provenance_offline` 失败及 fail-closed 配置缺失——必须修改重投。**可 override（仅 owner，须记理由并写审计 `lesson_audit_log`、decision `reason`）**：`structure` 的非安全质量规则、`provenance_offline` 的枚举/来源强度判断。**非阻断**：`redaction` 仅 advisory；`provenance_network` 保持 `requires_review_job`（异步审核 job 解析 URL，结果作审核人可见提示，不自动阻断同步路径）。`lesson-security.yml` 的 shell 正则 `ci_only_unported`，随 `lessons/` PR 流程关闭退役，不进服务端硬门禁。E0/E1 标准**不收紧**（沿用 `check_provenance.py` tier 2a，来源/许可以离线规则 + 审核人人工确认为准）。

**执行事项裁决**：
- **A（冻结演练）**：立即执行，24h（已在 2026-12-29 15:35:19 UTC 开启，见前置 6）。
- **B（开门）**：前置 1-7 视为满足（前置 6 以 A 演练补齐、前置 3 以本裁决补齐），阶段 2 生产写入/审核 API 可开门，顺序：A 演练留证 → 接线审核 workflow + 生产审核/发布端点（`evaluate_candidate` → `d1_revisions.submit/approve/publish`）→ 生产三表确认 + 单篇 canary（提交→审核→发布→读取→roundtrip→备份断言，失败可停）。
- **C（`lesson_gate_server.py` 接线前要求）**：响应需区分 `non_overridable` 与 `overrideable` 门禁类别（当前只有统一 `blocking` 布尔）；`redaction` 保持 warn 非阻断；`provenance_network` 保持 `requires_review_job` 不计同步阻断；保留现有 fail-closed 语义（缺 `domains.json`/`public-vocabulary.json`/`provenance-baseline.json`/`corpus_root` 必 fail）不降级为 warning；明确 `ci_only_unported`；服务端评估不得新增网络或 git 调用。

**已知风险（领进门先记住）**：`sync-d1.yml` 会覆盖 D1 写入；`schema.sql` 每次同步重放（不能 ALTER 旧表，只能新表）；服务端写入必须产出与现有 `lessons` 投影/检索相同的字段并维护 `lesson_source` 摘要与 `synced_at`（否则索引不刷新 / roundtrip 坏）；旧 `audit_git_d1_lossless.py` 即使已把 blocking 重定义为 `lesson_source` 覆盖 + 摘要（2026-12-29），仍只适合迁移期人工跑（全量读 D1，不是 cron/CI 健康门）；D1 可编辑后的健康门仍改用 `verify_source_roundtrip.py --selfcontained` + revision 审计；B3 修键布局别让 retention 的正则匹配不到（会被当 untouched 永久保留）或让 drill 选不到同日最新版。

## 分阶段执行与验收

- **阶段 0（立即）**：`sync_lessons_to_d1.py` 缺目录/空语料拒绝；`--prune` 无 D1 基线或删除比例
  >10% 拒绝，仅 `--force-prune` 显式覆盖；`sync-d1.yml` 停止自动 `--prune`。
  验收：缺目录、空目录、基线不可读、异常删除比例均不产生写入；正常同步仍可用。
- **阶段 1**：Git→D1 无损差异清单并补齐；每日 D1→R2 私有快照 + 恢复演练。
- **阶段 2**：D1 写入/审核 API + 审计 revision；隔离演练；切换时短暂冻结发布（intake 照常收件）。
- **阶段 3**：读取与派生发布全部改源 D1（站点页/dataset/BigQuery/降级索引/`full_content_url`）；
  `dist` 改临时构建直接部署；slug 映射与 301。
- **阶段 4**：CI/工具/文档（fixture 拆分、lesson-gate 服务端化、CONTRIBUTING/AGENTS.md）。
- **阶段 5（最后）**：删除 Git 语料与含内容派生产物，停回写任务，加防回流 CI 门禁；跨 ≥1 个完整
  每日周期验证。
- **独立并行轨**：stdio deprecation（stderr 提示 → 下个 major 删除，与 `server.json` 声明同版本）。