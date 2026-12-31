# 阶段 2 遗留项审计与本地补验（2026-12-30）

> 范围：Stage 2 遗留的生产 reject / override / 幂等 / takedown 验证缺口，以及冻结期 intake
> `pending_review` 与解冻清积压机制。依据：
> `docs/maintainer/decision-2026-12-27-d1-sole-source.md`（owner 裁决 1/2/3/6）、
> `docs/maintainer/handoff-2026-12-30-vol79.md` / `vol81.md`。
> **2026-12-30 07:00–07:15Z 先完成只读审计与本地补验；随后按用户授权于 2026-12-30
> 13:48–14:10Z 执行生产合成 canary（证据见 §4.0）。全程保持 `CORPUS_FREEZE=1`，只使用全新
> 合成 canary issue/path，未碰真实 lesson，未做物理 purge，未改 environment 保护/审批。**

## 1. 只读生产证据（2026-12-30 07:00–07:15Z，现查）

- `CORPUS_FREEZE=1`（`gh variable list`：`CORPUS_FREEZE 1 2026-12-29T16:31:29Z`）。
- 生产 worker：`https://misakanet.org/api/health` → `status=ok`，
  `commit_sha=de30930fa222d36b13a590b3be4152692849a28d`（`lessons_read.source=d1`）。
- 生产 D1（只读 `MISAKANET_D1_WRANGLER=1` + `scripts/d1_query.py`）：
  - `lessons=1500`，`lesson_source=1534`；
  - `lesson_revisions=1`，`lesson_revision_decisions=1`，`lesson_audit_log=3`；
  - 唯一 revision `rev_61bb56407b63886cf200729e08c398f4`
    （`lessons/contrib/never-let-a-stale-git-sync-overwrite-a-reviewed-d1-lesson.md`）；
  - 唯一 decision：`approve` / `Ikalus1988` /
    `idempotency_key=lesson-review:7367:comment:8207084418:approve`；
  - 唯一 lesson 的 audit：`revision_submitted` → `revision_approved` → `lesson_published`。
  - **结论（截至 2026-12-30 07:15Z 执行前）：生产当时只验证了单篇 approve canary（vol79），
    没有 reject、override、幂等重放或 takedown 的生产证据；执行结果见 §4.0。**
- 冻结期 intake 只读观测（`gh issue list --state open --limit 1000`，含 `createdAt`/labels）：
  - open 总数 154，其中 intake 家族（`intake`/`mcp-intake`/`lesson-submission`）93：
    - `auto-rejected` 60（全部带 `needs-salvage`）、`needs-info` 40、`question` 11；
    - 当前带 `pending-review` 的 open issue 为 **0**（`intake-auto-review.yml` 会在到达后很快
      移除它并打上 `needs-info` / `auto-rejected` 等路由标签）；
  - 自冻结开启（2026-12-29T16:31:29Z）以来新 intake **28** 条：
    - `auto-rejected`+`needs-salvage` 10、`needs-info` 18，另有 type/priority 路由标签；
    - 没有丢件，说明冻结没有阻断 intake 收件与 issue 留痕。
- 只读解冻计划（`python3 scripts/migrations/unfreeze_intake_backlog.py --json`）：
  `examined=0`、`pending_review_total=0`、`due=0`——当前没有停留在 `pending-review` 标签上的
  open issue；清积压规则对今天是空集，但脚本与规则已由本地 fixture 钉住。
- 生产 `lesson-review.yml` 最近运行均为其它事件的 `skipped`；唯一成功 review 运行见 vol79
  （canary issue #7367）。

## 2. 本地代码/测试补验（已跑，无生产依赖）

新增/扩展的回归：

