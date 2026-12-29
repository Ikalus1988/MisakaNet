# 决策：D1 成为课程唯一源，仓库停止分发；仅保留 Streamable HTTP MCP（2026-12-27）

状态：**已由 owner 拍板**（2026-12-27）。本记录是后续阶段拆分的依据。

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

1. **B3 同日重跑修复**（首跑发现：2026-12-28 的首次 scheduled run 因当天已有不同字节的快照而失败并开了 issue #7266——cron 延迟/手动 dispatch 同日常见，守卫应允许同日多个不可覆盖版本，不能降级为 warning 丢新数据）：保留不可覆盖原则，同日多版本落独立键；联动 `d1_backup_retention.py`、`d1-restore-drill.yml`（选同日最新版本）、`scripts/d1_backup_manifest.py`、workflow 形状测试。验收：同日两次 dispatch 都成功无告警，retention 不误删，drill 能恢复最新版本。
2. **一次干净的 scheduled 备份周期**：至少一次没有手动 dispatch 干扰的 scheduled B3 成功 + retention 正常 + B4 对那份快照全绿并留证据。
3. **owner 批准审核/发布鉴权与审核面**（见下面待拍板）。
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
   - 本轮**未开启冻结**（未设置 `CORPUS_FREEZE` variable）；实际冻结/解冻演练与单写者验证待 owner 确认后执行。
7. **隔离库端到端 + 备份覆盖**：在非生产 D1 跑通「提交→审核→发布→读取→roundtrip」；新增的 audit/revision 表必须进 B3 的导出 `TABLES` 和 B4 的 manifest 断言。
   - 2026-12-29：manifest 已覆盖 revision/audit 三表（schema 2，旧快照 `revisions: null` 跳过；备份在表不存在时仍成功、表存在后自动断言），B4 导入/断言同步，隔离 e2e 测试 `tests/test_d1_stage2_isolated_e2e.py`；**生产 D1 尚未应用三张新表**（apply-d1-schema 在等 owner 审批 / 下次 sync-d1 自动应用），所以 manifest 的三表计数断言要等那之后才第一次在真备份上生效。

**必须先问 owner、不要替 owner 拍板：**

- 审核/发布权限归谁、用什么稳定可吊销的身份/通道（自注册、30 天过期的化名 MCP token 不能当审核凭据）；审核面是 GitHub issue 人审、维护者 API，还是两者并存（决策条 3 与阶段 2 表述需对齐）。
- 发布冻结的窗口/范围、何时关闭 `lessons/` PR 流程，存量 PR（#7230/#7085）与冻结期 intake 积压/回执延迟怎么办。
- revision/audit 保留多久、是否保存每次完整历史内容、取证/删改（隐私、takedown、纠错回溯）怎么做。
- 同日多次备份的保留语义（每次重跑都留 vs 只留一份）如何影响 30 天/月首策略。
- 匿名/化名投稿 token 是否继续作投稿凭据；`misakanet_write_lesson` 是否保持 `issue-N` 响应契约或做不兼容升级。
- 哪些门禁是硬阻断、谁可 override；来源/许可与 E0/E1 标准是否随服务端审核收紧。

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