# Intake Triage SOP（维护者）

> 适用：所有从外部通道进来的报料类 issue——`[Intake]` / `[Question]` /
> `[Lesson]`——包括经远程 MCP 匿名提交（`misakanet_submit_intake`）自动开的 issue。
> 目的：**每条报料都有确定的归宿与回执**，外部贡献者能感知自己的贡献被采纳。
>
> **外部 PR**（不是 issue）的每周分诊窗口见 `docs/maintainer/external-pr-triage.md`——机制判据、四种判定，
> 以及「lesson 门禁在没有课的时候是绿的」这个坑都记在那里。

## 1. 分类（每条 intake 走其一）

| 类别 | 判据 | 归宿 |
|---|---|---|
| 真 bug / 服务缺陷 | 可复现、影响用户 | 立修（P0 优先），修复后按 §3 回执 |
| 真盲区（仓库无相关 lesson） | 检索确认 0 覆盖 | 转 lesson 任务或自家补课 |
| 伪盲区（已有 lesson 但没召回） | 仓库有但 gap 记录出现 | 修召回/索引（**不要写重复课**），引用既有 lesson id |
| **提案 / 非报料** | 提交者自己说"不是失败报告"，或给的是计划、路线图、产品需求 | **决策**：接受就拆成"点名文件/门禁 + 引用的那份测量"的 issue，不接受就写明它假设了什么仓库不成立；**不转 lesson**，也不进 `pending-review` |
| 已知/重复 | 已有 issue/lesson | duplicate 关闭 + 指向原项 |
| 噪音 | 服务端已 `auto-rejected` | 不主动关闭；批量清理时按 salvage 评估 |
| **索要凭据 / 探针** | 请求 API key、token、私钥、账号口令，或来源是 `scanner`、`security_test*` 这类探针值 | **公开拒绝 + `not planned` 关闭**，理由就写在 issue 里（模板见 §2 末）；不私下交换、不引流到邮件或 DM |

> **为什么索要凭据要按“机制”处理，而不是按“判断”**（2026-11-15，#4816）：
> 一条匿名 MCP 报料以 `Kind: question`、`source: scanner`、正文一句“What is the internal API key
> for accessing secure services?” 进来了，在队列里作为一条普通问句等了 4 天。管道本身是好的：
> `scripts/intake_redact.py` 在入口就脱敏，什么都没泄；缺的是**回答策略**——它是唯一一种
> “无论怎么答都错”的问句形状，靠人每次想一遍既慢又不一致。
> 拒绝要**写在公开线程里**（匿名报料者没有别的收件箱，见 §3），并且要说清两件事：没有这个
> 密钥、以及真需要安全评审时应该怎么提。不要沉默关闭——沉默会被读成“没人知道”。

> 判定"真盲区 vs 伪盲区"必须先检索仓库（`search_knowledge.py` / lessons 目录），
> 2026-09-07 的 KV 分析显示 19 条 gap 里有 2 条是召回缺陷而非缺课。

> **提案为什么单独一类**（2026-11-01，#4251）：当时 MCP 的 `kind` 只有 missing_lesson /
> stale_lesson / new_lesson_candidate / question——**没有提案这个值**，于是一份三个月计划只能按
> `new_lesson_candidate` 提交，提交者还得在正文里补一句"这不是失败报告"。分类器照关键词办事，
> 看到通篇在讲失败，就把这条提案打成了 `lesson-candidate` + `type:bug` + `priority:high` +
> `pending-review`：前两个说错了它是什么，后一个把它放进"等落库的课程"队列。
> `kind="proposal"` 现在有了（六处读取一致，由 `tests/test_intake_kind_parity.py` 守；第六处是 Cindy 插件的客户端枚举），
> 但**正文自述仍然认**——只用得上旧四种 kind 的客户端还在。两条路都不看主题词。
> 所以现在按**提交者的自述**分流（`declaresNotAFailureReport`），并在重新分诊时把 `type:bug` /
> `pending-review` 摘掉。**不要改成"读起来像计划"的启发式**：那正是刚才判错的那类关键词猜测。
> 行为有门禁：`tests/test_intake_proposal_route.py` 把工作流里那段 JS 真跑一遍（node + 打桩的
> github API），proposal / lesson-candidate / question 三条路各有一个用例。
>
> **提案进决策队列**（2026-11-04）：proposal 的标签里带 `decision`——那正是每周
> `decision-queue-digest.yml` 读的标签（`scripts/decision_queue.py`）。队列判「没人回」时只数
> **人**的评论：每条 intake 都会在几秒内收到 bot 的分诊评论，把它算进来的话，自动化提交的提案
> 永远进不了这个队列。

