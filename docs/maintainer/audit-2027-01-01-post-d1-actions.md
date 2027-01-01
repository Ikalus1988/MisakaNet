# D1 之后 intake / lesson Actions 梳理（2027-01-01）

> 依据：Stage 5 已把 D1 作为唯一课程源（Git `lessons/` 已删除、7 个 Git→D1 写回 workflow
> 已退役）；Planner 2027-01-01 决策 + 本日实测。目标：修复被误标的 review band，并把仍服务
> 旧 Git/`lessons/` 或无人队列的 Actions 按 P0/P1/P2 重新归位。**不发布、不写 D1、不放宽
> `lesson-review.yml` 的 `release` 环境与 owner 审批。**

## 0. 今天修了什么（P0，已落地在代码/标签面）

1. **review band 误标修复**（根因）：`scripts/intake_auto_review.py` 对完整低分报告返回
   `decision=review`，但 `.github/workflows/intake-auto-review.yml` 只写了 approve/reject/
   payload/placeholder 分支，`else` 把所有剩余一律标 `needs-info`，于是 167 条完整报告被塞进
   “等提交者补信息”的 14 天关闭时钟。
   - workflow 新增显式 `review` 分支：移除 `needs-info`，加入 `pending-review`（与 worker/
     classifier 的 D1 审核队列一致）；`approve` 分支同时加 `auto-approved` + `pending-review`；
     `reject`/`payload`/`placeholder`/其它分支不保留 `pending-review`。
   - review/approve 评语文案改为 D1 `/lesson-review evaluate|approve|reject` 流程，不再写
     “Lesson will be created in lessons/contrib/”。
   - 存量 210 条 open `needs-info` 实测：**167 条**为 `review` 且可转换（`domain` 可推断、
     body 能过 `intake_lesson_to_file.convert`）→ 通过新脚本
     `scripts/migrations/reclassify_review_band.py --apply` 迁为 `pending-review`（保留类型/
     优先级标签，不关任何 issue）；**26 条**仍缺 Root Cause/Fix → 留在 `needs-info`；**17 条**
     属 question/decision/rejected 等 guard → 未动。迁移后 open 348：`needs-info` 43、
     `pending-review` 172（167 + 5 条 lesson-submission）。
2. **D1 审核入口打通**：
   - `.github/workflows/lesson-review.yml` 的 `issue_comment` 触发面加入 `pending-review`
     （保留 `lesson-submission`、`needs-human-review`）。
   - `scripts/lesson_review.py` 的 `candidate_from_issue` 对缺少/非 canonical 的
     `**Domain:**` 使用内容域推断（与 `convert_intake_batch` 共用
     `intake_lesson_to_file.infer_domain`，规则已抽到 `intake_lesson_to_file.py`，显式合法
     Domain 仍优先）；无法推断时返回可读的 `candidate_not_convertible`。
   - **发现并修复 D1 后 review 必红**：`evaluate_candidate_issue` 原先传 `corpus_root=repo`，
     Stage 5 删除 `lessons/` 后所有候选都 fail-closed `context.corpus_root ... has no lessons/
     tree`。现在通过 `export_d1_snapshots.open_corpus_snapshot`（显式 corpus_dir →
     `MISAKANET_D1_CORPUS_DIR` → 只读 live D1 `lesson_source`，带 manifest/sha 校验）取已验证
     快照；坏快照返回 `corpus_snapshot_unavailable` 拒绝，不回落 Git。
3. **防误关与旧迁移退役**：
   - `scripts/close_settled_intakes.py` 的 `NEVER_CLOSE` 加入 `pending-review`（D1 审核队列
     不再被 7/14/auto-rejected 规则关闭）。
   - `scripts/migrations/rescore_rejected_intakes.py`：`approve` →
     `["auto-approved","pending-review"]`，`review` → `["pending-review"]`，并清 `needs-info`。
   - `scripts/migrations/unfreeze_intake_backlog.py` 退役：旧方向
     `pending-review → needs-human-review` 与 D1 审核队列冲突；现在 fail-closed（exit 2），
     不调用 gh、不改标签。
4. **P1 顺手项**：`.github/workflows/intake-kind-audit.yml` 新建 digest issue 只带
   `intake-kind-audit`，不再塞 `needs-human-review`。

验证（2027-01-01）：定向 pytest
`test_intake_auto_review.py / test_intake_proposal_route.py / test_rescore_rejected_intakes.py /
test_close_settled_intakes.py / test_lesson_review.py / test_convert_intake_batch.py /
test_stage2_legacy_regressions.py / test_d1_revisions.py / test_unfreeze_intake_backlog.py /
test_reclassify_review_band.py / test_intake_kind_audit_gate.py` 全绿（含新增迁移/domain/
snapshot/NEVER_CLOSE 回归）；workflow shape/security 套件 1080 passed / 14 skipped。

