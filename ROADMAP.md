# MisakaNet 4-Month Roadmap

Last updated: 2026-12-05（上一版：2026-11-23，原文保留在下方，未改写）

> **要看"今天是什么状态"，先看下面两节 2026-12-05 与 2026-12-04 的裁定。**
>
> **本节 [`2026-12-05 裁定`](#2026-12-05-裁定--漏斗的两个计数器不是决策锚-analytics-engine-已建-npm_token-已结项)
> ——`register_named` 为什么不能当决策锚、`activate_24h` 为什么几乎为 0、Analytics Engine 是否已建、
> `#2113` 结了没有。**
>
> **紧接的 [`2026-12-04 裁定`](#2026-12-04-裁定--复发率已经实现并接入每日心跳a-的-kpi-有了数字)
> ——把 §四 里那条"复发率 ❌ 未实现"改判成"已实现并每天自动读一次"，并给出复发率现在的唯一口径。**
>
> **再往前是 [`2026-11-23 裁定`](#2026-11-23-裁定--安装量的总量跟发布节奏走基线是平的队列的一半是生成物)
> ——三条读数各自的实测、安装量为什么跟着发布节奏走，以及"先修读数，再决定投内容还是投分发"那条排序。**
> 再往前是 [`2026-10-28 裁定`](#2026-10-28-裁定--adr-0002-结项③-的验收第二半失守三条工作线入册)
> ——③ 的验收两半分别是什么结果、三条工作线、里程碑 1 的四个环节各完成到哪，
> 以及 L2 为什么被降为"不做"。
>
> **要看"计划本身"（A/B 与里程碑 1/2/3 的框架），看 [`2026-10-17 定位与三个里程碑（owner 决定）`](#2026-10-17-定位与三个里程碑owner-决定)
> ——它是那套框架的唯一对外口径，README 的「Where it is going」写的就是它。10-28 的裁定不改框架，只改状态。**
> 再往下 [`2026-10-16 增量 — 三条从未写进路线图的自动化工作线`](#2026-10-16-增量--三条从未写进路线图的自动化工作线)
> 是那一轮的增量记录。`2026-10-02 更新 — 交付、在飞与 KV 迁移到 D1` 已降为上一轮的记录：那一轮把它的
> "在飞 / 未验证"条目逐条实测改判（已完成项、版本与 tag、intake conversion receipt），并按它自己写的
> 排序依据动过一次顺序——每处都留了日期与证据。`2026-09-16 更新 — 五层拼图与优先事项` **与更早各节一字未改**：
> 2026-10-16 的重测裁定集中写在该节的「2026-10-16 重测裁定」块里（本仓惯例：旧条目只加状态裁定，不改写历史）。
> 下面 2026-08-22 的原文全部保留，只作历史记录：其中的版本号、课程数、工具数都已前移，
> 逐条状态裁定（已完成 / 已过时 / 已放弃 + 理由 + 证据）写在 09-16 那节的「旧条目状态裁定」里。
>
> **本文是唯一对外路线图**：`README.md`（Roadmap 节）、`README.zh-CN.md`、`README.ja.md`、
> `CONTRIBUTING.md` 都只链接 `ROADMAP.md`。`docs/roadmap/` 下的四个文件与
> `docs/rfc-280-90-day-roadmap.md` 是历史材料（提案、任务拆分、bounty 描述），没有对外入口链接，
> 且已被本轮内容取代。

This roadmap covers August-November 2026. It is biased toward one practical
flywheel. The November section integrates competitive analysis findings from
TeamMemory and WeKnora research (#1162-#1168).

```text
private intake -> classification -> maintainer demand board -> curated lesson/rescue/issue
```

MisakaNet should stay offline-first and Git-backed. External listings are useful
"amplifiers", not the product itself.

## 2026-12-05 裁定 — 漏斗的两个计数器不是决策锚 Analytics Engine 已建 NPM_TOKEN 已结项

> 本节和下面各节一样是**状态裁定，不是新承诺**：旧条目一字未改。三条各自附实测与复现命令，
> 然后是它们共同的结论：**一个数要能被读出来，也要能被信；一个恒等于另一个的数不是读数。**

### 一、`register_named` 不能当决策锚（2026-11-26 → 2026-12-04 实测）

`#5688` 于 2026-11-24 上线 `funnel.register_named`（带 `client_id` 的注册）与 `funnel.activate_24h`。
**上线后的 9 天里，`register_named` 与 `register` 逐日完全相等**（`GET /api/funnel?days=9`）：

| 日期 | register | register_named | activate_24h | search |
|---|---|---|---|---|
| 2026-11-26 | 459 | 459 | 0 | 539 |
| 2026-11-27 | 605 | 605 | 1 | 776 |
| 2026-11-28 | 476 | 476 | 0 | 1117 |
| 2026-11-29 | 768 | 768 | 2 | 1261 |
| 2026-11-30 | 754 | 754 | 1 | 749 |
| 2026-12-01 | 881 | 881 | 0 | 712 |
| 2026-12-02 | 908 | 908 | 0 | 1190 |
| 2026-12-03 | 886 | 886 | 1 | 760 |
| 2026-12-04 | 532 | 532 | 0 | 393 |

**为什么**：自动化调用**也**带一个随机 `client_id`（工具描述只说"不带名字每次都新建节点"，
反过来说"带了名字"并不能证明是谁），而 `client_id` 只是一个**自填字符串**——它不是身份。
所以这一列分不出"人"和"churn"，它恒等于总数。

**裁定**：

1. **`register_named` 不再作为任何决策的锚。** 11-23 裁定 §二.3.a 想用它回答"这 500–1,000 个新节点
   里有多少是某个客户端第一次来"——**这个数现在读不出来**，它就是 `register`。
2. **写入与计数一律保留。** 它仍是观测值：删了会连证据一起删掉，而"它恒等于 `register`"本身
   就是要留着的那条证据。**只在报告层声明它不能作决策锚**——`scripts/heartbeat_report.py` 现在把
   这句话与漏斗数一起打出来，`docs/analytics/first-call-funnel.md` 里对应两条写了同样的裁定。
3. **"内容 vs 分发 vs 激活"这个决策暂时不靠漏斗做。** 11-23 裁定 §三 把"激活"列为"现在证据最强的
   第三个选项"，那句话的前提是激活能被读出来——今天它不能（见 §二）。

### 二、`activate_24h` 为什么几乎为 0（是机制，不是用户）

`recordActivation`（`workers/register-proxy-sw.js:4542-4553`）的第一行就是
`if (!token || (result && result.error)) return false;`（`workers/register-proxy-sw.js:4543`）
——**没有 token 就不计激活**。而 `misakanet_search` / `misakanet_get_lesson` 这两个**读接口免 token**
（`docs/mcp.md`：开放、匿名、不限次数），所以真实客户端不带 `Bearer` 调读时，
**永远不会计入激活**。

**裁定**：今天 `activate_24h` 测的是"**带 token 的激活**"，不是"用起来了"——它是一个**下界**，不是答案。
要它变成答案只有两条路（都不是本节的决定）：读路径带上 token，或者激活在没有 token 时也能计。
在此之前，`activate_24h / register` **不是激活率**。心跳报告现在把 `activate_24h` 与这句话一起打出来。

### 三、Analytics Engine 已建（10-28 裁定 §三 那行「未建 / 阻塞」已过时）

2026-10-28 裁定 §三 写的是"未建：`GET /accounts/.../analytics_engine/datasets` → 404"。
**它现在已建**：

- `workers/wrangler.toml:165-167` 已配 `[[analytics_engine_datasets]] binding = "EVENTS"` /
  `dataset = "misakanet_events"`（#4927，commit `a7701012f`）；
- worker 侧自 2026-11-15 起，为每次完成的 `search` / `get_lesson` / `submit_intake` 写一个数据点
  （`workers/register-proxy-sw.js:4370-4408`）；**缺 binding 时是 no-op**，所以旧部署与本地开发不受影响；
- 读侧 `scripts/ae_query.py` 能问四个问题（miss 率 / p95 / 分阶段 p95 / top missed），
  `docs/integrations/cindy.md:96` 记了本地 token 的用法。

**当时为什么 404**：数据集必须在 dashboard 建，API 建不了（`docs/maintainer/resource-leverage-2026-10-28.md`
里的 CF-6 "blocked"）。

**这一条的证据口径（写明，免得被当成实时读数）**：它是**用仓库内的配置 + 2026-11-15/17 的实测读数**
核的，不是今天现查 API——**本机缓存的 Cloudflare token 已于 2026-11-30 过期**，现查会得到
`Authentication error`。实测读数在 `docs/maintainer/handoff-2026-11-17.md:31`（"近 24 小时分阶段 p95
（526 次搜索里 295 次带 phase）"）与同文件 §2「实测数字」的 p95 表里。

**裁定**：10-28 裁定 §三 那行「未建 / **阻塞**」**已过时**（原文一字未改，按惯例只在此处销账）。
季度「state of agent failures」**现在有数据源**。

### 四、`#2113`（NPM_TOKEN）已于 2026-12-01 结项

11-23 裁定 §二.4 决定"**不轮换**，让它在 12-01 过期，用真实发布去验证 OIDC"。**那天到了，什么都没发生**：

- issue 于 **2026-12-01T07:57:49Z 关闭**（state `CLOSED` / reason `COMPLETED`），owner 的收据在 issue 里；
- `misakanet` 自 **3.20.0** 起完全走 OIDC / trusted publishing，publish workflow 里没有 `NODE_AUTH_TOKEN`；
- `@misaka-net/fatal-guard` **OIDC 已实证**：run `43628994968`（2026-11-15）的日志写着
  `OIDC available: npm will authenticate with trusted publishing (no long-lived token)`，随后发出 0.3.3；
- `@misaka-net/misakanet-setup` 自 2026-11-15 起没有发布，**它的 OIDC 路径仍未走过**——
  这不是凭据悬崖，是一次配置提示（`Configure a trusted publisher for workflow
  misakanet-setup-publish.yml on npmjs.com`）。

**有意留下的**：两个辅助包的 workflow 里仍写着 `secrets.NPM_TOKEN` 作为过渡回退。凭据已经过期，
它永远不会再认证成功——**留着是死重，删掉是改发布路径**，所以它归自己的 PR，不归这条路线图。

**裁定**：11-23 裁定 §二.4 那条**已经执行完毕并结项**，不再是一个待办。

### 复现

```bash
# ① 漏斗：register_named 恒等于 register，activate_24h 近零
curl -s "https://misakanet.org/api/funnel?days=9" | python3 -c "
import json,sys
for r in json.load(sys.stdin)['series']:
    print(r['date'], r['register'], r['register_named'], r['activate_24h'], r['search'])"

# ② 激活的 token 守卫（读接口免 token，所以这条读数是下界）
sed -n '4542,4543p' workers/register-proxy-sw.js

# ③ Analytics Engine 的 binding
sed -n '165,167p' workers/wrangler.toml

# ④ #2113 的结项
gh issue view 2113 --json state,stateReason,closedAt
gh issue view 2113 --json comments --jq '.comments[-1].body' | head -20

## 2026-12-04 裁定 — 复发率已经实现并接入每日心跳：A 的 KPI 有了数字

> 本节和下面各节一样是**状态裁定，不是新承诺**：旧条目一字未改。本节陈述一件事实——**复发率已经
> 实现了，并且每天自动读一次**——以及它的口径。**L2 要不要因此解冻，仍是 owner 的决定**，§五 里
> "暂不做"的裁定本节不改写；本节只说明它当初设下的那个前提（"直到 A 的 KPI 有数字"）现在成立了。

### 一、状态改判：§四 那一行"复发率 ❌ 未实现"作废

§四 表格里「**复发率**（A 的 KPI）」那一行写的是"❌ **未实现**……缺的是三个决策：哪个序列权威 /
什么归一化 / 什么阈值值得报"。事实是：

- **2026-10-28**：三个决策都做了（见 `docs/maintainer/heartbeat.md` 的同名小节）；
- **2026-11-11**：读数本身落地为 `scripts/recurrence_report.py`；
- **2026-12-04**：口径统一，并接入**每日心跳**——`scripts/heartbeat_report.py` 面板 3 里的
  `### Failure recurrence` 一节，由 `.github/workflows/heartbeat.yml` 每天自动跑一次。

所以这一格的正确状态是"**已实现，且每天自动读一次**"，不是"未实现"。§四 里"数据都在，缺的是三个决策"
那句话描述的是 2026-10-28 的状态；§附录 那条复现命令 `# 复发率：无此命令，即未实现` 同理——
它当年说的是"没有一条命令能读出这个数"，现在有两条（`scripts/recurrence_report.py`，
`scripts/heartbeat_report.py --fetch`）。**两处旧文字都按本仓惯例保留原文。**

（**行号漂移**：§四 引用的 `docs/maintainer/heartbeat.md:82-89` 仍落在同一段 Panel 3 里，但那段文字已按
上面的裁定改写；2026-10-28 的原始决议原文在 `docs/maintainer/heartbeat.md` 的「2026-10-28 决定」小节里，
一字未改。）

### 二、现在的口径（只有一份，写在代码里）

| 口径 | 值 | 定义在哪 |
|---|---|---|
| 权威序列 | `search_signals`（ops 库，`solved = 1` 的命中行） | `scripts/recurrence_report.py` |
| 归一化 | `LOWER(TRIM(query))` | 同上 |
| 形状谓词 | 12–120 字符、不含换行 | 同上 |
| 阈值 | 30 天窗口内、同一段查询出现于 ≥3 个不同日期 | 同上 |
| 我们自己的探针 | 读侧按客户端 id 扣除（名单**待与写入侧名单合并**） | 同上 |

与 2026-10-28 的决议相比：**②（归一化）与 ③（阈值）不变**，**①（序列）换了**——从 `lesson_usage`
换成 `search_signals`，理由是活表、行级知道"当时答没答"，以及行级能扣掉我们自己的探针
（`lesson_usage.user_agent` 当前 worker 从不写）。完整理由与两个口径的对照表见
`docs/maintainer/heartbeat.md` 的 **2026-12-04 裁定**。

### 三、对 L2 意味着什么（事实，不是决定）

§五 的裁定是"**L2 不做，直到 A 的 KPI（复发率）有数字**"。这条门槛的前提**现在成立了**：复发率有数字，
而且每天有。**是否因此解冻 L2 仍是 owner 的决定**——本节不替他做，也不改写"暂不做"那一条；
本节能确定的只是：当初挡在 L2 前面的那个事实缺口已经不在了。

### 四、复现

```bash
# 复发率本身（需要 Cloudflare 凭据读 D1）
python3 scripts/recurrence_report.py
python3 scripts/recurrence_report.py --json          # 机器可读，含复发清单
# 每天自动跑的那一节（面板 3 · Failure recurrence）
python3 scripts/heartbeat_report.py --fetch --out /tmp/heartbeat.md
# 口径的回归（不需要凭据：SQL 的选择语义跑在 sqlite3 与 worker 自己的 DDL 上）
python3 -m pytest tests/test_recurrence_report.py tests/test_heartbeat_report.py -q
```

## 2026-11-23 裁定 — 安装量的总量跟发布节奏走、基线是平的、队列的一半是生成物

> 本节和下面各节一样是**状态裁定，不是新承诺**：旧条目一字未改。三条读数各自附复现命令，
> 然后是它们共同的结论：**下一步该先修读数，再决定投内容还是投分发。**

### 一、三条读数（2026-11-23 实测）

| 读数 | 值 | 取法 |
|---|---|---|
| 服务端流量 | **10,847–14,899 次 MCP 调用/天**（11-17…11-22），11-23 至 14:43 已 6,531；`pageview` **51**、`crawler` **227** | `curl -s https://misakanet.org/api/activity` + `docs/data/activity-series.json` |
| 安装量 | npm **217/天**（11-16…11-22 均值），前一周 **666/天**；PyPI **77/天**，前一周 **351/天**；两条都在 10 月底水平附近（269 / 93） | `api.npmjs.org/downloads/range/…`、`pypistats.org/api/packages/misakanet/overall` |
| 注册/授权漏斗 | `register` **509–1,047/天**，`authorize` **0**，`pair` **0** | `curl -s https://misakanet.org/api/funnel` |

三条各自推翻了一个默认假设：

1. **"这是一张网站"不成立。** 页面浏览量 51/天，MCP 调用 6.5k/天。产品是一台 API，站点是它的
   门牌号；任何按"站点流量"做的判断都会看错对象。
2. **"注册数在涨"不是用户增长。** 每天 500–1,000 个注册，而 `authorize` 与 `pair` **恒为 0**——
   这些是客户端在没有 `client_id` 的情况下每次调用都新建一个节点（工具描述里写着，读数里没体现）。
   **注册数目前量的是自动化，不是用户。**
3. **"安装量"的总量跟的是发布节奏；把它剔掉之后，基线是平的。** 11-09…11-15 那一周 npm 666/天、
   PyPI 351/天，随后跌回 217 / 77，第一眼像"衰减 67%"。**owner 确认不是批量安装、也不是镜像**，
   于是去比对发布时间线：那一周**每天都有一次发布**（3.12.2→3.19.0，其中 11-13 一天四次），11-18
   起没有发布，总量就回落。按天对齐：**发布次日均值 472，其他日 213（2.2 倍）**。

   把"发布日 + 次日"剔掉之后再算（`scripts/install_baseline.py`，本节日志实测）：

   | 窗口 | npm 基线 | PyPI 基线 |
   |---|---|---|
   | 最近 14 天 vs 前 14 天 | 134/天 vs 149/天（**−10%**） | 36/天 vs 20/天（**+81%**） |
   | 最近 21 天 vs 前 21 天 | 132/天 vs 128/天（**+3%**） | 27/天 vs 36/天（**−25%**） |

   **所以"衰减"是发布节奏结束，不是用户流失。** 在 ~130/天 和 ~27/天 这个量级上，±25% 在 21 天窗口内
   也不是趋势。真正的问题不是"掉了"，而是**一直就这么多**。

   > **同日更正（几小时内）**：这一条最初写成"0 次授权、0 次配对 ⇒ 装上了的人没有走完激活"。
   > **那是把两个计数器读错了**。`funnel.authorize` / `funnel.pair` 是**人工 `/start` 配对**那条门的
   > 计数器，代码注释写明"这两条路径都不经过 `misakanet_register`"——所以 0 说明的是**那条门没人走**，
   > 不是没人激活。量是从 agent 自己注册后调用那条门来的：注册 **500–1,000/天**、`search`
   > **419–807/天**、MCP 请求 **6.5k/天**。真正缺的不是"激活"，而是**能把"注册了"和"用起来了"
   > 对上的那个数**：没有"某个 token 的第一次成功调用"这样的计数器，`search` 也可以是匿名的
   > （工具描述写明读不需要注册），所以今天无法回答"这 500–1,000 个新节点里有多少后来真的用过"。

第四条：`/api/analytics` 的 `top_searches` 里**一条查询占了 2,406 行**，第二名 48
（`wsl2 landlock 文件系统沙箱`）。**在一条客户端主导的序列上算任何检索指标，量的都是那一条客户端。**

### 二、裁定

1. **里程碑排序改一次：先测量，后投入。** 在"安装量不可归因、检索量被单客户端主导、注册数量的是
   自动化"三条同时成立时，选"多做语料"还是"多做分发"都是猜。先把读数修到能回答
   *"上周多了/少了的是谁"*，再谈投哪边。
2. **队列读数去派生。** 595 条 open issue 里，133 条非语料；这 133 条里 **70 条**是
   `[Bounty] Answer the N linked question(s)`——由未答问题**生成**的入口，不是 70 件工作。
   之后的待办读数一律先剔派生，明细与分组见
   [`docs/maintainer/backlog-2026-11-23.md`](docs/maintainer/backlog-2026-11-23.md)。
3. **三条测量缺陷各是一件小活，不是一个项目，按这个顺序做**（顺序由 §一.3 的修正决定）：
   - **注册与首次使用**（第一位，因为这是唯一有真实损失却完全无读数的一格）：
     a) `/api/funnel` 的 `register` 按**有没有 `client_id`** 拆两列——不带名字的注册是自动化churn，
        带名字的才是"某个客户端第一次来"；
     b) 加一个**"该 token 的第一次成功工具调用"**计数器（注册后第一次 `search`/`get_lesson` 命中即计），
        这是唯一能把"注册了"与"用起来了"对上的数。今天没有它，`search` 是匿名可调用的，
        所以两者对不上；
   - 检索：`top_searches` 增加**单客户端占比**，或对超阈值行标注，让"一条查询 2,406 次"自己说出来；
   - 安装：`scripts/install_baseline.py` 已经能算"发布次日剔除后的基线"（14/21 天双窗口，样本不足时
     报 `cannot-judge` 而不是报平安）。等它跑满两个 21 天窗口再决定要不要变成一条告警——
     **现在不需要告警，因为基线是平的，没有需要报警的东西**。
4. **`#2113`（NPM_TOKEN 2026-11-30 到期）不轮换。** 有真实下载量的 `misakanet` 已完全走 OIDC /
   trusted publishing（3.20.0 就是它发的），另外两个包与 manifest 同版本、无待发版本、OIDC 从未被
   真实发布验证。让它在 12-01 过期，下次发布时用真实发布去验证；失败信息本身已写明修法。

### 三、这节没有决定的事（需要 owner）

- **已解答两次**：11-09…11-15 的尖峰是**那一周每天一次发布**（发布次日 2.2 倍）；再往下剥一层，
  **剔掉发布相关的日子之后基线是平的**（npm ≈132/天，21 天窗口 +3%），所以既不是衰减也不是增长，
  而是**停在原地**。因此"内容 vs 分发"之外还有第三个选项，而且它现在证据最强：**激活**——
  500–1,000 次注册/天、419–807 次检索/天、6.5k 次 MCP 请求/天，而人工配对那条门是 0
  （见 §一.3 的同日更正：那不是"没人激活"，是"没人走人工配对"）。
- **4 个产物只被榜单计 1 个**（`#4627`）：要不要为榜单元数据动结构，是产品决定，不是测量决定。
- **内容 vs 分发**：等上面三条缺陷修完、且尖峰有解释之后，用两周窗口再定；现在定等于按噪声排序。

复现：

```bash
curl -s https://misakanet.org/api/activity
curl -s https://misakanet.org/api/funnel
curl -s "https://api.npmjs.org/downloads/point/last-week/misakanet"
curl -s "https://pypistats.org/api/packages/misakanet/recent"
curl -s https://misakanet.org/api/analytics | head -c 400
```

## 2026-10-28 裁定 — ADR-0002 结项、③ 的验收第二半失守、三条工作线入册

> 本节是**状态裁定**，不是新承诺。五条来自一次「路线图 vs 实测」的对账，每条附复现命令（文末）。
> 按本仓惯例：**旧条目一字未改**，裁定集中写在这里。

### 一、ADR-0002：Coogen 借鉴项目结项

2026-08-29 提的 10 条借鉴，**5 条已落地**（#1–#5，落在两次直推 `main`：`dda8fce`、`c6a419f`——
无 issue、无 PR），2 条部分落地，3 条从未落地。2026-10-27 复评（#3935），2026-10-28 **结项**，
记录在 [`docs/adr/0002-end-coogen-borrowing.md`](docs/adr/0002-end-coogen-borrowing.md)。

只保留两项，各成一个可追踪 issue（**一条未被追踪的建议，正是上次那 5 条消失的方式**）：
硬约束「排除而非降权」→ **#3963**；采集边界页 + 可复制自检 → **#3964**。
明确推迟：GitHub 侧复用通知，卡在 **#2939**（`E4` 的唯一生产者读的是无鉴权计数）。

**为什么必须写进本文**：`README.md` / `README.zh-CN.md` / `README.ja.md` / `CONTRIBUTING.md`
只链本文。裁定只躺在 `docs/adr/` 里，外部读者只会知道"有个 ADR"，不知道项目已经收口。

### 二、③ 中文检索：验收第一半达标，第二半**正在失守**

09-16 节给 ③ 的验收是两半：top1 从 0 抬到可引用数字，**且英文错误串检索不回退**。

- 第一半 **达标**：64 条 zh 查询，zh→zh **R@1 0.710**、no_match 0.032
  （[`docs/benchmarks/retrieval-zh-crosslingual-2026-10-27.md`](docs/benchmarks/retrieval-zh-crosslingual-2026-10-27.md)）。
  CJK 分词（#2355–#2358）已上线，`index.cjk` 在索引里。
- 第二半 **未满足**：同日 production 的 English floor bench 是 **15/20 hit@1，floor 16**——
  hit@3 19/20 刚好压线（[`scripts/bench_production_recall.py`](scripts/bench_production_recall.py)）。

**裁定：③ 不宣布完成。** 它停在一个可引用的数字上，但"不回退"这条没守住。补法**不是**降全局
`SEMANTIC_MIN_SCORE`——那会拿一个桶的收益换另一个桶的精度，而是**按语言分桶设闸门**，
与下面「语义闸门改成可仲裁的重排」是同一件事。

> **2026-10-28 当天补记（闸门已换，③ 的第一半向前走了一步）。** 语义路径原先只在 BM25 空结果时
> 才跑（`if (!results.length)`），所以"自信但错误"的命中会把向量路径整个挡住——那正是 20 个 miss
> 里的 13 个。现在 CJK 查询改为**RRF 融合**而不是门控，已上线（`08db81ec`，回滚变量
> `MISAKANET_CJK_FUSE=0`）：zh→zh **0.774**、zh→en **0.455 → 0.697**、低重叠 zh→en **0.214 → 0.500**。
> 证据与局限见 [`docs/benchmarks/cjk-fusion-2026-10-28.md`](docs/benchmarks/cjk-fusion-2026-10-28.md)。
>
> **English 那条不变，但数字终于可引用了**：融合只对含 CJK 的查询生效，**它没有动 English**——
> English 在这次改动之前就是 15/20。此前 14/20、12/20 的读数不是测量：bench 把"重试用尽"算成了
> miss，已修（#3984，现在会报"本次不可比 floor"）。所以第二半**仍未满足，且与本次改动无关**。

### 三、三条工作线从未入册（与 10-16 节记的同类问题）

| 工作线 | 在跑的证据 | 状态 |
|---|---|---|
| **embedding / 语义闸门** | 三臂同语料同查询：跨语言 zh→en，`bge-m3` 0.636 / `gemini` 0.727 / 线上 0.455（[`embedding-ab-2026-10-27.md`](docs/benchmarks/embedding-ab-2026-10-27.md)）→ 融合上线后实测 0.697（[`cjk-fusion-2026-10-28.md`](docs/benchmarks/cjk-fusion-2026-10-28.md)） | 测量已完成，**机制已改**：CJK 查询改为 RRF 融合（同日 #3980，回滚 `MISAKANET_CJK_FUSE=0`）；**English 侧未动** |
| **数据集发布** | `data.misakanet.org`（R2，版本化 `v<日期>-<sha>`，逐文件 SHA-256）+ BigQuery `misakanet`（发布快照 651 条课程 / 267 条查询，公开可查；活语料见 `data/lessons.json`） | 已上线 |
| **Analytics Engine** | 未建：`GET /accounts/.../analytics_engine/datasets` → 404（2026-10-28） | **阻塞**，所以季度「state of agent failures」没有数据源 |

### 四、里程碑 1 的四个环节：一个已交付（两面）、一个半个、一个没做

里程碑 1 写的是四步。它们的完成度不一样，过去用一个"进行中"盖住了四种状态：

| 环节 | 状态 |
|---|---|
| intake 归因完整性 + 报料者回执 | ✅ 已交付（#2491，是**同一条** receipt 机制的两面）：报料者用**同一段文本**重发即可回拉 `converted`。它们算一个环节，不重复计数 |
| 心跳读 **client breakdown** | ⚠️ **半个**：只在 `scripts/heartbeat_report.py` 里算，**没有公开端点**——`GET /api/client-breakdown` → **404**（2026-10-28 实测）。这意味着里程碑 3 / B 的入口判据**目前不可观测**，"B 不出现"还不是一个能被验证的观测 |
| **复发率**（A 的 KPI） | ❌ **未实现**。数据都在（gap 按天存归一化查询，`lesson_usage.query` 带 `created_at`），缺的是三个决策：哪个序列权威 / 什么归一化 / 什么阈值值得报。`docs/maintainer/heartbeat.md:82-89` 已写明这是决定，不是阻塞 |

### 五、L2：定为**暂不做**

- 2026-10-28 决定不买 $10 AI Studio 预付，理由见
  [`docs/maintainer/resource-leverage-2026-10-28.md`](docs/maintainer/resource-leverage-2026-10-28.md)：
  免费层足够做实验，付费层解决的不是当前的约束。
- L2 agent benchmark **从未跑过，runner 也没写**。
- **裁定**：L2 从"可选路线"降为**不做，直到 A 的 KPI（复发率）有数字**。L2 回答"agent 能不能用我们的记忆"，
  复发率回答"这份记忆到底有没有用"——先答后者，否则 L2 是给一个还没被证明有用的东西做验收。

### 附录：本节断言的复现命令

```bash
# 一、ADR-0002 与两个追踪 issue
ls docs/adr/
gh issue view 3963 --json state,title
gh issue view 3964 --json state,title

# 二、③ 的验收两半
python3 scripts/bench_zh_crosslingual.py --attempts 5     # zh->zh R@1（第一半）
python3 scripts/bench_production_recall.py                # English floor：floor 16 / 19

# 三、三条工作线
curl -s https://data.misakanet.org/latest.json | head -c 300
#   BigQuery：SELECT COUNT(*) FROM `project-2d6795e4-704d-4a4e-841.misakanet.lessons`
curl -s -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer $CF_TOKEN" \
  https://api.cloudflare.com/client/v4/accounts/$ACCOUNT/analytics_engine/datasets   # 404 = 未建

# 四、里程碑 1 的四个环节
gh issue view 2491 --json state                            # receipt 已交付
curl -s -o /dev/null -w '%{http_code}\n' https://misakanet.org/api/client-breakdown   # 404 = 无公开端点
python3 scripts/misakanet_cli.py smoke                      # 复发率：无此命令，即未实现
```

## 2026-10-17 定位与三个里程碑（owner 决定）

> 本节是 owner 在 2026-10-17 定的框架，落进路线图是为了让**前门（README）与本文说同一件事**。
> 旧节一字未改，只在本节对齐；本节**不新增承诺**：B 不在路线图上，它只是一个带检验的假设。
> 判定「当前在哪」的数字不在本节，看 09-16 节的「当前数字」（动态徽章，不写死）。

**两条必须分开的东西。**

- **A —— 为一个人的 agent 服务的失败记忆（产品）。** owner 自己的 agent，跨宿主、跨会话、跨模型，
  不再为同一个失败付两次钱。**KPI 是复发率**：一条归一化后的查询隔几天又出现，说明上一次的答案没有生效。
  **只看内部指标**——A 要成立，不需要增长、用户数或 star。
- **B —— 别人 agent 组成的公开网络（选项，不是承诺）。** **不在路线图上。** 它的入口**判据是一条观测**：
  client breakdown 里必须出现一个**不是我们的**节点，且**同时**做了一次检索和一次写入。在那之前，
  B 不做计划、不做承诺、不为其设计——**B 不出现本身是一个发现，不是失败**。

**通往 A 的三个里程碑。** 每个都带一个**证伪判据**：出现什么观测就说明它没在起作用。看不到失败的计划是口号。

| # | 里程碑 | 做成的样子 | 没在起作用的观测 |
|---|---|---|---|
| **1** | **闭合 A 的循环。** 先做 intake 归因完整性（一条报料必须能追溯到它产出的课程）；再让管线为自己的产出作证（报料者能拉回 conversion receipt）；再让心跳读 client breakdown；最后让复发率成为 KPI。 | 报过一次的失败不再以新查询的形式回来；每次转化都能归因到产生它的那条报料。 | 课程已经存在之后，归一化查询仍在复发；或存在无法归因的转化——那意味着这条循环不可审计。 |
| **2** | **先查再动手。** pre-task hook：让 agent 在**动手之前**查记忆，而不是失败之后。 | 检索发生在尝试之前，由 agent 自己发起，出现在普通会话里。 | 检索量不动；或只在失败之后才触发——那是挂着「预防」名字的尸检工具。 |
| **3** | **B，证据门控。** 入口判据成立才做；形态是**与新用户的共创**，不是推广。 | 非我们的节点做了一次检索**和**一次写入，且它的课程被第三个节点用上。 | 一个季度过去仍无非我们的节点；或陌生节点只读不写（消费者，不是参与者）；或只写不读（垃圾渠道）。 |

里程碑 3 **不设日期**，这是刻意的：它由证据门控，不由日历门控。

**本节不做：** 不为对齐而改写旧节（本仓惯例：旧条目只加状态裁定）；不新增 workflow 或 job；
不把 B 写进任何承诺性措辞；不把语料规模写成本节的「当前值」（看 09-16 节的动态徽章）。

## 2026-10-16 增量 — 三条从未写进路线图的自动化工作线

> 本节只补 2026-10-02 之后的增量，并补三条**路线图从未记录、但已在 `main` 上每天发生**的工作线。
> 数字均为 2026-10-16 实测（命令见文末）；旧节一字未改，只加状态裁定。
> 与 10-02 节同一口径：**语料规模不写成本节的"当前值"**，只认 09-16 节的动态徽章。

### 一、排行榜 / 贡献者认可（`data/leaderboard_meta.json`）

- **30 天里 `data/leaderboard*.json` 被提交了 208 次**，占同期 1292 个提交的 **16.1%**
  （`git log --since=2026-09-15T00:00:00Z --oneline -- "data/leaderboard*.json" | wc -l` → 208；
  `git log --since=2026-09-15T00:00:00Z --oneline | wc -l` → 1292）。
  **窗口起点必须写成 `2026-09-15T00:00:00Z`**：裸写 `--since=2026-09-15` 时 git 把当前时刻的
  时分秒填进这个日期，窗口起点会随你跑命令的钟点漂移（实测同一分钟内读数从 205 掉到 204）。
  作者分布：`misakanet-bot` 151 / `Ikalus1988` 57。
- worker 侧 `LEADERBOARD_CRON = "17 3 * * *"`（`workers/register-proxy-sw.js:7088`）：
  2026-10-16 **03:18:19Z** 首次产出 issue **#3306**（labels `leaderboard, automated, needs-ac`）；
  `GET /api/leaderboard/state` → `available:true`，board **27** 人、top `zsxh1990` **28.47**。
- 最近 80 条合并 PR 里另有 **5 条** `chore: update leaderboard snapshot`。
- **未解**：它衡量的是贡献量，不是课程被复用——与下面「待 owner 决定」第 2 条同源。

### 二、生成物同步（`chore(data): sync lessons.json + refresh feed`）

- **最近 80 条合并 PR 里 27 条（33.8%）**是这一类（`gh pr list --state merged --limit 80`，
  区间 2026-10-09T18:33:52Z → 2026-10-16T04:52:27Z）。
- 机制在 `.github/workflows/update-lessons.yml`：重新生成 `lessons.json` / 课程页 / OKF 导出 / 索引，
  再把结果推到一个稳定分支并开 squash auto-merge（不是直接 push `main`——ruleset 要求 DCO 签核）。
  "生成物靠机器人落地"已是常态，而路线图里没有这一节。

### 三、handoff 文档流（`docs(handoff): …`）

- **最近 80 条合并 PR 里 17 条（21.3%）**；`docs/maintainer/handoff-*.md` 已有 **29** 个文件。
- 这条通道有自己的三条门禁：`tests/test_handoff_size_limit.py`（上限从
  `docs/maintainer/handoff-rules.md` 读出，不许写死）、`tests/test_handoff_citations_resolve.py`
  （代码引用 handoff 就必须真实存在）、`tests/test_doc_line_citations.py`（`文件:行号` 引用必须落在
  真实行数内）。它已是本仓最活跃的文档产出通道，却没有被写进任何一条"下一步"。

### 待 owner 决定（两条，只记录，不给结论）

1. **纯引擎包 `misakanet-core` 的月下载远高于产品包 `misakanet`。**
   实测（2026-10-16，pypistats）：`misakanet-core` last_month **16809**（week 1905 / day 412）；
   `misakanet` last_month **2987**（week 405 / day 121）。两者相差 **5.6 倍**，方向与
   "引擎包下载 = CI / 镜像拉取"还是"真实用户"这两种解释都相容——**待 owner 决定**该读哪一层。

2. **dsh 侧栏的成功指标不可归因。**
   `POST /api/helpful` 只接收 `lesson_id`（`workers/register-proxy-sw.js:7794` 起：无鉴权检查、
   无 source / actor 字段、无去重），因此"一票"无法回答"谁投的、从哪个入口"。
   实测：把 `tests/fixtures/ranking-snapshot.json` 的 31 条 pinned 查询各自 top-3 的并集
   （= **73 门最常被检索的课**）逐条 `GET /api/helpful?lesson_id=`，**只有 3 门有票、共 6 票**
   （`pip-install-proxy-timeout` 4、`pip-install-timeout-ssl` 1、`browser-harness-cdp-browser-automation` 1）。
   **待 owner 决定**：是把投票收敛成可归因事件，还是承认它只是"弱信号"而不当成功指标。

   **2026-10-16 更新（owner 已决定，实现见 `docs/maintainer/client-half-acceptance.md` §F）**：
   按"**面**"归因，不按人归因。`POST /api/helpful` 现在接受一个可选的**常量** `source` 标签
   （面板投的是 `dsh-web`），每票另外记进 worker 现成的计数器形状
   `helpful-source:<source>:<YYYY-MM-DD>`；`helpful:<lesson_id>` 与返回的 `count` 一律不变，
   缺席 `source` 的行为与改动前完全一致。常量标签**不是身份**——没有账号、没有 `client_id`、
   没有 cookie、没有指纹、没有按会话取值——所以它不越过"除了你的投票与报料，不上传任何东西"
   这条线，却让"面板投了多少、什么时候投的"第一次可答。有意未做：没有任何公开路由读这些计数，
   那是另一份契约。

### 附录：本节断言的复现命令

```bash
# ① 排行榜提交占比（30 天窗口；起点必须带 T00:00:00Z，裸日期会随钟点漂移）
git log --since=2026-09-15T00:00:00Z --oneline -- "data/leaderboard*.json" | wc -l
git log --since=2026-09-15T00:00:00Z --oneline | wc -l
git log --since=2026-09-15T00:00:00Z --format='%an' -- "data/leaderboard*.json" | sort | uniq -c | sort -rn

# ② 首次 leaderboard cron（issue + 端点）
gh issue view 3306 --json number,state,title,createdAt,labels
curl -sS https://misakanet.org/api/leaderboard/state | python3 -c "import json,sys;d=json.load(sys.stdin);print(d['available'],len(d['board']),d['board'][0])"

# ③ 最近 80 条合并 PR 的构成
gh pr list --state merged --limit 80 --json title --jq '.[].title' | sort | uniq -c | sort -rn | head

# ④ intake 队列吞吐（8 天窗口）
gh api "search/issues?q=repo:Ikalus1988/MisakaNet+label:intake+created:%3E=2026-10-08&per_page=1" --jq .total_count
gh api "search/issues?q=repo:Ikalus1988/MisakaNet+label:intake+closed:%3E=2026-10-08&per_page=1" --jq .total_count
gh api "search/issues?q=repo:Ikalus1988/MisakaNet+label:intake+state:open&per_page=1" --jq .total_count

# ⑤ PyPI 下载（两个包，同一窗口）
for p in misakanet-core misakanet; do curl -sS "https://pypistats.org/api/packages/$p/recent"; echo; done

# ⑥ helpful 票：31 条 pinned 查询 top-3 的并集 = 73 门课，再逐条查票
python3 - <<'PY'
import json, pathlib
d = json.load(open('tests/fixtures/ranking-snapshot.json'))
ids = sorted({pathlib.Path(r['path']).stem for q in d['queries'] for r in q['results'][:3]})
print(len(ids)); open('/tmp/top3ids.txt','w').write("\n".join(ids))
PY
while read -r id; do curl -sS "https://misakanet.org/api/helpful?lesson_id=$id"; echo; done < /tmp/top3ids.txt
```

## 2026-10-02 更新 — 交付、在飞与 KV 迁移到 D1

> 本节只写 **2026-09-16 之后的增量**：上一轮的五层拼图、四类用户路径、六步优先级**仍然有效**，
> 这里回答的是"这三周交付了什么、哪些还在飞、下一步先做哪一件"。
> `2026-09-16` 那节的文字、数字与裁定**一字未改**（本仓惯例：旧条目只加状态裁定，不改写历史）。
> 本节每条断言都带 issue / PR 号，可按文末附录逐条核；核不动的明确标 **未验证**。
> **语料规模不写成本节的"当前值"**：看 09-16 节的「当前数字」动态徽章（`data` 分支的 `badges/*.json`，
> 由 `update-badges.yml` 每日重算）；本节出现的唯一规模数字是附录里一条带日期的命令输出。

### 现在在哪（2026-09-16 → 2026-10-02）

**一、DSH 客户端半身：从"只有 MCP 工具"变成"宿主里看得见的一层"。**

| 面 | 落点（PR） | 状态 |
|---|---|---|
| 插件面声明（图标 / 生态元数据 / 实测兼容行） | #2543、#2546 | 已合并（09-30） |
| 检索结果的**可见性**（命中数 / 置顶那条 / 证据等级 / 新鲜度；`tool.call.toolview`，**不发任何 POST**） | #2551 | 已合并（09-30） |
| 复用投票（Helpful / Not what I needed；`conversation.chat.assistant-actions`，`order: 20`） | #2551 | 已合并（09-30） |
| 右栏面板（`sidebar.right.pane.tab`：本会话问过什么 / 报过什么 / 可信度 / 活动 / 语音） | #2551 | 已合并（09-30） |
| 左栏常驻入口 + 它打开的页面 | #2582 | 已合并（10-01） |
| `/misakanet` 命令 + 浮层（在 composer 里作答） | #2598 | 已合并（10-01） |
| 插件页的 MCP 行配置（只读） | #2599 | 已合并（10-01） |
| 设置 → General 的 MisakaNet 行（语音开关） | #2600 | 已合并（10-01） |
| zh/en locale（UI 走 `ctx.locale`，包元数据走 `locale/*.json`） | #2602 | 已合并（10-01） |
| 全窗口 toast + 侧栏底部动作（复制本会话活动） | #2618 | 已合并（10-01） |
| 客户端行为 e2e：一次性真宿主 + 真 Chromium，三场景 | #2610 | 已合并（2026-10-02T01:22:46Z） |
| 2.41.0 的 release 承载 | #2591 | 已合并（2026-10-04T03:54:28Z） |

- 这些客户端面由 **2.41.0 的 release PR #2591** 承载；**2026-10-16 改判**：#2591 已合并
  （2026-10-04T03:54:28Z）——原文"截至本行 #2591 仍是 open、最后一个 tag 是 `v2.40.0`"是 2026-10-02 的记录。
  现在仓库里最新的 tag 是 `v2.43.0`（2026-10-15，附录命令 ④），npm `latest` 也是 2.43.0：
  所以"已合并"指**落在 `main` 上**，与"已发布"不再是两件事。
- **检索行与投票是两个座位，不是一个**（#2551 的第一版把它们混在一起，动机就是纠正它）：`tool.call.toolview`
  只做可见性，**不发任何投票**；投票注册在 `conversation.chat.assistant-actions`（`misakanet-verdict`，
  `order: 20`），即"最终助手消息"那一条动作行——检索时修复还没跑，"did this help?" 在那个时刻答不了。
  判据（可实跑，附录命令 ⑥）：`python3 -m pytest tests/test_dsh_plugin_surface.py -q` 里的
  `test_the_visibility_surface_cannot_vote` 断言检索行体内不得出现 `post(`；分工原文
  "Posts nothing." 在 `docs/maintainer/client-half-acceptance.md` §0。
- **#2610 之前，客户端行为只有人工 Playwright**：静态门禁只钉"注册了没有"（座位声明了、字典键存在、
  schema 与默认值一致），看不见"到底发生了没有"。它把 `slash-overlay` / `frame-wide-toast` /
  `settings-to-panel` 三场景变成可自动跑的检查；宿主是一次性的 `DSH_HOME`，语料库被拦截，不依赖线上。
- 一条会踩坑的记法：同一批里的 **#2607（"toast + 侧栏底部动作"）关闭未合并**，#2618 把这两面连同
  "面板抄哪一段会话"一起落地——按"关掉的 PR"去找产物会找不到。
- **已核（2026-10-16）**：线上发布状态不再是问题——npm `misakanet` 的 `dist-tags.latest == 2.43.0`
  （2026-10-15T15:52:06Z），GitHub release 也是 `v2.43.0`；2.41.0 早已被后续版本覆盖，
  所以"线上 2.41.0 的发布状态"这个问题本身过期了。

**二、容量：唯一真把功能打挂过的配额问题，现在有位置了。**

- **2026-09-12 生产事故（记在 #1647）**：KV 免费档只有 **1,000 次「写到不同 key」/天**；
  `misakanet_register` 报 `KV put() limit exceeded for the day.`，而 cron 的索引重写（同 key）照旧成功——
  **需要新 key 的路径先死**：注册一次要两个新 key（`node:<id>`、`mcp_token:<token>`），计数与它抢同一个预算。
- **2026-09-22/23 复发（#2111）**：`/api/health` 连续 ~14 小时 `degraded`，`degraded_reason: kv writes failing
  (quota 10048)`（10048 = Cloudflare 的"KV PUT 每日上限"）。读没事（KV 免费档 100,000 次读/天），
  所以症状是**陈旧**而不是"打不开"：索引重发不了，检索只能供 `evidence_level: ""`（#2080）。
- **PR #2639（2026-10-01 合并）**：`/api/lessons` 加 120 秒边缘缓存（`caches.default` + `Cache-Control`，
  `workers/lessons-cache.test.mjs` 钉住），并给 `misakanet-register-proxy` 打开 `[observability]`——
  在那之前它是**唯一没有日志、却承载全部动态流量**的 worker，所以账号内也答不了自己的容量问题。
- 它给出的容量口径：D1 免费档 500 万行读 + 10 万行写每天，Workers 10 万请求每天；相除 = **每请求 50 行读 /
  1 行写**。**D1 超限是 Worker 内部报错，fail open 救不了这一层**——写侧迁移是下一面墙，不是"优化"。

### 下一步（2026-10-02 起；2026-10-16 重排）

**① intake 队列吞吐（分诊 → 课程 / 回执）** ← 2026-10-16 按本节自己的排序依据改判（owner 可否决）

- 实测（2026-10-16，8 天窗口 2026-10-08 → 2026-10-16，`gh api search/issues`，复现命令见「2026-10-16 增量」节附录 ④）：
  `label:intake created:>=2026-10-08` → **新建 63**；`closed:>=2026-10-08` → **关闭 10**；
  `label:intake state:open` → **仍开 146**。逐条枚举那 63 条，**只有 4 条已关**（窗口内关闭率约 16%）。
- 为什么排第一：本节写下的排序依据是"是否直接作用于漏斗 × 结构性风险 ÷ 成本"。按这条尺子，
  **输入增速 > 处理速度**是唯一已经能用一条命令量出来的环节；而 KV 写侧最近一次失败是
  `2026-09-22T23:57:17.084Z`（见节末「收尾」），距今 23 天——它仍是风险，但不再是"排第一"的理由。
- **合规声明**：把 #2115 从第一位降为「收尾」是**按本节自己的排序依据应用的判断，owner 可否决**；
  它的现状与验收口径原文一字未改，整体下移到节末。

**② provenance gate 已在跑（#1768）；intake conversion receipt 已交付（#1528 / #2491，2026-10-03 关闭）。**

- #1768（2026-09-16 合并）：`scripts/check_provenance.py` + `.github/workflows/provenance-gate.yml` +
  `data/provenance-baseline.json`（`known_dead: []`）。它把"来源存不存在"从人工阅读变成自动挡：
  触发条件是 PR 动了 `lessons/**`、检查脚本或基线，另有一条每周的 link-rot 定时（report-only）。
- 本轮实跑（离线口径，附录命令 ⑤）：**检查 477 篇课程、引用 35 条外链，exit 0**。这是 2026-10-02 的
  命令输出，**不是当前值**——当前语料规模看动态徽章（两个口径的差别 09-16 节已解释）。
- **仍未解决**（09-16 节已写，本节不改写）：语义真伪——一个真实但无关的链接仍会通过这一档。
- intake conversion receipt：**已交付**（2026-10-16 实测）#1528（issue，2026-10-03 completed）的设计由
  **#2491**（PR，2026-10-03 关闭）实现——课程转正后给报料来源回执。它决定"报料者能不能知道自己有用"，
  是飞轮闭环的那一环。
- 这两条是 09-16 节优先级 ② / ③ 的前置：**先让来源可信、让报料者有回执，再谈中文检索与企业材料。**

**③ 09-16 节的其他优先级不动。** ① provenance 门禁已由 #1768 落地；③ 中文检索、④ 首次调用可观测、
⑤ 两页企业说明、⑥ 多 agent 协同语义仍按原顺序——缺的是执行，不是重新排序。

**收尾：KV → D1 写侧迁移（#2115，open，`priority:high`；#2075 / #2074 同族）** ← 2026-10-16 从第一位降下来

> **状态裁定（2026-10-16）**：它不再是"本仓唯一真把功能打挂过的配额问题"。`/api/health` 实测
> `kv_writes.global_last_failure_at = 2026-09-22T23:57:17.084Z`、`global_backend = "d1"`、`attempts = 0`
> ——最近一次写失败距今 **23 天**；#1647（2026-09-13 completed）、#2111（2026-09-25 completed）已关闭，
> #2115 与同族的 #2075 / #2074 仍 open。**是否收回"收尾"这个位置由 owner 定**（排序依据见上方 ①）。
> 下面这段现状与验收原文一字未改，只是下移。

- 现状（2026-10-02 在 `main` 上重数，附录命令 ②）：

  ```text
  kvPut(env,          9
  MISAKANET_KV.put(   2
  storePut(env,      26    ← 这些已经"先写 D1"
  ```

  #2115 自己的清单是 **2026-09-23** 实测的 `30 / 27 / 7`——三周里计数与注册 key 都已迁 D1
  （#1647–#1649 建表、#1804 迁注册），**迁移已比 issue 描述走得更远**，但 issue 仍未关：
  剩下的写点按"每天新增多少 key"分类，而那张清单里"无界的那一类"**已经不在了**——#2117
  （**2026-09-24 关闭**，completed）把每地址限流整族搬进 D1：`rate:feedback` / `rate:intake` / `rate:connect`
  走 `storePut(env,`（D1 优先，KV 只是回退），`rate:read` / `rate:signal` 只剩 `counters` 表的 legacy key
  形状，同样只在 D1 缺失或写入失败时才落到 KV。今天这个文件里还会走 `kvPut(env,` 的只剩四类，都不是
  "每请求一个新 key"：`gap:<query>` + `gap:index`（#1649 起 D1 优先；KV 路径只给没有 D1 binding 的部署，
  另受每天 400 个新 key 的上限）、`node_counter`（单个固定 key，重写不新增）、`telemetry:newkeys:<date>`
  （每天一个新 key，它本身就是那个上限计数器）、以及 `bumpCounter` 的 legacy counters 回退（附录命令 ⑦）。
- 为什么它曾经放在最前（2026-10-02 的判断）：它不是性能问题，是**用户看得见的失败**——注册路径直接报错、
  索引重发不了、检索字段变空；这三件事在 09-12 与 09-22 各发生过一次。
- 验收（**口径以 #2115 的 "How this epic ends" 为准**）：`/api/health` 在普通日子不再出现
  `degraded_reason: kv writes failing`，即**写量降到免费额度以下**（#2115 原文：不是因为配额几小时后就重置），
  #2111 可以关闭。**与 #2115 的差异写在明处**：本节还想再严一档——`kvPut(env,` / `MISAKANET_KV.put(`
  的每个直写点都写明"为什么必须留 KV"——但那是**本节的自我要求，不是 #2115 的关闭条件**，不能拿它当判据。

### 本节不做

- **不改 09-16 节**：它的文字、数字、裁定一律保留（旧条目只加状态裁定，不改写历史）。
- **不把语料规模写成"当前值"**：受管计数句子在 09-16 节的「当前数字」，只认 `badges/*.json` 动态徽章；
  本节唯一的规模数字是带日期的命令输出（477 篇），引用时必须带那个日期。
- 不为对齐路线图去动生成物（`data/lessons.json`、`docs/data/*`、`docs/lessons/**`）。
- 不顺手重构 `workers/register-proxy-sw.js`：**收尾**的 KV → D1 写侧迁移（#2115）是一项独立迁移，
  不是这条路线图的附带修改。

### 附录：本节断言的复现命令

```bash
# ① 这些 PR / issue 的标题与状态（本节引用的号都在这一行里）
for n in 2543 2546 2551 2582 2598 2599 2600 2602 2607 2610 2618 2591 2639 2115 1528 2491 1768; do
  curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/Ikalus1988/MisakaNet/issues/$n" \
    | python3 -c "import json,sys; d=json.load(sys.stdin); print('#%s'%d['number'], d['state'], d['title'])"
done

# ② KV 写点（#2115 用的同一口径：按出现次数，不按行）
grep -o "kvPut(env," workers/register-proxy-sw.js | wc -l
grep -o "MISAKANET_KV.put(" workers/register-proxy-sw.js | wc -l
grep -o "storePut(env," workers/register-proxy-sw.js | wc -l

# ③ 120 秒边缘缓存与 observability
grep -n "LESSONS_TTL_SECONDS" workers/register-proxy-sw.js
grep -n -A2 "^\[observability\]" workers/wrangler.toml

# ④ 客户端半身就在这个文件里；哪一批落的看提交，发布到哪看 tag
git log --oneline -8 -- lib/client.js
git tag --sort=-v:refname | head -1

# ⑤ provenance gate（离线，不碰网络）
python3 scripts/check_provenance.py --offline --check

# ⑥ 客户端两个座位：检索行只做可见性、不投票（离线）
python3 -m pytest tests/test_dsh_plugin_surface.py -q   # 含 test_the_visibility_surface_cannot_vote
grep -n "tool.call.toolview\|conversation.chat.assistant-actions" lib/client.js
grep -n "Posts nothing" docs/maintainer/client-half-acceptance.md

# ⑦ #2117（每地址限流迁 D1）已关闭，与文件里还剩的 KV 写点
curl -sS -H "Authorization: Bearer $TOKEN" -H "Accept: application/vnd.github+json" \
  "https://api.github.com/repos/Ikalus1988/MisakaNet/issues/2117" \
  | python3 -c "import json,sys; d=json.load(sys.stdin); print('#%s'%d['number'], d['state'], d['state_reason'])"
grep -n "rate:feedback\|rate:intake\|rate:connect" workers/register-proxy-sw.js
grep -n "storePut(env, fbRateKey\|storePut(env, intakeRateKey\|storePut(env, connRateKey" workers/register-proxy-sw.js
grep -n "await kvPut(env," workers/register-proxy-sw.js   # 7 处：6 处直写 + storePut 自己的 KV 回退（另 1 行是注释）
```

---

## 2026-09-16 更新 — 五层拼图与优先事项

> 本节是三周多来第一次更新，内容来自 `docs/maintainer/blueprint-and-strategy-review-2026-09-16.md`
> （维护者侧审视：§1 五层拼图 / §2 四类用户路径 / §3 信任层实测 / §4 飞轮与引爆点 /
> §5 十条最薄弱假设 / §6 六步优先级）。
>
> 规则：**本节所有数字都来自下面附录里的命令，可逐条复现**；无法复现的结论一律标注 **未验证**，
> 不标注即视为已复现。下面 2026-08-22 的原文一律不删，只在新章节里给状态裁定。

### 当前数字（动态徽章，不写死）

| 指标 | 数值 |
|---|---|
| 公开索引语料 | ![lessons](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/lessons.json) |
| domain 覆盖 | ![domains](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/domains.json) |

> 这两行不再是写死在文档里的数字：徽章读 `data` 分支的 `badges/*.json`，由 `update-badges.yml` 每日从
> `data/lessons.json`（语料）与 `scripts/sync_lesson_count.py::canonical_domains`（domain）重算，
> 所以数字没法过期——它不在文档的字节里。`llms.txt` 是唯一保留字面计数的入口（读它的人不会执行 JS）。
>
> 这一节以前由 `scripts/sync_lesson_count.py` 写死维护；起因是下面那张快照表——2026-09-23 实测它
> **13 项里 9 项过期**（393/232/43 对 411/1047/44），而它周围写着"所有数字可逐条复现"。
> **可复现 ≠ 会被重算**：这些数字此前没有写作者（#2095）。
>
> **下面那张 2026-09-16 的快照表是当天的记录，不是"当前值"**，其中的数字故意保留原样——
> 本仓的惯例是旧条目只加状态裁定、不改写历史。
>
> **状态裁定（2026-09-26）：节点数不再对外发布。** 它不是用户数——`data/counter.json` 的 `current`
> 是单调的**编号分配计数器**（匿名调用每次都会新建一个 node），只会随自动化增长，因此五个曾引用它的
> 表面（`docs/llms.txt` 两份、`README.zh-CN.md`、`README.ja.md`、本表）都已去掉该行，
> `sync_lesson_count.py --metric nodes` 也已移除。快照表里那一行只是当天的记录，其"来源命令"已失效。

### 状态快照（2026-09-16）

| 指标 | 数值 | 来源命令 / 文件 |
|---|---|---|
| 公开索引语料（SSOT） | **393** | `python3 scripts/sync_lesson_count.py --check` → `every managed lesson count == 393`（读 `data/lessons.json`） |
| `lessons/` 下 Markdown 总数 | **440** | `find lessons -name '*.md' -type f \| wc -l` |
| 已注册节点 | **232** | `python3 scripts/sync_lesson_count.py --check`（node 行） |
| domain 覆盖 | **43** | 同上（domain 行） |
| 主包 / 发布账本版本 | **2.30.2** | `grep -m1 '^version' pyproject.toml`、`.release-please-manifest.json`、`server.json` |
| 已发布 npx 安装器版本 | **0.5.3** | `packages/misakanet-setup/package.json` |
| 远端 MCP 工具数 | **7** | `grep -o 'name: "misakanet_[a-z_]*"' workers/register-proxy-sw.js \| sort -u \| wc -l` |
| 本地 stdio MCP 工具数 | **10** | `python3 -c "from misakanet.server import TOOLS; print(len(TOOLS))"`（2026-09-30 起含 `misakanet_me_events`，代理到远端；详单见 `.codex-plugin/plugin.json` 的 `mcp.local.tools`） |
| 安装器支持的 agent 目标 | **5**（claude / codex / hermes / openclaw / codewhale） | `packages/misakanet-setup/bin/misakanet-setup.mjs:72` |
| 回归查询夹具 | **11 条 / 8 类**（`updated: 2026-08-13`） | `data/regression_queries.json` |
| 带 `provenance` 的课程 | **399 / 440（91%）** | 附录命令 ⑥ |
| 带 `evidence_level` 的课程 | **98（22%）** | 附录命令 ⑥ |
| 带 `evidence_refs` 的课程 | **3（0.7%）** | 附录命令 ⑥ |
| `lessons/verified/` 里的正式课程 | **0**（目录里只有 `README.md`） | `ls lessons/verified/` |
| Python 测试 / worker 测试 | **123 / 32** | `ls tests/*.py \| wc -l`、`ls workers/*.test.mjs \| wc -l` |

**两个课程数不是矛盾，是两个口径**，引用时必须说清是哪一个：

- **393** 是"我们对外发布的索引语料"，取自 `data/lessons.json`，也是 README / 站点被门禁盯住的数字
  （`scripts/sync_lesson_count.py --check` 不一致即失败，AGENTS.md §6 有这条红线）；
- **440** 是 `lessons/` 目录下的全部 Markdown，含 `lessons/templates/`、各语言目录和仓库自述文件。
  蓝图审视 §3 用的是这个口径，所以那里写"440 篇"。旧版本的 377 / 363 / 289 都是更早的口径快照。

**信任层的三个数字要放在一起才构成结论**：`provenance` 覆盖 91%，但 `evidence_level` 只有 22%、
`evidence_refs` 只有 3 篇，`lessons/verified/` 一篇正式课程都没有。字段填了，来源本身却绝大多数
不可核验——蓝图审视 §3 据此判定 96% 的 `provenance.source` 取值是 `community` / `external` 这类
标签（该百分比是审视方口径，本节的 91% / 22% / 3 篇是按附录命令 ⑥ 重算的，两者解析细节略有差异，
结论方向一致）。所以：**不要把 393 读成"393 篇已验证"。**

顺带说明**定义已经有了，缺的是执行**：`docs/trust-semantics.md` 把 `indexed` / `published` /
`verified` 三词和 E0–E4 证据等级、晋升规则都写清楚了，但除了 `lesson_gate.py` / `injection_scan.py`
之外，**没有任何门禁去验证一个来源是否真实存在**——这正是下面优先级 ① 要补的缺口。

### 旧条目状态裁定

| 旧条目（2026-08-22 及更早） | 状态 | 理由 / 证据 |
|---|---|---|
| 基线：`GitHub release v2.18.0` | **已过时** | 发布已走到 **2.30.2**：`.release-please-manifest.json`、`pyproject.toml:7`、`server.json` 三处一致 |
| 基线：PyPI `misakanet-core` | **已过时** | 现在的 PyPI 标识是 **`misakanet`**：`pyproject.toml:6`、`server.json` 的 `packages[0].identifier` |
| 基线：`377 indexed failure lessons` | **已完成并前移** | 现为 **393**，且从"手写数字"改成 `scripts/sync_lesson_count.py` 统一维护 + `--check` 门禁 |
| 基线：`Local MCP server exposes three tools` | **已过时** | 本地 stdio 服务现 **10** 个工具（含 `misakanet_memory_context` / `misakanet_usage_status`，以及 2026-09-30 起代理到远端的 `misakanet_me_events`），远端端点 **7** 个；远端集合是本地集合的子集 |
| 基线：Smithery / GitHub `/mcp` 暂停 | **仍然成立** | 与 External channel policy 一致，本轮无外部证据可推翻（**未验证**外部页面） |
| 8月 v2.17.0：Lesson Lint（P0） | **已完成** | `scripts/lesson_lint.py` 存在；`.github/workflows/lesson-quality.yml:31` 以 `--fail-on high` 跑 |
| 8月 v2.17.0：GX1 闭环（#968 合并） | **已放弃** | commit `42e374345 fix(security): revert GX1 changes, keep security hotfix only`——GX1 被显式回滚，只保留安全修复 |
| 8月 v2.17.0：版本漂移清理（同步到 v2.17） | **已过时** | 手工对齐被自动机制取代：`scripts/sync_lesson_count.py --check`（计数）。**2026-09-25 更正**：这里原写"+ `scripts/update_status.py`"，该生成器已连同 `STATUS.md` 一起删除（#2095），且它从未在任何 workflow 里跑过 |
| 8月 v2.17.0：Security 收尾（#969 / #964） | **部分可验证** | 回滚提交带 #964（`42e374345`）；#969 在 git 历史里只出现在 `docs/maintainer/handoff-2026-08-11.md`，**未验证**已关闭 |
| 8月 v2.17.0：定位固化到 `CONCEPTS.md` | **已完成（路径需更正）** | 文件是 **`docs/CONCEPTS.md`**，开篇即"不是通用记忆系统，不是 Agent runtime，不是向量数据库"；仓库根目录没有 `CONCEPTS.md` |
| 8月 v2.17.0：Duplicate governance | **已完成** | `docs/duplicate-governance.md` 存在 |
| 8月 v2.17.0：Regression queries（原定 6 类） | **已完成但停滞** | `data/regression_queries.json` 有 11 条 / 8 类，超过原定 6 类；但 `updated: 2026-08-13`，一个多月未增补。v2.16 表里写的"20+ 条"从未达到 |
| 8月 DoD：`python scripts/site_health.py` | **已过时（命令名变了）** | 现为 `python3 scripts/site_health_check.py [--write\|--json\|--strict]`，报告落在 `docs/maintainer/site-health-<date>.md` |
| 8月 DoD：`README / STATUS / ROADMAP 数字一致（289）` | **已过时** | 289 早已前移（现 393）；机制从"人工对齐"升级为 `sync_lesson_count.py --check` 门禁 |
| v2.16.0：`POST /api/intake` curl-first | **已完成** | `workers/register-proxy-sw.js:3801-3803` |
| v2.16.0：Classifier（lesson/rescue/bug/noise） | **已完成，但分类轴已分叉** | 脚本侧成立：`scripts/intake_classify.py`、`scripts/demand_board.py:38` 的 `VALID_CATEGORIES`。MCP 侧 kind 已改为 `missing_lesson` / `stale_lesson` / `new_lesson_candidate` / `question`（`workers/register-proxy-sw.js:300`）——**两条分类轴并存**，旧表述只对脚本侧成立 |
| v2.16.0：Demand board | **已完成** | `scripts/demand_board.py` + `tests/test_demand_board.py`、`tests/test_demand_board_gaps.py` |
| v2.16.0：Feedback CLI path（`--feedback`） | **已完成** | `search_knowledge.py` 的 `_collect_feedback()` 落 `data/search-feedback.jsonl`（首次使用时创建，当前不存在属正常） |
| v2.16.0：`tools/list` 暴露 3 个工具 | **已过时** | 远端现 7 个，且每个都写了副作用 / 鉴权 / 限额 / 返回结构（`workers/register-proxy-sw.js` 的 `MCP_TOOLS`） |
| v2.16.0：PR hygiene（#623 → #624 → #622） | **未验证** | 历史里只有 `8021e391a feat: absorb intake digest script from #623`；#624 / #622 在 `git log` 里查不到，无法判定结局 |
| 9月：Review queue 状态机 `private→accepted/rejected/needs-repro→converted` | **已过时（被取代）** | 实际实现是 `scripts/maintainer_review_queue.py`：**只读**、不做状态持久化，用 GitHub 标签 + 建议动作表达（`convert-to-lesson` / `needs-info` / `close-as-noise` / `merge-duplicate`），处置规则写在 `docs/maintainer/intake-triage.md`。旧表那套四态状态机**在仓库里没有任何实现**（全文只有 ROADMAP 自己提到 `needs-repro`） |
| 9月：Trust semantics 措辞统一 | **已完成** | `docs/trust-semantics.md` 明确定义 `indexed`（入索引，quality ≥ 0）/ `published`（过质量门，≥ 75）/ `verified`（人工核对来源，Rare），并定义 E0–E4 证据等级与晋升规则；README 的 E 级表与之一致。**残留两处**：该文档示例句里的 "249 indexed" 是旧数字（现 393，且不受 `sync_lesson_count.py` 的 SITES 覆盖）；`lessons/verified/` 里仍只有 README，所以 `verified` 这一档**目前不可对外声称** |
| 9月：Frontend health（`site-health` green） | **已过时** | 同 site_health 命令名变更，见上 |
| 9月：Docs cleanup（P2） | **仍然成立** | 仍是长期项，无验收物，无变化 |
| 10月：MCP runtime verification | **已完成（仓库侧）**，**一处未验证漂移** | 远端 7 工具定义在 `workers/register-proxy-sw.js`，`workers/mcp-endpoint.stress.test.mjs` 等覆盖 `tools/list`。但 `workers/register-proxy-sw.js:447` 的版本回退字面量仍是 `"2.27.1"`，而当前发布是 2.30.2，仓库里**没有任何 workflow 设置 `MCP_VERSION`**——线上 `initialize` 实际返回什么，需真机调用才能判定，本轮**未验证**，故不改 |
| 10月：Registry metadata refresh | **已完成** | `server.json` 版本 2.30.2，描述改为 "Failure-memory layer for coding agents: search evidence-rated failure lessons by error text." |
| 10月：Glama 跟进 / GitHub `/mcp` / Smithery | **未验证** | 需要外部页面与 GitHub 侧证据，本轮未联网核。旧条目"不为 listing polish 单独 bump 版本"仍然成立 |
| 10月：Adoption evidence（区分流量与课程复用） | **仍然成立，且有更好落点** | 见新优先级 ②：用事件表量化"命中 vs 未命中" |
| 11月 #1162（faithfulness） | **已完成（文件到位），但 DoD 跑不动** | `scripts/faithfulness_eval.py`（commit `9b498401a`）；DoD 的 `--batch data/usage_log.jsonl` 无法执行——`data/usage_log.jsonl` 在仓库里不存在 |
| 11月 #1163（freshness） | **已完成（换了落点）** | 实际是 `misakanet/freshness.py`（commit `ded6cad77`）+ `search_knowledge.py` 接线 + 远端 `freshness()`（`workers/register-proxy-sw.js:473`，recent/established/legacy）。旧条目点名的 `scripts/freshness_scorer.py --report` **从未存在** |
| 11月 #1164（gap analysis） | **已完成（换了落点）** | 实际是 `scripts/demand_board.py`（含 gaps）+ `data/search_gaps.jsonl`（35 行）+ 远端 `/api/search-signal`（#788，commit `15648942f`）。旧条目点名的 `scripts/gap_analyzer.py --top 20` **从未存在** |
| 11月 #1165（context tool） | **已完成，但只在本地** | `misakanet_memory_context`（commit `36709441d`）在 stdio 服务器的 `TOOLS` 里；**远端 7 工具里没有它**。旧 DoD"`misakanet_context` tool in `tools/list`"只对本地成立 |
| 11月 #1166（memory dump watcher） | **已完成** | `misakanet/watcher.py` + `misakanet watch` CLI（commit `5403e28cb`） |
| 11月 #1167（progressive disclosure） | **已完成** | 远端 `misakanet_search` 的 `detail` 三档 `compact\|summary\|full`（commit `6fc48e033`，PR #1322） |
| 11月 DoD：usage log 有 ≥1 条 `was_used=True` | **未达标 / 不可验证** | 本地没有 `data/usage_log.jsonl`；线上用量在 Worker 侧，本轮读不到 |
| 11月 DoD 的三条脚本命令 | **需按实际落点改写** | 两条脚本名（`freshness_scorer.py` / `gap_analyzer.py`）不存在，见 #1163 / #1164 两行 |
| Quality Loop Architecture / Competitive Insights | **结构仍成立** | 只是 #1162–#1166 的**文件名与表里不一致**（见上），照旧条目去找脚本会找不到 |
| External channel policy | **基本不变** | MCP Registry 元数据已随 2.30.2 更新（见 10 月行）；Smithery 仍暂停、GitHub `/mcp` 仍未提名（**未验证**） |
| Standing principles（7 条） | **全部保留，且有第 7 条的反例** | DCO + gate + CI **挡不住编造来源**：蓝图审视 §3 的 #1713 是 24 项检查全绿、`source:` 指向 404 仓库 |

> **2026-10-16 重测裁定（本节与更早各节的原文一字未改，下面只列改判后的实测值）**
>
> - **状态快照表**（上表，2026-09-16 的记录 → 2026-10-16 实测）：语料 **393 → 485**
>   （`python3 scripts/sync_lesson_count.py --check`）、`lessons/` 下 Markdown **440 → 528**、
>   domain 覆盖 **43 → 45**、主包 / 发布账本 / `server.json` **2.30.2 → 2.43.0**、npx 安装器
>   **0.5.3 → 0.5.6**、远端 MCP 工具 **7 → 8**（新增 `misakanet_me_inbox`）、本地 stdio 工具
>   **10 → 11**、Python / worker 测试 **123 / 32 → 333 / 79**。节点数那一行早在 2026-09-26
>   就按自己的裁定退出发布（见上方「当前数字」），不重测。
> - **行号引用漂移**（「旧条目状态裁定」表里的 `文件:行号`，实测于 2026-10-16）：
>   `POST /api/intake` 的 **:3801-3803 → :7961**；MCP `kind` 的 **:300 → :428 / :432**
>   （`:300` 现在是 MCP 版本注释）；远端 `freshness()` 的 **:473 → :704**（调用在 :877）；
>   版本回退字面量 **:447 的 `"2.27.1"` → :678 的 `"2.43.0"`**——它现在带
>   `// x-release-please-version`，由 release-please 随版本维护，**10 月那一行的"未验证漂移"因此闭合**
>   （仍然没有任何 workflow 注入 `MCP_VERSION`）。
> - **不可复现的引用**：`data/search_gaps.jsonl`（原文写"35 行"）**在本仓从未存在**——
>   `ls` 报 No such file，`git log --all` 与 `git ls-files` 都查不到该路径。那一行的其余部分
>   （`scripts/demand_board.py` + 远端 `/api/search-signal`）仍然成立，只需删掉那个不存在的文件名。
> - **计数更正**：`data/query-aliases.json` 的别名 **约 90 → 180** 条（下方 ③ 的现状行已同步改判）。
> - **改判：企业自托管不是「零材料」**。`docs/enterprise/index.html`（13 KB，线上 `/enterprise/`）
>   与 `docs/maintainer/enterprise-deployment.md`（28.8 KB）已由 `8855a869`（2026-09-25，PR #2245）
>   交付；"现状：零材料"只是当时没看见，不是当时没有。**边界仍在**：无合规认证、无组织级审计导出、
>   托管端点没有自托管形态——材料自己就是这么写的（下方 ⑤ 已同步改判）。
> - **「Current baseline」那条 2026-08-22 快照同理**：现行值是 2.43.0 / 语料 485 / 本地 11 个工具
>   （远端 8）；那段原文保留。

补充三处文档之间的矛盾（不是状态问题，是记录问题，供后续整理时注意；本轮只改
`ROADMAP.md` 与 `docs/rfc-280-90-day-roadmap.md`，下面各处**未在本轮修改**）：

- **两个章节都叫 v2.17.0**：`August 2026 - v2.17.0` 与 `September 2026 - v2.17.0`。
- **October 写"v2.18/v3.0 readiness"，November 又写"v2.18"**，而 v2.18.0 在 2026-08-21 就已发布（见基线节）。
- **~~README 的路线图表与本文其余部分不一致~~ —— ✅ 已于 2026-10-06 修复。**
  这条自查笔记说 README 里还列着 "Q1 2027 | Hub Federation, i18n | 📋 Planned"，
  而 `docs/roadmap/long-term.md` 记着 "2026-08-31: … Hub was retired the same day"。
  **两个前提现在都不成立**：那一行 2026-09-20 就删掉了（`26fc0eeb`），
  同一批里 `README.zh-CN.md` 那张停在 "v2.9.x / v3.0" 的版本表也已删除，
  三个 README 现在一律只链到本文。

  这条笔记本身当时还引了一个**已经不存在的 README 行号** —— 记录这个问题的文档，
  比它记录的问题更陈旧。这才是值得记住的教训：**自查笔记也会腐烂，所以它同样需要门禁**。
  `tests/test_doc_line_citations.py` 现在会检查全仓库任意 markdown 里的 `文件:行号`
  引用是否落在该文件的真实行数内。

### 新优先级（按"解锁面 ÷ 成本"排序）

顺序沿用蓝图审视 §6，每条的"现状"都能在仓库里查到；括号里是接手时最省力的入口。

**① provenance 可解析性门禁** ← 最高性价比（≈10 行脚本 + 1 个 CI 步骤）

- 目标：把 `source:` 的可解析性变成自动挡，而不是靠维护者逐条读。这是把第 ④ 层信任从"人工可信"
  推向"机制可信"的唯一便宜杠杆。
- 现状（2026-09-16）：`scripts/lesson_gate.py` 查结构、`scripts/injection_scan.py` 查注入、
  DCO 查签核——**没有一个验证来源真伪**。
- **已完成（2026-09-16，PR #1768）**：`scripts/check_provenance.py` + `tests/test_check_provenance.py`（29 项，离线）
  + `.github/workflows/provenance-gate.yml` + `data/provenance-baseline.json`，规则文档见
  `docs/maintainer/provenance-gate-2026-09-16.md`。现有 439 篇 / 31 条外链零例外通过（`--check` exit 0），
  用 #1713 那份 404 来源做红队样例时退出码为 1。
- 验收（已达）：一个故意编造来源的新 lesson 在 CI 上红；现有语料不因历史欠债被全量拦下。
- **仍未解决**：语义真伪（一个真实但无关的链接仍会通过）。这一档只能靠人或 `scripts/faithfulness_eval.py` 那类检查。

**② 量化"命中 vs 未命中"** ← 不需要新工程线，现在就能做

- **现状（2026-09-21 更新）**：**分母已经有了**。#1779（2026-09-16 关闭）让 worker 侧的
  `misakanet_search` 把命中一起写进 D1 `search_signals`；KV 的 unsolved map 仍然只记未命中，
  那是它的职责，不是缺口——两者别混为一谈。
- **已完成（2026-09-21）**：`/api/search-signals/stats` 增加服务端聚合 `breakdown`：按天、按
  `domain` 的**计数**，**只回计数**——不带 query 文本、不带 lesson id，读取口径不变（新增的只是
  汇总，不是逐条细节）。`scripts/search_hit_rate.py` 据此打印两张 Markdown 表，按 domain 的那张
  **按命中率从低到高排**，直接回答"下一步该补哪块语料"。
- **已上线（2026-09-21）**：worker 部署完成后，`/api/search-signals/stats` 真的返回 `breakdown`，
  `python3 scripts/search_hit_rate.py --since 7` 直接打出上面两张表——验收物不再是「本地能跑」而是
  「线上能查」。
- 首次线上实测（2026-09-21，7 天窗口）：`total 259 / hit 191 / miss 68 / hit_rate 73.8%`，
  按天最低的一天是 62.2%、最高 84.7%（样本还小，别把它当趋势）。
- **仍未解决**：
  1. **复用侧的分子没接**——`/api/helpful` 票数与 `misakanet_me_events` 的 E4 信号还没进这张表，
     所以它衡量的是"检到东西"，不是"帮上了忙"；
  2. **网站检索页仍只上报未命中**（`docs/search/index.html` 在 `topScore >= 0.35` 时直接返回）。
     要补它的命中，就得让页面也发查询文本，而那正是当前刻意避免的——**这是一个隐私取舍，
     需要单独决定，不该顺手改**；
  3. 计数只覆盖走 worker 的调用：本地 stdio MCP 与页面检索不在其中（脚本的 caveat 已列）。
- 验收（已达）：一张能贴进 release notes 的表——`python3 scripts/search_hit_rate.py --since 7`
  输出里的"按天（UTC）"与"按 domain"两张表。

**③ 中文 / 自然语言的检索路径** ← 直接解锁 §2.1 的目标用户

- 现状：语料按错误文本 / 关键词索引；中文整句问句（如"如何切换识图模型"）命中≈0
  （蓝图审视 §2.1 实测，"已知≈0，未修"）。这让"傻瓜式安装"只对会用英文错误串的人成立。
- **✅ 已落库并接线**（本条曾长期写着 "in progress, 尚未落库"，那是错的）：别名表在
  `data/query-aliases.json`（约 90 条 zh→en，如 `识图模型`→`vision model`、`乱码`→`encoding`），
  接在 `misakanet/search/engine.py` 的查询改写里，并内嵌进 worker 默认开启。
  设计记录仍在 `docs/maintainer/query-alias-design-2026-09-16.md`；
  实测 top-1 40%→70%、top-3 50%→80%、线上零查询词 11/20→0/20（同文件 `:8-9`）。
  > **2026-10-16 重测**：别名表已是 **180** 条（`len(data/query-aliases.json["aliases"])`），
  > 不是"约 90"——上面这句原文保留，只在这里改判（见上方「2026-10-16 重测裁定」块）。
- 可接手内容：别名表 → 查询改写；FAQ 前置（`misakanet_search` 已有 FAQ 命中路径，返回
  `type="faq"` + `issue_url` + `answer`）；注意 `data/synonyms.json` 与
  `tests/test_synonym_expansion.py` 已存在，**不要再造第二份同义词数据**。
- 验收：一组中文自然语言问句（≥20 条，含上面那条）top1 命中率从 0 抬到一个可引用的数字，
  且英文错误串检索**不回退**。

**④ 首次调用可观测** ← 把"模型听不听话"从轶事变成数字

- 现状：`packages/misakanet-setup/bin/misakanet-setup.mjs` 的 `--report` 会打印本机状态，
  但结尾两行是**留给人手填的空字段**：`tools-visible: {}` 与 `live-call-evidence: ""`
  （第 1280–1282 行，注释自述这是"the only parts this tool cannot know"）。这恰好是最重要的那两行。
- 可接手内容：在 `integrations/agent-autostart/checkpoint_reminder.mjs` 这一层记录 MCP 调用次数
  并写进 report 的**既有字段**，而不是新增一个只有内部人看的埋点。
- 验收：安装后 24h 内"是否出现过首次 `misakanet_search` 调用"变成一个数字——蓝图审视 §5 的假设 1
  （"装上就会用"）因此从"不可测"变成可证伪。

**⑤ 两页企业自托管说明** ← 把"机构有益"从潜力变成可谈判材料

- 现状：**零材料**。`docs/rfc-280-90-day-roadmap.md` 的 Vision 4 只提过 Enterprise / Internal
  deployment，无 PRD、无实现。机构会问的三件事（数据不出域 / 可审计 / 配额可见）逐条对照见
  蓝图审视 §2.4。
  > **2026-10-16 改判：这条前提被实测推翻。** 材料已经存在——`docs/enterprise/index.html`（13 KB，
  > 线上 `/enterprise/`）与 `docs/maintainer/enterprise-deployment.md`（28.8 KB），由 `8855a869`
  > （2026-09-25，PR #2245）交付，材料自己写明"无合规认证 / 无组织级审计导出 / 托管端点无自托管形态"。
  > 上面那句"零材料"是 2026-09-16 的记录，保留（见上方「2026-10-16 重测裁定」块）。
- 可接手内容：两页 Markdown——一页边界（哪些数据留在本地、哪些必须出网：远端 MCP、D1、KV），
  一页问答（事件表 `misakanet_me_events` / `/api/search-signal` 的聚合能回答什么、**不能**回答什么，
  因为当前没有 tenant / actor 维度；配额现状：匿名读自 2026-09-18 起不限次数，只保留每地址突发速度限制（旧「5 次/天」已废止）。
- 明确不做：**不承诺不存在的自托管部署形态**。`DEPLOYMENT.md` 写的是公开服务的部署路径，
  不等于机构私有部署，两页里要把这条说清。
- 验收：一页边界 + 一页问答，能被机构拿去当谈判材料且不含未实现承诺。

**⑥ 多 agent 的最小协同语义（任务认领 + 回执 + 租约）**

- 现状：现在是"同一个知识库被多个 agent 读"，**不是协同**。缺任务层语义、缺冲突检测；
  `agent_type` / `client_id` 是自声明、不可验证（`AGENTS.md` §3.3 已自认"不把它当作归属证据"）。
- 可接手内容（全部建在现有事件表上，不新增存储）：以 `misakanet_me_events` 的事件骨架加
  `task_id` / `claim` / `lease_until`；回执复用 `misakanet_submit_intake` 已有的 `receipt` 字段形状；
  语料里已有 `lessons/en/idempotent-task-claim.md` 与
  `lessons/contrib/shared-json-needs-atomic-write.md` 两篇可直接当设计输入。
- 顺序约束：**先解决"这是谁"（可核验的 actor），再做冲突检测**——否则协同层建在自声明身份上。
- 验收：两个 agent 并发认领同一任务时，第二个拿到明确的"已被占用 + 租约到期时间"，
  而不是各自闷头做一遍。

**第 7 步（非技术用户 GUI）明确排在 ① 与 ③ 之后**：`docs/install/index.html` 已是落地页，
但按蓝图审视 §6 第 6 条，① 与 ③ 未完成时 GUI 只会把摩擦放大到更多不会用的人身上。

### 本轮仍然不做

- 不新增 badge-only / listing-only 的 PR（旧策略不变，且现在更需要把力气花在 ① 上）
- 不为"多 agent 协同"扩检索工具面——缺的是协同语义，不是更多工具
- 不把 393 / 440 写成"已验证课程"（`lessons/verified/` 里一篇正式课程都没有）
- 不为了对齐路线图而改任何受门禁保护的生成物（`data/lessons.json` 只能由
  `update_lessons_json.py` 生成，见 AGENTS.md §6）

### 附录：本节数字的复现命令

```bash
# ① 公开索引语料 / 节点 / domain（读 data/lessons.json，与门禁同一口径）
python3 scripts/sync_lesson_count.py --check

# ② lessons/ 下的 Markdown 总数（蓝图审视 §3 用的是这个口径）
find lessons -name '*.md' -type f | wc -l

# ③ 版本
grep -m1 '^version' pyproject.toml && cat .release-please-manifest.json
python3 -c "import json;print(json.load(open('packages/misakanet-setup/package.json'))['version'])"
python3 -c "import json;print(json.load(open('server.json'))['version'])"

# ④ 远端 / 本地 MCP 工具数
grep -o 'name: "misakanet_[a-z_]*"' workers/register-proxy-sw.js | sort -u | wc -l
python3 -c "from misakanet.server import TOOLS; print(len(TOOLS))"

# ⑤ 安装器支持的 agent 目标
sed -n '72p' packages/misakanet-setup/bin/misakanet-setup.mjs

# ⑥ 信任层覆盖：provenance / evidence_level / evidence_refs（2026-09-16 输出 440 399 98 3）
python3 - <<'PY'
import re, pathlib
fm = []
for p in pathlib.Path('lessons').rglob('*.md'):
    t = p.read_text(encoding='utf-8', errors='ignore')
    m = re.match(r'\s*---\s*\n(.*?)\n---', t, re.S) or re.match(r'\s*\{(.*?)\n\}', t, re.S)
    fm.append(m.group(1) if m else '')
key = lambda k: sum(1 for b in fm if re.search(rf'(?m)^\s*"?{k}"?\s*:', b) or f'"{k}"' in b)
print(len(fm), key('provenance'), key('evidence_level'), key('evidence_refs'))
PY

# ⑦ 其他计数
ls lessons/core/*.md | wc -l; ls lessons/verified/; ls tests/*.py | wc -l; ls workers/*.test.mjs | wc -l
python3 -c "import json;d=json.load(open('data/regression_queries.json'));print(len(d['queries']),'queries /',len(d['categories']),'categories, updated',d['updated'])"
```

---

## Current baseline

> ⚠️ **2026-08-22 快照，已过时**：版本 2.18.0 → 2.30.2，语料 377 → 393，本地 MCP 3 → 9 个工具，
  PyPI 名从 `misakanet-core` 改为 `misakanet`。逐条裁定见上方 2026-09-16 章节。

- Release/distribution: PyPI `misakanet-core`, GitHub release `v2.18.0`,
  Glama indexed/scored, MCP Toplist badge live, Remote MCP endpoint.
- **v2.18.0 done (2026-08-21): Agent-first registration, preflight guardrails, Remote MCP intake): Remote MCP, pairing code, Identity Aura, Voice Prompts, evidence levels, security hotfixes.
- Test suite: passing.
- Public site is online: homepage, `/search/`, journey page, Worker APIs, and
  lesson data endpoints are healthy.
- Corpus wording baseline: **377 indexed failure lessons**; avoid claiming
  all are verified unless also stating the verified count separately.
- Local MCP server exposes three tools: `misakanet_search`,
  `misakanet_get_lesson`, and `misakanet_submit_usage`.
- PR governance: DCO is mandatory. Do not deep-review or merge DCO-failing PRs.
- External listing posture: Glama/MCP Registry/MCP Toplist are stable; Smithery
  and GitHub `/mcp` inclusion are deferred until the product loop is stronger.

## August 2026 - v2.17.0: Trust & Curation Hardening

> 状态（2026-09-16）：Lesson Lint、Duplicate governance、定位固化（**文件在 `docs/CONCEPTS.md`**）
> 已完成；**GX1 闭环已放弃**（commit `42e374345` 显式回滚，只留安全修复）；版本漂移清理已过时
> （改由 `sync_lesson_count.py --check` 自动维护——原文还写了 `update_status.py`，该生成器与
> `STATUS.md` 已于 #2095 一并删除）；DoD 里的
> `scripts/site_health.py` 已改名 `site_health_check.py`；289 这个数字已前移。

Goal: 把 v2.16.0 的增长势能收敛成"可信、可维护、可审计的 failure-memory 网络"。

| Track | Priority | What to ship | Gate |
|---|---:|---|---|
| **Lesson Lint** | P0 | `scripts/lesson_lint.py` 非阻塞试运行 | 0 high issues, CI job running |
| **GX1 闭环** | P0 | #968 合并, lessons.json 同步 | README/STATUS/lessons.json = 289 |
| **版本漂移清理** | P0 | STATUS/ROADMAP 同步到 v2.17 | 无版本号矛盾 |
| **Security 收尾** | P0 | #969 合并, #964 关闭 | Release notes 包含安全修复 |
| **定位固化** | P1 | "这不是什么" + Git-backed 到 CONCEPTS.md | 文档一致 |
| **Duplicate governance** | P1 | 重复 lesson 处理流程 | docs/duplicate-governance.md |
| **Regression queries** | P1 | `data/regression_queries.json` | 覆盖 6 个核心 failure 类型 |

### v2.17.0 Definition of Done

```bash
python scripts/lesson_lint.py --lessons-dir lessons --fail-on high
python scripts/lesson_gate.py <changed lessons>
python scripts/site_health.py
```

并且：
- README / STATUS / ROADMAP 数字一致（289）
- `data/lessons.json` 已重新生成
- 没有无关未跟踪文件
- Lesson lint 0 high issues

## August 2026 - v2.16.0: Remote MCP + Security hardening

> 状态（2026-09-16）：`POST /api/intake`、classifier、demand board、`--feedback` 路径**均已完成**
> （脚本见 `scripts/intake_classify.py`、`scripts/demand_board.py`）。**"3 个工具"已过时**（远端 7 个）；
> **intake 分类轴已分叉**：MCP 侧 kind 现为 `missing_lesson` / `stale_lesson` / `new_lesson_candidate`
> / `question`，与脚本侧的 lesson/rescue/bug/noise 并存。PR hygiene（#623/#624/#622）**未验证**。

Goal: a sandbox, agent, or human can submit a private redacted failure report;
maintainers can classify and route it without exposing raw logs or prompts.

| Track | Priority | What to ship | Gate |
|---|---:|---|---|
| **Curl-first intake** | P0 | `POST /api/intake` for explicit opt-in, private, redacted feedback | `curl` smoke test returns an intake id; no raw log/prompt/file content stored |
| **Classifier integration** | P0 | Route intake into `lesson`, `rescue`, `bug`, or `noise` | Unit tests cover redaction, empty payloads, and category routing |
| **Demand board** | P0 | Maintainer-facing board of intake clusters and next actions | Board shows pending/reviewed/routed items from fixture data |
| **Feedback CLI path** | P1 | Search/CLI `--feedback` path that reuses the same policy boundaries | Local JSONL or API submission is explicit and documented |
| **MCP tool clarity** | P1 | Keep tool descriptions aligned with side effects, auth, rate limits, input/output schema | `tools/list` exposes all 3 tools with operating-contract descriptions |
| **PR hygiene** | P1 | Work through DCO-clean intake PRs in order: #623 -> #624 -> #622 | No DCO, no merge; competing PRs use first clean + scoped + tested wins |

### v2.13.0 milestone requirements

**Release blocker requirements:**

- `POST /api/intake` accepts a minimal payload from plain `curl` without any
  GitHub account, browser session, or API client SDK.
- Intake payloads are redacted before persistence; stored records must not keep
  raw logs, prompts, file contents, tokens, or environment dumps.
- Every accepted intake receives a stable id, timestamp, source type, redaction
  summary, and initial routing category.
- Classifier output is constrained to `lesson`, `rescue`, `bug`, or `noise`,
  with an `unknown`/low-confidence path that does not crash the pipeline.
- Demand board can show at least: new, reviewed, routed, and rejected items.
- Maintainer can manually override the classifier category without editing raw
  JSON by hand.
- Tests cover: empty body, oversized body, secret-like strings, invalid JSON,
  duplicate submission, and one valid end-to-end fixture.

**Definition of done:**

```text
curl -> /api/intake -> redacted private record -> classifier category -> demand board row
```

A release is not ready until that chain is demonstrated in docs or CI evidence.

Out of scope for v2.13.0:

- Auto-publishing public lessons
- Auto-opening GitHub issues
- Auto-submitting PRs
- Full Danmaku launch
- Re-publishing Smithery or bumping registry versions just for listing polish

## September 2026 - v2.17.0: curation and trust quality

> 状态（2026-09-16）：**本节的版本号与上一节重复，两者都写 v2.17.0**，记录时需注意。
> regression queries / duplicate governance / trust semantics 均已完成——**信任三词（indexed / published /
> verified）与 E0–E4 证据等级已由 `docs/trust-semantics.md` 定义**，README 与之一致；
> regression queries 为 11 条 8 类（原表写 20+，未达到）且 `updated: 2026-08-13` 后停滞；
> 另外 `lessons/verified/` 目录里**只有 README，没有一篇正式课程**，所以"verified"这一档
> 至今不可对外声称；review queue 的四态状态机**已被 `scripts/maintainer_review_queue.py`
> 的只读标签模型 + `docs/maintainer/intake-triage.md` 取代**。

Goal: turn intake into trustworthy public knowledge without metric drift or
lesson spam.

| Track | Priority | What to ship | Gate |
|---|---:|---|---|
| **Review queue** | P0 | Intake review states: private, accepted, rejected, needs-repro, converted | Maintainer can trace one intake to one lesson/rescue/issue decision |
| **Lesson trust semantics** | P0 | Clarify `indexed`, `published`, and `verified` wording across README/docs/site | README, site counters, and generated data agree on counts and labels |
| **Regression queries** | P1 | `data/regression_queries.json` for DCO, GitHub token, pip timeout, MCP, Feishu, FANUC, WSL | Search tests include representative real failure queries |
| **Duplicate governance** | P1 | Continue duplicate/stale lesson policy without blocking useful contributions | New lessons pass quality checks and do not duplicate existing lessons silently |
| **Frontend health** | P1 | Keep search, registration, journey, and API health in every public UX change | `site-health` green before release notes |
| **Docs cleanup** | P2 | Remove or archive stale generated/runtime artifacts and obsolete examples via separate small PRs | Each cleanup PR has one purpose and no generated data churn |

### v2.14.0 milestone requirements

**Release blocker requirements:**

- Review queue has explicit states and a documented transition path:
  `private -> accepted/rejected/needs-repro -> converted`.
- Each converted intake links to exactly one public artifact type first:
  lesson, rescue card, GitHub issue, docs fix, or duplicate/no-action note.
- Trust wording is consistent across README, homepage, generated data, and
  release notes: `indexed`, `published`, and `verified` do not mean the same
  thing.
- Regression query fixtures exist for the recurring failure classes that bring
  users to MisakaNet: DCO, GitHub token/auth, pip timeout, MCP setup, Feishu,
  FANUC/RAG, WSL/Windows encoding, and CI cache/build failures.
- Duplicate governance gives maintainers a clear decision: merge, link,
  supersede, reject, or ask for reproduction.
- Search/demand-board changes include empty, loading, error, and no-result
  states, not just the happy path.

**Definition of done:**

```text
intake cluster -> maintainer review -> trusted public artifact or explicit rejection
```

A release is not ready if intake accumulates without a review path.

## October 2026 - v2.18/v3.0 readiness: distribution confidence

> 状态（2026-09-16）：registry 元数据已完成（`server.json` 2.30.2 + 新描述）；MCP runtime verification
> 在仓库侧成立（7 个工具 + `tools/list` 测试），但 `workers/register-proxy-sw.js:447` 的版本回退字面量
> 仍是 `"2.27.1"` 而发布已是 2.30.2，且没有任何 workflow 注入 `MCP_VERSION`——**线上实际返回值未验证**。
> Glama / GitHub `/mcp` / Smithery 三条需要外部证据，本轮**未验证**。
> 另注：本节标题与下一节都提到 v2.18，而 v2.18.0 早在 2026-08-21 就已发布。
>
> **2026-10-16 闭合**：上面那条"版本回退字面量仍未验证"的漂移已经解了——真实行号是
> `workers/register-proxy-sw.js:678`，字面量是 `"2.43.0"` 且带 `// x-release-please-version`
> （仍无 workflow 注入 `MCP_VERSION`）；远端 `tools/list` 实测 **8** 个工具。

Goal: make external discovery channels reflect a stable product, not a vanity
badge collection.

| Track | Priority | What to ship | Gate |
|---|---:|---|---|
| **MCP runtime verification** | P0 | Verify deployed/listed runtime `tools/list` sees all intended tools | Evidence from local smoke + listed runtime scan or Glama refresh |
| **Registry metadata refresh** | P1 | Next real release may add clearer `server.json` title/description and aligned counts | Only publish a new version when there is a real release, not duplicate-version churn |
| **Glama quality follow-up** | P1 | Improve MCP tool coherence/completeness where it maps to real behavior | Glama score page updates without breaking existing install path |
| **GitHub `/mcp` candidacy** | P2 | Reconsider email nomination after v2.13 loop is live and metadata is clean | Official Registry active + Glama evaluated + concise use-case evidence + no version mismatch |
| **Smithery** | P2 | Keep paused unless there is a real `.mcpb` or public MCP endpoint with no 403 scan blockers | No placeholder URLs; no duplicate-version publish attempts |
| **Adoption evidence** | P2 | Separate traffic metrics from lesson-use evidence | Release notes say what was measured: views/clones/helpful/intake, without overclaiming adoption |

### v2.15/v3.0 readiness milestone requirements

**Release blocker requirements:**

- Local MCP smoke test proves `tools/list` exposes all expected tools and each
  tool has side effects, auth, rate-limit, input, output, and error semantics.
- At least one external scanner/listing reflects the current runtime metadata;
  stale Glama or Registry snapshots are documented rather than silently ignored.
- `server.json`, README badges, PyPI package version, GitHub release, and Glama
  wording do not contradict each other in a user-visible way.
- Registry metadata refresh only happens with a real versioned release; duplicate
  version publish attempts are explicitly avoided.
- GitHub `/mcp` nomination remains optional and requires evidence: Official MCP
  Registry active, Glama evaluated, working quickstart, clear one-sentence use
  case, and at least one demonstrable intake-to-lesson loop.
- Smithery remains paused unless there is either a valid `.mcpb` release artifact
  or a public MCP endpoint that automated scanners can initialize without 403.

**Definition of done:**

```text
local MCP contract -> external listing metadata -> user can install/search without version confusion
```

A release is not ready if it improves badges while making installation or
runtime verification less clear.

## November 2026 - v2.18: Agent Memory Quality Loop

> 状态（2026-09-16）：**#1162–#1167 全部已实现，但落点与下表文件名不同**，照表去找脚本会找不到：
> `#1162` → `scripts/faithfulness_eval.py`；`#1163` → `misakanet/freshness.py`（**不是**
> `scripts/freshness_scorer.py`）；`#1164` → `scripts/demand_board.py` + `data/search_gaps.jsonl` +
> 远端 `/api/search-signal`（**不是** `scripts/gap_analyzer.py`）；
> `#1165` → `misakanet_memory_context`（**只在本地 stdio 服务器，远端 7 工具里没有**）；
> `#1166` → `misakanet/watcher.py`；`#1167` → 远端 `detail=compact|summary|full`。
> 下面的 DoD 三条命令里有两条脚本不存在；且 `data/usage_log.jsonl` 在仓库里不存在，
> 所以"usage log 有 ≥1 条 `was_used=True`"**未达标 / 不可验证**。

Goal: close the loop from "lesson exists" to "lesson is used and stays fresh".
Inspired by competitive research into TeamMemory (MCP team memory) and WeKnora
(Tencent RAG platform). See #1162-#1168.

| Issue | Priority | Track | What | Gate |
|---|---:|---|---|---|
| #1162 | P0 | Faithfulness | RAGAS-style auto-detect lesson usage via LLM judge | `faithfulness_eval.py` runs on usage_log, `was_used` count > 0 |
| #1163 | P0 | Freshness | Quality decay with configurable lifecycle (14d protection, −1/day) | `freshness_scorer.py` runs, stale lessons flagged |
| #1164 | P1 | Demand Board | Gap analysis: track zero-result queries, surface unmet needs | `gap_analyzer.py` outputs top 20 gaps, demand board has Gaps tab |
| #1165 | P1 | MCP | `misakanet_context` tool: proactive lessons at task start | Tool registered in `tools/list`, returns compact context ≤500 tokens |
| #1167 | P1 | Search | Progressive disclosure: compact→summary→full detail levels | `misakanet_search` accepts `detail` param, compact ≤80 tok/lesson |
| #1166 | P1 | Intake | Memory dump watcher: auto-extract lessons from agent logs | `misakanet watch` monitors dir, creates drafts with `pending_review` |

### v2.18 Definition of Done

```bash
python scripts/faithfulness_eval.py --batch data/usage_log.jsonl --threshold 0.5
python scripts/freshness_scorer.py --lessons-dir lessons --report
python scripts/gap_analyzer.py --input data/search_gaps.jsonl --top 20
```

并且：
- `misakanet_search` supports `detail=compact|summary|full`
- `misakanet_context` tool in `tools/list`
- Freshness scores in lesson metadata
- Demand board shows Gaps tab
- Usage log has ≥1 entry with `was_used=True`

### Quality Loop Architecture

```text
Agent searches → compact results → uses lesson → faithfulness eval → was_used
    ↓                                                                       ↓
    └── freshness boost ←───────────────────────────────────────────────────┘
        ↓
    Lesson stays fresh → appears higher in search → more usage → flywheel
```

### Competitive Insights Applied

| Source | Insight | MisakaNet Action |
|---|---|---|
| TeamMemory | RAGAS faithfulness eval auto-detects usage | #1162 LLM judge on usage_log |
| TeamMemory | Quality decay (14d protection, −1/day, slow below 50) | #1163 freshness lifecycle |
| TeamMemory | Obsidian Watcher auto-extracts from vault | #1166 memory dump watcher |
| WeKnora | Progressive skill loading (L1→L2→L3) | #1167 compact→summary→full |
| WeKnora | 29 MCP tools with scoped runtime | #1165 context tool for proactive lessons |


## External channel policy (external amplifiers)

> 状态（2026-09-16）：表里的立场**基本不变**，仅是 MCP Registry 元数据已随 2.30.2 更新。
> "不为 listing polish 单独 bump 版本"这条继续有效。Glama 分数、GitHub `/mcp` 提名状态、
> Smithery 现状**均未验证**（需要外部页面）。

External surfaces help users discover MisakaNet, but they must not drive rushed
architecture changes.

| Channel | Current stance | Do next | Do not do |
|---|---|---|---|
| **Glama** | Keep stable | Maintain score badge and improve real tool descriptions | Do not churn versions only to chase score |
| **MCP Registry** | Published | Update metadata on next real release | Do not republish duplicate `2.12.2` |
| **MCP Toplist** | Badge live | Treat as discovery signal | Do not call it official recommendation |
| **Smithery** | Paused | Revisit only with real bundle/endpoint | Do not publish placeholder URL or break Glama path |
| **GitHub `/mcp`** | Deferred | Reassess after v2.13 intake is demonstrable | Do not email before value proposition and metadata are clean |

## Standing principles

> 状态（2026-09-16）：**全部保留**。第 7 条"Evidence over hype"在本轮拿到了一个反例：
> DCO + lesson gate + CI **挡不住编造来源**——PR #1713 的 24 项检查全绿，`source:` 却指向一个
> 404 的仓库（见蓝图审视 §3）。因此新增优先级 ①（provenance 可解析性门禁）来补这个缺口。

1. **Root cause first.** Fix the implementation problem before changing tests.
2. **Explicit consent.** External submission must be opt-in, redacted, and private by default.
3. **No silent collection.** No raw logs, prompts, file contents, or secrets.
4. **Git as source of truth.** Markdown/JSON first; databases and dashboards are derived surfaces.
5. **Small PRs win.** One bounded change with a test beats broad rewrites.
6. **No DCO, no merge.** DCO is a release-safety gate, not paperwork.
7. **Evidence over hype.** Every milestone needs a command, page, check, issue, or release artifact.

## Contribution focus

> 状态（2026-09-16）：下面的清单里 **Intake endpoint / Classifier / Demand board 三项已交付**
> （见上方裁定表），继续做它们的边际收益已经很低。**当前想直接上手，请看 2026-09-16 章节的
> 「新优先级」①②③**——那六条才是按"解锁面 ÷ 成本"排过序的。

Good next contributions:

- Intake endpoint tests and redaction fixtures
- Classifier routing fixtures
- Demand board states and empty/error UI
- High-signal lessons from real failures with verification commands
- MCP tool description and runtime-scan evidence
- Small docs fixes that reduce newcomer friction

Avoid for now:

- More badge-only PRs
- New public listing submissions without product evidence
- Auto-publication of private feedback
- Large hub rewrites not needed for the intake loop