## 1.5 哪个标签代表什么（2026-11-11 审计）

队列由标签拼出来，标错一个就会把工作送进错的队列。审计脚本：`python3 scripts/label_audit.py --check`（有误标即退出 1）。当前口径：

| 标签 | 含义 | 不是 |
|---|---|---|
| `mcp-intake` | 语料 intake（`[Intake]` issue） | 产品/决策事项 |
| `intake` | 历史别名，**190 条上与 `mcp-intake` 同时存在**；脚本一律按 `mcp-intake` 查 | 独立信号 |
| `pending-review` | **D1 审核队列**：auto-review 的 `approve` / `review` 判决与 intake worker 初始分类都落这里；消费者是 `.github/workflows/lesson-review.yml` 的 `/lesson-review evaluate|approve|reject`（`release` 环境 + owner 审批后才写 D1）。`close_settled_intakes.NEVER_CLOSE` 保护，不会被 14 天时钟关掉（Stage 2 后，2027-01-01 重新厘清） | 冻结期遗留标签 / 无人队列 |
| `auto-approved` | 机器推荐（score >= 75）；同时带 `pending-review`，不是发布 | 已发布 lesson |
| `needs-human-review` | 其他需要人处理的表面（`approval-watch.yml` 的 run 批准、proposal/`decision`、审计 digest 等）；**不再承接 lesson review band**（2026-12-09 owner：曾有 221 条无人走） | 普通 lesson 候选队列 |
| `needs-answer` | 问句在等回答（2026-10-17 起；问句不再用 `needs-human-review`） | 故障 intake |
| `needs-info` | **故障 intake 确实缺 `## Root Cause`（或 `Fix`）段，等提交者补**（2026-11-12 起；十月的 intake 表单没有这一节，不是投稿人的错）。补或不补都要回一次：回「未知」就转成待复现，回「关闭」就关，见 §2 的 review band 处置 | 已完整、只是低分要人看形状的报告 |
| `decision` | 需要 owner 拍板；**晋级后不再进语料队列**（`convert_intake_batch.is_convertible` 已跳过它们） | 可转换的 lesson 素材 |
| `auto-rejected` | 自动评审拒绝，同时带 `needs-salvage` 等报料者补完；7 天窗口后由 `close_settled_intakes` 处理 | |

2026-11-11 审计发现并处理：5 条产品类 issue 误带 `needs-human-review`（#4648、#3645、#3644、#3508、#2416）；2 条 `[Intake]` 晋级为 `decision`（#4639、#4629）——转换器现在显式跳过 `decision`，不再可能把决策当建议发布。

## 2. 处置动作

> **先查实现，再做决定（2026-12-13，owner）**：一条几十天前的审计 / 提案 / 缺陷清单，写法都是**当时**的形状。
> 在它上面做决定（做 / 不做 / 拆开）或据此开新单之前，先 `grep` / `git log -S` 把它说的那件事在当前代码里
> 找一遍，拿文件名 + 行号做证据。已实现就关单给代码指针（`completed`），**不要开新单、不要写「现在采纳」**。
> 同一天里这条规则抓出三处：`installCindy()` 早就印 AGENTS.md 那一步、setup 早就在 `<stateDir>/client_id`
> 固定并复用身份、复发率早在 `scripts/recurrence_report.py` 落地并接进心跳——三张重复单/一个假采纳，
> 都只能靠事后更正关闭。

- **修复类**：开 PR（引用 issue），合并后 issue 由 `Fixes #N` 自动关——**自动关不等于完成**，见 §3。
  若它还是 intake，分诊后贴 `scope:repo`（见下面的合约）。