- `tests/test_stage2_legacy_regressions.py`
  - **override**：真实调用 `lesson_gate_server.evaluate_candidate`（短正文触发 `structure`
    `overrideable`，无 `non_overridable`）；`/lesson-review approve` 不带 override → refused 且
    D1 零写入；带 `override: <reason>` → 发布成功，decision `reason` 与 audit `detail` 都记录
    `owner override: ...`。
  - **硬门禁不可 override**：真实 gate（injection high）标为 `non_overridable`；即使带 override
    理由也 refused，D1 零写入。
  - **reject + 幂等**：经 `lesson_review.run_review` + `d1_revisions_remote` 本地适配器，reject
    只写 decision/audit，不写 `lessons`/`lesson_source`；同一评论事件重放 → `idempotent=true`、
    无第二批 SQL、行数不变；随后尝试 approve → `already_rejected` 且行数不变。
  - **takedown（脱敏替换）**：同路径提交包含合成标记的原始 revision 并 approve；再提交脱敏
    revision 并 approve → `lessons` 投影与 `lesson_source` 都不再含标记、`lesson_source`
    逐字节重建 == 脱敏文本且 `verify_source_roundtrip --selfcontained` verified=1/blocking=0；
    旧 revision 行仍保留原文用于审计，旧 decision/audit 行未删，新 approve 追加 3 条 audit。
- `tests/test_lesson_review.py`、`tests/test_d1_revisions.py`、`tests/test_d1_stage2_isolated_e2e.py`
  已有覆盖保持通过（digest 不匹配、stale、幂等 key 冲突、append-only 静态检查等）。
- `workers/intake-freeze.test.mjs`（新）
  - 在 env 带 `CORPUS_FREEZE='1'` 时，`misakanet_submit_intake` 与
    `misakanet_write_lesson` 仍创建 issue 留痕、仍返回 `status: pending_review`；前者 issue 保留
    `pending-review` 标签，后者保留 `["lesson-submission","pending-review"]`。证明冻结守卫只在
    GitHub Actions 语料写入 workflow，不改 worker 收件契约。
- `tests/test_corpus_freeze.py`（扩展）
  - 7 个语料写 workflow 仍冻结；`intake-auto-review.yml` / `issue-intake-triage.yml` 与备份/恢复
    演练一样**不得**被冻结；`intake-batch-convert.yml` 是唯一被冻结的 intake 写语料入口。
- `scripts/migrations/unfreeze_intake_backlog.py` + `tests/test_unfreeze_intake_backlog.py`（新）
  - 解冻清积压的确定性计划：只选 open、非 PR、带 `pending-review` 的 intake issue；问题家族
    （`question`/`type:question`/`needs-answer`）、已带 `needs-human-review`、已关闭、无时间戳
    的一律不选；严格 `age > 7` 天；最老优先，默认每次最多 50 条，超出部分在
    `deferred_over_limit` 明列而非静默丢弃。
  - 默认 dry-run；`--apply` 在 `CORPUS_FREEZE=1` 时 exit 2 且不调用任何 issue edit；应用只做
    “加 `needs-human-review`、去 `pending-review`”，不改课程/不关 issue；重复计划自然为空。
- 文档：`docs/agents/repo-operations.md` 冻结开关节补充了冻结期 intake 行为与解冻清积压步骤。

## 3. 已发现但**未**擅自补的实现缺口

1. **owner-only 物理 purge / `content_purged` 审计事件不存在。**
   决策 3 写明：隐私/授权 takedown = 追加脱敏 revision 发布 + 公共读取面下架，禁止删
   `lesson_audit_log`/决策行，只记 `content_purged`；确需物理清除正文时仅 owner 可一次性 purge
   （清空该 revision 全文与对应 `lesson_source`，保留 digest/元数据/审计并留操作记录）。
   仓库内 `content_purged` / `purge_revision` 目前 0 处实现（`grep -rn` 仅命中决策文档），现有
   `d1_revisions.py` 明确只 INSERT 三张新表、静态测试也禁止对它们 UPDATE/DELETE。这属于
   **破坏性能力 + 权限边界**（需要 owner 身份通道/一次性确认/明确语义：清空哪一版
   `lesson_source` 与当前投影的关系），本轮不改，需 owner/用户明确方案后再实现。
   因此本地已验证的 takedown 是“脱敏 revision 替换公共字节并保留审计”，**物理清除正文未验证**。