## 1. Actions 归位清单（Planner 决策，后续 PR 分批）

### 保留/已补强（D1 真源路径）

- `lesson-review.yml`：唯一审核/发布面；`release` 环境 + OWNER/MEMBER/COLLABORATOR 校验 +
  D1 revisions；本次扩 `pending-review` 触发与 D1 快照门禁。
- `lesson-gate.yml`：必填 `gate` 防回流门（拒绝 `lessons/**`/内容派生/7 个退役写回 workflow），
  保留；不重新承担 Git 语料质量门。
- `question-autopilot.yml`：`close_settled_intakes --apply` 的调度者（保留；`pending-review` 已
  进 NEVER_CLOSE）；`sync-question-answers.yml`、`auto-accept-answers.yml`、
  `consolidate-question-clusters.yml`、`decision-queue-digest.yml`：D1 question/decision 路径保留。
- `issue-intake-triage.yml` + `scripts/intake_triage_classifier.cjs`：维护 `pending-review`，与
  修复后的 auto-review 同向；保留。
- `intake-review-band.yml` + `audit_review_band.py`：只审计 2026-09/10 旧表单缺 Root Cause 的
  `needs-info` 是否收到模板回信；与评分 review band 不是同一类，保留。
- `intake-kind-audit.yml`：每周审计 question 误标；digest label 已去掉 `needs-human-review`。
- 备份/发布类（`d1-backup`、`d1-restore-drill`、`apply-d1-schema`、`publish-dist`、
  `publish-dataset`、`refresh-static-metadata`、`deploy-worker`）不动。

### P1（2027-01-01 follow-up PR 已修，待审合）

> follow-up PR `fix/intake-p1-d1-snapshot`：下面 1 与 2 的静默 `lessons/` 读取、非可转换
> review band 卡死 `pending-review`、rescore catch-all 误标已修；`intake-salvage-digest.yml`
> 与 `heartbeat.yml` 在 `automation` 环境只读导出 D1 快照（缺快照 fail-loud exit 2），
> `/lesson-review reject` 对不可转换 issue 会留评论并移除 `pending-review`（不写 D1）。

1. **`intake-salvage-digest.yml` 的 receipt/done-but-open 静默为空**：`scripts/intake_receipt.py`
   的 `_corpus()` 仍读本地 `lessons/`（Stage 5 已删），`done_but_open.py` 与
   `post_intake_receipts.py` 每天把空当“无遗留”。需要改读已验证 D1 快照（`open_corpus_snapshot`
   / `MISAKANET_D1_CORPUS_DIR`）或显式 fail-loud，并为工作流补快照步骤/只读 D1 访问。
2. **观察面**：`scripts/pipeline_status.py` 只统计 `auto-approved`，应补 `pending-review` 队列
   计数（167 条迁移后需要可见）；`docs/CI.md` / `docs/agents/repo-operations.md` 的队列说明同步。

### P2（单独清理 PR，先不混入 P0；删除前需 owner/Planner 确认）

- 只触发于已删除 `lessons/**` 的 workflow：`lesson-quality.yml`、`lesson-security.yml`；
  它们的 `lessons/` 扫描已早退/不再运行，但不少测试仍断言它们存在，删除需同步测试与文档。
- `lesson-authors.yml`：每天扫 merged PR 新增 `lessons/**`（永远 0），需改为 D1
  `lesson_revision_decisions`/submission 归属口径或退役。
- `provenance-gate.yml`：schedule 已早退、PR 只服务旧 lessons 路径；`check_provenance.py` 仍被
  `lesson_gate_server` 使用，脚本/基线不能删，可把 unit test 留给主 CI 后退役 workflow，或改造成
  未来的 `provenance_network` 审核 job。
- `intake-pipeline-test.yml`：`workflow_dispatch` 写旧 `lesson_drafts` 平行管道（测试记录
  "never run"）；改造成只读 evaluate smoke 或退役。
- `lesson-notify.yml`/`nightly-mirror-consistency.yml`/`ci-lesson-search.yml` 等按生产者是否仍
  存在逐项核对（`lesson-notify` 若无 `new-lesson` 生产者则退役）。

## 2. 仍需 owner / 新范围

- **生产 D1 发布**：`/lesson-review approve`/`reject` 或 workflow dispatch 写 D1 必须走
  `release` 环境 owner 审批；本会话只做代码/测试与 issue 标签修复，未发布、未写 D1、未改
  secrets/variables。
- **P2 删除**：是否删 `lesson-quality`/`lesson-security`/`lesson-authors` 等需 owner/Planner 决定
  （尤其 `lesson-authors` 的贡献归属口径）。
- 旧 `#7646` release 4.0.0 DIRTY 等既有 PR 不在本次 Actions 梳理范围。