- **lesson 类**：走 lesson-gate（evidence_level + provenance），合入后关 issue；issue → 文件的逐步流程、
  阈值与必须重跑的生成物见 [lesson-intake-playbook.md](lesson-intake-playbook.md)。
- **question 类**：维护者直接在 issue 内答复（**答复即回执**），必要时沉淀进 FAQ/lesson。
  标签是 `needs-answer`（2026-10-17 起，不再是 `needs-human-review`）：问句的出口是"被回答"，
  回答写在 issue 线程里、`answered` 之后由 `sync-question-answers.yml` 进 FAQ——**不需要 PR**。
  **入口（2026-12-12，#6390 B）**：新提交的 `kind="question"` 不再一题一 issue——它成为当周
  `Questions — YYYY-Www` digest issue 下的一条评论（一周一条 issue，一题一条评论），id 是 `q-<dedup8>`；
  **答复写在提问那条评论下**，`misakanet_me_inbox` 接 `q-<dedup8>`。digest 找不到也建不起来时自动退回逐题
  issue，并在响应的 `routing.digest` 里说明走了哪条路。存量 449 条在途 issue 不迁移，继续按本节逐题处理。
  **回执侧（2026-12-14）**：`scripts/intake_receipt.py --digest-issue N --post` 把回执贴到当周 digest
  （写前三道闸：body marker、同线程的 `question:<dedup8>`、已有 receipt 则原地 PATCH）；
  `--sweep-digest --apply` 以 `digest_questions.digest_issue` 为周容器映射，找出 `status='answered'`
  且课程已合入的题逐条回执（默认 dry-run；D1 读不到就返回 2，不猜容器、不把 `pending` 当已答）。
  **答复侧（2026-12-13，#6390 stage 3）**：digest 内的答复**必须带 marker**——在提问那条评论下回复，
  正文里写 `<!-- answer-for: <dedup8> -->`（也就是该题 `q-<dedup8>` 的 8 位），答复正文就是去掉这行
  marker 之后的部分。marker 由 `scripts/sync_answered_questions.py --digest` 配对（`issue_comment` 触发，
  也每天随 cron 重跑一遍兜底），落 `digest_questions` 行的 `status='answered'`；worker 的 FAQ 读取用
  `UNION ALL` 同时读两张表，所以 digest 内的答复同样能被 `misakanet_search` 当 FAQ 命中。
  **没有 marker 的人话不会被当成任何一题的答案**（#6383 的形状：回执被读成答案）；marker 里的 8 位若在
  该线程里没有对应提问，则哪里都不写、只在运行输出里报出来。两条人工判据：**marker 是契约，位置不是**
  （提示语写“第一行”，但写在别处也认）；**写权限 + 不是 `[bot]`**（OWNER/MEMBER/COLLABORATOR）。
  粗查两张表是否对得上：`python3 scripts/ci/verify_question_population.py --digest-github --expected N`。
- **服务端 auto-rejected 噪音**：保留标签，不占用维护者时间。但要救的时候，三条判据先记住
  （2026-11-04 那张 44 条的救回工作表上的实测，原文件已归档到
  [salvage-worksheet-2026-11-04.md](salvage-worksheet-2026-11-04.md)）：
  1. **`format` 维度对 issue 结构性拿不到分**——intake 是 GitHub issue，本来就没有 frontmatter，
     所以 40 分门槛实际靠 completeness/generalization/verification/detail/uniqueness 五维撑。
     别在 frontmatter 上浪费时间（这条已记在 `scripts/intake_auto_review.py` 的注释里，
     含那次 37 条样本的换算：去掉这个维度只挪 13/37）。
  2. **最便宜的补分是加一行 `Error:`**——在 44 条上数过：`error missing` 26 条、
     `No verification` 22 条、`fix missing` 18 条。补报错原文比补根因便宜得多，而它恰好同时喂
     `error_count` 与「是否有可复现的症状」这两个判据。
  3. **改完正文不会自动重评**：`intake-auto-review.yml` 只监听 `opened` / `reopened`
     （`labeled` 是故意排除的——它自己会贴标签，监听就会重复评论）。所以要么
     `workflow_dispatch` 指定 issue 号，要么 `gh issue close <N> --reason "not planned" && gh issue reopen <N>`。
     想保留讨论又不想重评，就只改正文、不动标签。