2. **冻结期 intake 的 issue 标签不是一直保持 `pending-review`。**
   当前 `intake-auto-review.yml` 在 issue 到达后仍会打 `needs-info` / `auto-rejected` 并移除
   `pending-review`；`pending_review` 是 API 回执 `status` 契约（本轮测试钉住），不是持久队列标签。
   如果 owner 期望冻结期所有 intake 在 issue 上持续标 `pending-review`，需要单独裁决是否在冻结期
   暂停/改写 auto-review 标签行为；本轮按现有决策“不改契约、回执/状态标 pending_review”理解，
   未改该 workflow。
3. **解冻机制目前是人工 dry-run/--apply，不是自动调度。**
   `intake-batch-convert.yml` 在删除 `CORPUS_FREEZE` 后按 cron 恢复；但“超过 7 天转
   needs-human-review”没有自动 workflow（这是有意的：给 issue 改标签是外部写入，且有 50 条
   预算需要人看 dry-run）。最小操作是解冻后先看 `scripts/migrations/unfreeze_intake_backlog.py` 的只读计划，
   批准后再 `--apply`。

## 4. 生产写入验证清单（已于 2026-12-30 按授权执行；清单保留供复用）

### 4.0 执行记录（2026-12-30）

按用户授权于 2026-12-30 13:48–14:10Z 执行；全程 `CORPUS_FREEZE=1`，只用全新合成 canary
issue/path，未碰真实 lesson，未做物理 purge，未改 environment 保护/审批。

- **reject**：issue `#7445`，path `lessons/contrib/stage2-prod-canary-2026-12-30-reject.md`；
  decision=`reject`（reviewer `Ikalus1988`，reason=`stage2 production reject verification`），
  audit 记录 `revision_submitted` / `revision_rejected`，`lessons`/`lesson_source` 该 lesson_id/path
  行数为 0；dispatch 重放返回 `idempotent=true`，五表计数不变。
- **override / approve + 幂等**：issue `#7446`，path
  `lessons/contrib/stage2-prod-canary-2026-12-30-override.md`；evaluate 仅
  `structure overrideable`，无 override 的 approve 被 `refused` 且零写入，带
  `override: stage2 production override verification` 获批，decision `reason` 与 audit `detail`
  记录同一 override 文本；approve 重放返回 `idempotent=true`、五表计数不变。
- **takedown 脱敏替换**：issue `#7447` 同标题同 path，新 revision `rev_50ddfb…`；旧 revision、
  旧 decision 与 audit 行仍保留，`lessons` 投影各列与 `lesson_source` 不再含原合成 marker、含
  `[REDACTED]`，`source_sha256` 与候选全文及 `/api/lessons/raw` 一致；公开
  `get_lesson`/`search`/`raw` 不含原 marker。
- **最终 D1 五表计数**：`lessons=1501` / `lesson_source=1535` / `lesson_revisions=4` /
  `lesson_revision_decisions=4` / `lesson_audit_log=11`（执行前基线 1500/1534/1/1/3）。
- **审批**：8 次 `lesson-review.yml` run 全部通过 `pending_deployments` API 批准 `release`
  environment（`current_user_can_approve=true`，无绕过、无网页审批）；三个合成 canary issue 均已
  关闭并留言留证。
- **残留状态**：合成 override canary 仍保留在公共投影（内容已脱敏，`status=published`）；未做
  物理 purge（实现缺口见 §3 第 1 项）。`CORPUS_FREEZE` 最终仍为 1（2026-12-30T13:48:39Z）。