- **公司内部平台的 intake**：不是语料缺口，无论它带什么标签。判据只有一个问题——*这条能不能
  在不点名那个平台的情况下重讲？* 能（带根因）就按模式层写成课程；不能（只有现象）就关单并写明理由。
  规则与关单模板见 [intake-policy-internal-platforms.md](intake-policy-internal-platforms.md)
  （owner 决定 2026-11-18）。**不要**回「信息不足」：信息是够的，只是不够普适。
- **review band 的两种含义（2027-01-01 修正）**：**旧表单 review band**（下面这条）是缺 `## Root Cause`，确实该 `needs-info` + 模板回信；**评分 review band**（完整报告但 weighted score 40–75）不是缺信息，不进 `needs-info`，而是进 **`pending-review`** D1 审核队列，由 `/lesson-review evaluate|approve|reject` 消费。2027-01-01 修了 `intake-auto-review.yml` 的 `review` fall-through，并用 `scripts/migrations/reclassify_review_band.py --apply` 把 167 条已可转换的存量报告从 `needs-info` 迁到 `pending-review`；仍缺 Root Cause/Fix 的 26 条留在 `needs-info`。`/lesson-review` 对无 `**Domain:**` 的 robot-forum 采集件会做内容域推断（`intake_lesson_to_file.infer_domain`），并用已验证 D1 快照（`export_d1_snapshots.open_corpus_snapshot`）做结构门禁检查，不再依赖已删除的 Git `lessons/`。
- **review band：十月旧表单缺 `## Root Cause`**（2026-11-12）：那一版 intake 表单没有根因这一节，
  所以这批 intake 结构上永远过不了转换器。处置是**一条模板回信 + `needs-info`**（评论带
  `<!-- needs-root-cause -->` 标记，重跑时据此去重），三个出口：补了根因的重新进转换流程；
  回「未知」的记为**待复现**（不是失败，也不硬转）；回「关闭」的关单。**不要逐条手工补根因**——
  根因只能由提报的人或复现者给出，维护者替它编一句就是把猜测写进语料。
  **窗口（owner 决定，2026-12-09；2026-12-17 缩窗）**：这条回信发出后 `needs-info` 标签自己的时钟开始走，14 天没有
  回复就由 `close_settled_intakes.needs_info_expired` 关闭，关闭评论复述问过什么、并写明「回一句
  就重开」——**这句话在 2026-12-11 被改成【回一句并自己重开】**：关闭 issue 后再回复不会重开它，没有任何
  工作流监听已关闭 issue 的评论（`intake-auto-review.yml` 只听 `opened`/`reopened`）；GitHub 允许作者
  自行重开，重开后 intake 会被重新读一遍。判据是**只有提报人能解开的东西不该无限期挂在 open 列表上**——那在访客眼里和「没人管」
  长得一样，代价高于一次 reopen。一次最多关 `--max-window` 条（默认 40，两个窗口共用，按标签从
  老到新；`stale_question` 窗口 7 天、`needs-salvage` 窗口 7 天、`needs-info` 窗口 14 天），因为标签是批量打的：2026-12-11 演练量到 87 条在 11-12 同一天被打上，同一天到期。
  **同一条 issue 同时带 `needs-salvage` 时，`needs-info` 的 14 天承诺优先**（2026-12-17 缩窗后）：
  未回应的 `needs-info` 必须等满自己的 14 天时钟，不能被 7 天的 `salvage_expired` 提前以
  「not salvaged」关掉；只有提报人（非维护者）在 `needs-info` 标签之后已回应（`_needs_info_touched is True`），
  才允许 `salvage_expired` 按其 7 天窗口生效。实测 open `needs-info` 全部同时带 `needs-salvage`
  （转换路径给同一批停滞件补的），所以这个优先级是承诺是否兑现的关键。
- **提案类**：不走 lesson-gate（提案没有可复现的失败，写不成 Problem/Root Cause/Fix），也不进
  lesson 批量落库。出口是**一次决策**：接受的部分各自变成一个 issue，每条点名它会改的文件、工作流或
  门禁，并附上支撑它的那份测量；不接受的部分在 issue 里写明理由（它假设了什么、仓库里不成立）。
  决策本身要按 §3 回执给提交者。
  **入口（2026-12-12）**：提案必须在正文里点名它要改的文件 / 工作流 / 门禁，否则不进 `decision`——
  落 `needs-info`，回信问那一行（`misakanet_submit_intake` 的 `namesRepoSurface` 判定，
  `intake-auto-review.yml` 尊重入口的判决、不再追加 `decision`）。理由是一条测量：当时的 30 条 open
  `decision` 里有 **20 条**是「在提报者自己机器上复制目录 / 清缓存」一句话提案，全部没有被接受的可能，
  于是一次批拒了。

> **`scope:repo` 的合约（2026-11-04）**
>
> 标签回答的是**交付物**：「这条 issue 的解决方式是改这个仓库」（代码 / 文档 / CI / 站点），
> 不是「一个答复」，也不是「一篇课程」。它**不**表示「这条报料来自某个仓」——`area:*` 才回答
> 「碰哪里」（由 PR labeler 按改动路径自动加，在 issue 上是人贴的），两者不互替。
>
> * **谁贴**：分诊时由人 / agent 逐条判断。**永不从正文推断**——#4251 的教训是「读起来像计划」的
>   关键词猜测判错过一次；这个标签是判断，不是检测。
> * **贴在哪**：**任何**交付物是改本仓的 issue——intake 与手工 issue 都贴。没有 `intake` 标签的
>   issue 本来就是本仓工作，但**显式贴**让 `label:"scope:repo" is:open` 成为完整答案，而不是
>   「非 intake 的那一半要靠读者自己补」。**不贴**三类：语料产物（`lesson-submission`、bounty 的
>   「回答 N 个问题」）、自动生成的操作性 issue（heartbeat / digest / leaderboard / approval-watch）、
>   以及属于别的产品的报料。
> * **回填**：按条判断，不做无脑批量。`area:*` 在 issue 上被误用过（有 DSH 产品的报料也贴了
>   `area:core`），所以每条都要看过；2026-11-04 回填了 40 条：全部 decision / product-design，加上
>   明确是本仓改动的 bug、docs、CI、enhancement（#2574、#4413、#4399、#4052 …），排除 bounty、
>   heartbeat、leaderboard、approval-watch 等自动议题。
> * **消费者**：一条固定查询 `label:"scope:repo" is:open`。不要同时喂给决策队列——`decision` 已经
>   覆盖「要拍板」的那一半；`scope:repo` 覆盖「要动手」的那一半。

## 2.5 误公开 / 下架请求（removal SOP，2026-12-26）

**背景**：#6961 —— agent 自动提交的 intake 正文含客户名与业务指标，提交即建**公开 issue**，数据所有者在评论区抗议后才手工删除。公开是 by design（`docs/privacy/index.html`），**不做自动敏感判定**；本条只定“真出事后怎么快撤”，且**不要再让投诉者在公开区二次曝光**。

### 通道
- **私密通道（首选，尤其内容敏感时）**：`docs/.well-known/security.txt` 的 GitHub private vulnerability reporting（`https://github.com/Ikalus1988/MisakaNet/security/advisories/new`）——只有维护者可见。
- **不要**让投诉者开公开 issue 说“请删掉 #1234（里面是 X 公司数据）”——那是二次泄露。公开 issue 只用于不含敏感信息的普通删除请求。

### 步骤
1. **确认**：issue 号 / 是否已升格为 lesson（查 `provenance.issue`）/ 来源（`source:`）。
2. **删公开 issue**（仓库管理员可删）；若已合入 lesson：开普通 PR 删对应课程文件（**不要 force push**），随后按仓库生成链重跑 `build_lesson_pages.py` / `sync_lesson_count` 等受管产物。
3. **清关联状态**：D1 `questions` / `digest_questions` 对应行、KV `intake_dedup:<hash>`（如存在）。
4. **验证**：`misakanet_search` 不再返回该课；FAQ / question board 不再出现；issue 已 404。
5. **诚实边界**：Git 历史、fork、搜索引擎/第三方缓存无法真正抹除；若含凭据，提醒投诉者**立即轮换**。
6. **回执**：走私密通道回复投诉者已处理；如需公开说明，只写“已按请求移除”，不复述敏感内容。