> 风险边界（以下清单保留供复用）：只允许使用**全新合成 canary issue/path**，不碰 any 真实
> lesson；全程保持 `CORPUS_FREEZE=1`（`lesson-review.yml` 直接写 D1 审核表，不受冻结守卫影响；
> `sync-d1` 被冻结才不会覆盖）。每一步前先记只读基线：
>
> ```bash
> MISAKANET_D1_WRANGLER=1 python3 - <<'PY'
> from scripts.d1_query import d1_query
> for t in ("lessons","lesson_source","lesson_revisions","lesson_revision_decisions","lesson_audit_log"):
>     print(t, d1_query("misakanet-db", f"SELECT COUNT(*) AS n FROM {t}"))
> PY
> ```
>
> 基线（本审计时）：1500 / 1534 / 1 / 1 / 3。任何意外增长立即停止并保留证据（三表永久保留，
> 不删审计/decision）。

### 4.1 reject（不发布、不可翻案）

1. 用户批准后，创建一个合成 `[Lesson] Stage2 legacy reject canary <日期>` issue（带
   `lesson-submission` 标签、完整 Kind/Domain/Title/Tags/Problem/Root Cause/Fix/Verification），
   记录 issue 号 N 与候选 path/digest。
2. 用 OWNER 账号评论 `/lesson-review reject stage2 production reject verification`；在
   `release` environment 批准运行。
3. 判据（只读 D1）：
   - `lesson_revisions` +1（该 path/digest），`lesson_revision_decisions` +1 且
     `decision='reject'`、`reviewer='Ikalus1988'`（或实际操作 owner 登录）、`reason` 含上面的理由；
   - `lesson_audit_log` +2：`revision_submitted`、`revision_rejected`（无 `lesson_published`）；
   - `lessons` 与 `lesson_source` 不出现该 lesson_id/path 的行；
   - issue 评论含 `lesson-review: **rejected**`、revision/digest。
4. 幂等重放：`gh workflow run lesson-review.yml -f issue_number=N -f decision=reject
   -f reason="stage2 reject replay"`（新 run_id 产生新 key；重放同一决策应返回 `idempotent=true`）。
   判据：所有五张表计数**逐表不变**，没有第二批写入；若增加了行 → 缺陷，停止。
5. 回滚：关闭 canary issue 并留言说明测试完毕；decision/audit 行按规定保留，不删。无公共
   读取面变化（若出现了 `lessons`/`lesson_source` 行，说明 reject 发布路径有缺陷，立即停）。

### 4.2 override（仅 owner；先拒绝无理由，再记录理由放行）

1. 新建合成 issue N2（标题唯一，正文刻意 <400 字符且含完整 Problem/Root Cause/Fix/Verification，
   使真实 gate 只报 `structure overrideable`）。先评论 `/lesson-review evaluate`（只读）：
   判据 `verdict=fail`、`overrideable=true`、`non_overridable=false`、`overrideable_gates=["structure"]`；
   D1 计数不变。
2. 评论 `/lesson-review approve`（不带 override）：判据评论 `refused` 且提示需要
   `override: <reason>`；D1 五表计数不变（零写入）。
3. 评论 `/lesson-review approve override: stage2 production override verification` 并批准
   `release`：判据 `lesson_revision_decisions` +1 `approve` 且 `reason` 含
   `owner override: stage2 production override verification`；`lesson_audit_log` +3
   （submitted/approved/published）且 approved 的 `detail` 含同样 override 文本；
   `lessons` +1、`lesson_source` +1；公开 MCP 搜索/读取出现该 canary，`lesson_source.source_sha256`
   与候选全文 sha256 一致。
4. 回滚：用同标题新 issue 发布一条脱敏/标注为测试的替代 revision（同样走 evaluate+approve），
   把公共投影与其 `lesson_source` 替换；**不要删除**旧 revision/decision/audit/lesson_source
   历史（append-only）。若需要彻底清除正文，等第 4.4 节 owner-only purge 方案落地后另行批准。

### 4.3 幂等（approve 重放不重复发布）