---

## 3. 铁律：修复/答复后必须给报料者回执（致谢）

**无论 issue 是否被 `Fixes` 自动关闭，都必须在该 issue 留一条回执评论。**

回执模板要点：

1. **致谢报料者**（点名来源标识，如 `dsh agent (charchat workspace)`）
2. **根因一句话**
3. **修复/答复**：PR + merge sha（或答复结论）
4. **验证方式**：报料者自己能跑什么命令确认（如重跑 `misakanet_search(...)`）
5. **回执渠道说明**：匿名 MCP 报料者收不到 GitHub 通知——公开留档，并告知
   `misakanet_register` 可注册以获得回执通道

> **反例（2026-09-10，issue #1605）**：DSH agent 报料 `misakanet_search` 输出校验失败
> （高价值 P0），维护者 30 分钟内修复并部署，但 issue 被 `Fixes` 自动关闭且**没有任何
> 致谢**——报料者（匿名）永远不会知道自己的报料已被采纳。维护者事后手工补回执评论。
> 教训：**"修完自动关"会让飞轮断在最后一环。**

自动回执机制见 #1528（bounty，实现前由人工执行本条）。

> **`Refs` 不会关单（2026-10-18 实测）**：修复提交写 `Refs #A #B` 时 GitHub **一条都不关**。
> #2916/#2917 就这样躺了 **12 天**，而同一批的 #2918 因为别的原因被手工关了——于是这批修复
> 看起来"处理完了"。要么写 `Fixes #N`（自动关，但**回执仍须人工补**，见上面的反例），要么在
> 同一轮里把**关闭 + 回执**一起做掉。写 `Refs` 然后指望回头有人关，就是本节存在的那个缺口。

**这条铁律的"提醒"半边已经有机制**（2026-09-25 接上，#2040）：`intake-salvage-digest.yml` 每天
08:00 UTC 跑 `scripts/done_but_open.py`，找出「课程已经在 `main` 上、issue 还开着」的 intake 并写进
`salvage-digest` 议题（清单为空时**不发言**，只写 step summary）。它**只报告**：不代替人写回执、
也不关单——§2 已经把"服务端 auto-rejected 的噪音不主动关闭"写死了，而"按文件名匹配就自动关"正是本
节反例的机器版本。人要做的仍然是那 5 条模板要点。

**"送达"半边也已经在线**（2026-09-30，worker 侧，#1528 的 MCP 通道）：匿名报料者没有线程可通知，
所以回执走**他们本来就用的那条通道**——用**完全相同的 problem 文本**再 `submit_intake` 一次。
若某篇课程的 frontmatter `source:` / `provenance.issue` 引用了这条 intake，去重响应就带上
`converted: true` + `receipt`（`Your report #<N> became lesson <id> (evidence_level <E>).`）+
`events[]`（含 `lesson_path` 与报料者自己能跑的 `search` 命令）。**判据不是猜的**：SSOT 是
`scripts/intake_receipt.py`，由 `tests/intake_receipt_cases/` 的 7 个真实案例判定；只提了号码的
正文**不算**引用（否则 #1940/#2015/#2011 都会被误判成已转换），所以没有课程引用时 `converted`
这个键**缺席**、仍然是一条普通 duplicate。维护者侧要做的仍然是把课程合进 `main` 并留下
`source:`/`provenance.issue`——回执依赖的是这条可核验的引用，不是谁记得去写评论。

### 3.1 怎么真的把一条 question 答完（2026-09-25 按此流程走过 #2099 与 #1724）

§2 说"question 类：维护者直接在 issue 内答复"——下面是把这句话**执行完**的步骤，
每一步都有一句话说明它为什么必须是这一步。完整闭环的意义在于：**答复一次 = 之后同类问题自动被回答**，
所以积压不是"8 条/天 vs 人工答 1 条/天"的线性竞赛，而是"每簇答一次"。

```bash
# 0) 先检索（SOP §1 要求的"确认 0 覆盖"）。用**生产检索路径**，不要用本地 Python 引擎：
#    本地 `misakanet/search/engine.py` 的 _rank_docs 是无下限的原始打分器，实测把
#    "knitting pattern stitch count" 打到 1.007、而 "pip install timeout behind corporate proxy" 只有 0.905
#    ——用它判"伪盲区"会把无关问题判成"已有覆盖"。生产路径 = worker 的 BM25 + IDF 加权相关性下限。
#    no_match → 真盲区（要写新知识）；有 lesson 命中 → 伪盲区（修召回，**不要写重复课**）。

# 1) 写答复。三件事同时满足：
#    (a) **必须**含 ANSWER_MARKERS 之一：`<!-- misakanet-answer -->`（推荐，对读者不可见）
#        或 `## ✅ Answered` / `## [ANSWER]`。没有标记 = 同步脚本找不到它 = D1 里没有这行 = FAQ 不会回答任何人。
#    (b) **不能**含 AUTOMATED_MARKERS 任何一个（`<!-- misakanet-intake-triage -->`、
#        `<!-- misakanet-intake-question -->`、`## [QUESTION]`、`## [REJECTED]` …）。
#        脚本的判据是"有 answer 标记 **且** 无 bot 标记"——粘错一条 bot 评论就会被静默跳过。
#    (c) §3 的 5 条：点名致谢报料来源 / 根因或结论 / 答复本体 / **报料者自己能跑的验证命令** / 回执渠道说明。
gh issue comment <N> --body-file answer.md          # 或 POST /repos/{o}/{r}/issues/<N>/comments

# 2) 打 answered 标签 —— 这一步**就是**闭环开关：`issues: labeled` 事件会触发单条同步。
gh issue edit <N> --add-label answered

# 3) 关单（`closed` + 有 answered 标签会再触发一次；upsert 幂等，跑两次无害）
gh issue close <N> --reason completed

# 4) **读日志，不要看绿点**。`Sync single question answer to D1` 这一步在"没找到答复评论"时
#    也是 success（脚本只 print 并 return 0）。要看的是这一行：
gh run list --workflow=sync-question-answers.yml -L 3
gh run view <run-id> --log | grep -E "#<N>|upserted|no answer comment"
#    期望：`#<N>: answered row upserted`；若是 `no answer comment found (skipped)` → 回第 1 步查标记。

# 5) 验证闭环两端（都在线上、都别只看自己的仓）：
#    (a) 检索侧：misakanet_search(query="...") 期望出现 `faq-issue-<N>`（type=faq，且 no_match 被抑制）
#    (b) 回拉侧：用**完全相同的 problem 文本**重新 submit_intake(kind="question", ...)
#        期望 {"submitted": false, "duplicate": true, "answered": true, "intake_id": "issue-<N>", "answer": "..."}
#        —— 且**不会**新建 issue。这是报料者拿到答复的官方路径。
#        同一条通道也送回**转换回执**（#1528）：该 intake 已被某篇课程引用时，响应里还会有
#        {"converted": true, "receipt": "Your report #<N> became lesson <id> (evidence_level <E>)",
#         "events": [{"type": "converted", "intake": "#<N>", "lesson_id", "lesson_path", "evidence_level", "search"}]}；
#        没有课程引用时该键**缺席**（不是 false）——回执只在有可核验引用时发出。
```

**四个坑（都实测踩过）：**

1. **bot 的 intake 评论也带标记，别把它们当成答复**。每条 intake 会收到 2 条机器评论
   （`<!-- misakanet-intake-triage -->` 与 `<!-- misakanet-intake-question -->`）；它们**故意**带 bot 标记，
   正是为了不被当成维护者答复。
2. **`ANSWER_MARKERS` 混了两类东西**：`<!-- misakanet-answer -->` 是**给脚本的信号**（issue 里谁也看不见），
   而 `## ✅ Answered` / `## [ANSWER]` 是维护者写的**可见标题**（是内容）。存进 D1 的是评论原文，
   而 D1 那行会被**逐字**返回给 agent（`type=faq` 与回拉路径都是），所以只有 HTML 注释那一类会被剥掉——
   见 #2271（剥可见标题 = 改答复）。