1. 在第 4.2 的 approve 成功后，用
   `gh workflow run lesson-review.yml -f issue_number=N2 -f decision=approve`（新 run_id，正文不变
   ⇒ 同 revision/digest）并批准运行。
2. 判据：返回 `status=approved`、`decided.idempotent=true`；D1 五表计数逐表不变、没有新的
   `lesson_published`；公开读取保持同一内容。若出现重复 audit/decision → 缺陷，停止。

### 4.4 takedown（脱敏替换；物理 purge 仍待实现）

1. 新建与 4.2 canary **相同标题**的 issue N3，正文把合成标记（如
   `SYNTHETIC_PRIVATE_MARKER`) 替换为 `[REDACTED]`；因为路径由 title 决定，会生成同一 path 的
   新 revision（新 revision_id/digest）。先 evaluate 再 approve（同 4.2 流程）。
2. 判据：
   - `lesson_revisions` +1（同 path 新 revision）；旧 revision 行仍保留原标题/标记（append-only
     审计历史）；
   - `lessons` 投影的 `content_md/problem/root_cause/solution/verification/summary` 不再含标记，
     `lesson_source.content_full/frontmatter_raw` 不再含标记且逐字节重建 == 脱敏文本，
     `source_sha256` 更新为新文本；
   - 公开 `misakanet_search/get_lesson` 与 `/api/lessons/raw` 不再返回原标记；旧 decision/audit
     行全部仍在，新增 3 条 audit（submit/approve/publish）。
3. 若标记仍出现在公共读取面：立即停止后续变更并按 fail-closed 上报；现有实现**没有**物理 purge
   通道，需 owner 先批准实现“仅 owner 的 `content_purged` purge”（清空指定 revision 全文与对应
   `lesson_source`、保留 digest/元数据/审计），不可用删行代替。
4. 回滚边界：脱敏替换是追加新 revision，不是可撤销删除；若要回到原内容只能再发新 revision（但
   隐私 takedown 不应回退），审计证据始终保留。

### 4.5 冻结期 intake 收件（只读已证；生产写入清单）

1. 用户批准后，用 `misakanet_write_lesson` 或 MCP `submit_intake` 提交一条明确标注
   `stage2-freeze-probe` 的合成报告，确认返回 `status: pending_review`、issue 创建且带
   `pending-review`（write_lesson）或 `intake,mcp-intake,pending-review`（submit_intake）。
2. 判据：issue 存在、API 响应契约未变；随后可按测试探针约定关闭/评论留痕；不改 `CORPUS_FREEZE`。
3. 解冻清积压（需单独批准解冻 + 外部标签写入）：
   - 先删 `CORPUS_FREEZE`；运行
     `python3 scripts/migrations/unfreeze_intake_backlog.py --json` 记录 `examined`、`pending_review_total`、
     `due`、`deferred_over_limit`；
   - 审核 dry-run 后执行 `python3 scripts/migrations/unfreeze_intake_backlog.py --apply`（脚本在冻结值为
     `1` 时拒绝）；判据：仅 `due` 中 issue 增加 `needs-human-review` 并移除 `pending-review`，
     `deferred_over_limit` 未动；问题家族/已升级/已关闭 issue 未动；
   - 回滚：对误改 issue 去掉 `needs-human-review`、加回 `pending-review`，并复查清单；不删任何
     issue/审计行。

## 5. 本轮验证命令与结果

```text
python3 -m pytest tests/test_stage2_legacy_regressions.py tests/test_unfreeze_intake_backlog.py \
  tests/test_corpus_freeze.py tests/test_lesson_review.py tests/test_d1_revisions.py -q
# 91 passed

node --test workers/intake-freeze.test.mjs
# 2 pass / 0 fail
```

只读生产查询见 §1；生产合成 canary 已于 2026-12-30 按 §4.0 执行（其余生产写入项与物理 purge
仍未做）。