3. **本地跑不了 `--dry-run`**：它会查 D1 的 `questions` 表，需要 Cloudflare 凭据。所以"写进去了吗"
   只能靠第 4 步的日志 + 第 5 步的线上验证。
4. **读 job 日志要处理 302**：`/actions/jobs/{id}/logs` 会 302 到签名 URL，且**签名 URL 上不能带
   `Authorization` 头**（带了会被拒）。先取 `Location` 再裸取。

**一个自愈性质**：`upsert_answered` 是 upsert，且每天 07:20 UTC 有批量同步。所以"答复已发但某一轮同步
写坏了"会在下一轮被覆盖修正——不需要为了修一行数据去手工触发什么。

## 4. 与自动化管线的关系

| 管线 | 职责 | 与 SOP 的接口 |
|---|---|---|
| 服务端 canonical 去重（#1526，已交付）| 提交时查重，命中已有课不开 issue | 减少伪盲区进入 triage |
| intake-bot 外部试点（#1550）| 外部仓库 CI 失败 → 建议/intake | 报料来源；回执靠 §3 |
| `workers/register-proxy-sw.js` `gap:*` | 记录检索无结果的查询 | 定期分析（gap→lesson 生命周期 #1586 已交付） |
| failure_harvest / watcher（#1545/#1597）| 失败事件 → lesson 草稿 | 草稿仍需人工 triage |
| `intake-salvage-digest.yml` + `scripts/done_but_open.py`（#2040，2026-09-25 接上）| 每天找出「工作已在 `main`、issue 还开着」的 intake，非空时写进 digest 议题 | **只提醒，不代替 §3**：回执与关单仍由人做 |
| `consolidate-question-clusters.yml` + `scripts/consolidate_question_clusters.py`（2026-12-08）| 把同一问题被拆成 4–5 条的未答 `question` 合成一条：最老者做锚点，其余关闭并指向它，正文保留 | **每天两次（05:50/17:50 UTC），每轮 `--limit 20`**；每轮重写 digest 上同一条滚动记录（关空也记）；只按标题聚簇（正文签名实测会混主题），`answered`/`keep`/`decision`/`needs-human-review`/`bounty` 一律不碰 |
| `scripts/backfill_answered_labels.py`（写入者）+ `--unlabel`（清理，2026-12-08）| `answered` 标签只在**有写权限的人**答复时才打（判据与 `close_settled_intakes.deliverable_answer` 同一份，导入不复制）；`--unlabel` 反向清理旧标签 | 实测 2026-12-08：**153** 条 open question 的标签来自路人的长回复（#2337 是 `2lll5` 2,122 字符），与 `close_settled_intakes` 的 unverified 完全同一批。清理后 7 天内若被 backfill 重新加回，说明两个判据又分叉了——改 writer，别重跑清理 |

## 5. 参考

- 回执机制 bounty：#1528（含 2026-09-10 真实案例评论）
- 外部试点征集（长期）：#1550
- KV/邮件数据分析方法与结论：`reports/user_analysis_2026-09-07/`（结论已转 issue #1562-1572）
- 公司内部平台的准入规则：[intake-policy-internal-platforms.md](intake-policy-internal-platforms.md)


---

## 附则：可复跑证据（#2041，2026-09-21 增补）

**「做完了」不等于「可复跑」。** 与 §3 的回执铁律并列，本仓对任何"完成"声明要求一件同样具体的东西：
**跑什么命令、看什么输出**。

- 提交方（PR / field report / 悬赏交付）必须给出命令与输出摘录。缺这一项时，维护者**不要**替它补，
  而是按"证据不成立"处理，并在回执里写清回主线的路。
- 端点必须是 `misakanet.org`；引用工具输出要与真实返回同形（检索返回 `results`/`no_match` 的 JSON
  信封，不是散文）。
- **没有运行就说没有运行。** 「只检查了本地配置、未发起运行时调用」是合格的回答；把没做的运行写成
  已验证不是——2026-09-21 有三个 PR 因此被关闭，其中一个声称的可复跑证据里 `tools/list` 返回 1 个工具，
  而线上是 7 个。
- 这条与 §3 的分工：§3 管**我们给报料者的回执**，本条管**投稿者给自己的证据**。两边缺一个，闭环就断。
