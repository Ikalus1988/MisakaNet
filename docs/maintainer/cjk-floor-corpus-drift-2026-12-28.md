# CJK floor 被无关语料漂移挤爆：`Node.js 连接被重置`（2026-12-28）

## 症状

`workers/search-dual-floor.test.mjs` 在 `origin/main`（`9b64a236c`，`data/lessons.json` 1,409 行）上是绿的：

```
English  hit1 17/20  hit3 19/20  (floors 16/19)
CJK      hit1 15/22  hit3 18/22  (floors 11/18)
```

同一测试叠上 `origin/intake-batch/2026-12-28`（`9abbbf5c9`，1,428 行，比 main 多 19 篇机器人/控制器课程）后，CJK top-3 掉到 17/22（floor 18），唯一掉榜的是 `zh-15`：

- 查询：`Node.js 连接被重置`
- 期望：`n8n-nodejs-econnreset-connection-reset-fix`
- main：第 3 名；batch：第 5 名（前 3 是 `git-push…connection-reset`、`restricted-windows-sandbox…`、`postgresql-connection-pool…`）
- 英文 floors 不变：17/20 · 19/20；其余 21 条 CJK 行名次/结果集合不变。

## 归因：不是 `node.js` 没扩出 `nodejs`，是缺稀有错误码 `econnreset`

`Node.js 连接被重置` 的原始 token 只有 `node`、`js`。修复前的 alias 展开是：

```
node js 被 connection reset nodejs
```

- `连接 → connection`、`重置 → reset` 两条命中；
- `nodejs ↔ node` 是双向条目，查询里的 `Node` 已经通过 canonical 侧注入 `nodejs`。所以 **`nodejs` 并没有缺席**；含点号分词只是顺带产生 `node`/`js` 两个泛词 token。
- 真正缺席的是目标课程标题/frontmatter/正文里最有区分度的词 `econnreset`：中文整句「连接被重置」没有条目，被拆成 `connection` + `reset` 两个泛词。

main（1,409 行）的 BM25 拆解（相关 term 的 df / idf：`node` 193/1.9861、`js` 158/2.1856、`connection` 54/3.2531、`reset` 42/3.5018、`nodejs` 36/3.6540）：

| 英文排序 | 课程 | 总分 | 命中 term（doc len） |
|---|---|---:|---|
| 1 | `git-push-to-github-hangs-then-recv-failure-connection-reset` | 12.40 | node / js / connection / reset（len 58） |
| 2 | `n8n-nodejs-econnreset-connection-reset-fix` | 11.59 | node / js / connection / reset / nodejs（len 179） |
| 3 | `postgresql-connection-pool-exhaustion-ar` | 11.55 | node / js / connection / nodejs（len 83） |

英文第 1 的 `git-push` 只差没有 `nodejs`；`n8n` 与 `postgresql` 只差 0.04 分，且 `n8n` 文档更长（b=0.5 长度归一化吃亏）。CJK bigram 通道的第 1/2 名是 `restricted-windows-sandbox…`（9.23）和 `services-txt-rewritten…`（9.17），RRF 融合后 `n8n` 借英文第 2 与 CJK 第 2 同分、userScore 破平排在第 3。

batch（1,428 行）里两篇新增课程含 `reset`，`reset` 的 df 42 → 44、idf 3.5018 → 3.4692：

- `n8n`：11.59 → **11.58**（它命中 `reset`，被降权）
- `postgresql`：11.55 → **11.59**（它不含 `reset`，几乎不动）
- 英文排序变成 git-push 12.40 / postgresql 11.59 / n8n 11.58；RRF 融合后 `n8n` 排到第 5。

所以这是「查询缺稀有实体词 + 泛词/文档长度主导，于是几个无关新课的 df 漂移就能把 0.04 分翻面」的结构性脆弱，不是 floor 本身的问题。

## 修法：补词法映射，不改排序公式和地板

`data/query-aliases.json`（schema v2 → v3，182 条）加两条通用映射，均为现有手工词表的普通条目，不是代码里针对单条 query 的特判：

1. `连接被重置` → `econnreset connection reset`（`zh-en`，one-way，replace）：整句最长匹配会覆盖单独拆开的 `连接`/`重置`，同时保留两个泛词并注入真实错误码 `econnreset`（语料 token df=5，worker 索引 df=4，idf ≈ 5.75）。
2. `node.js` → `nodejs`（`tool-variant`，one-way）：把带点号的产品写法显式归一化到语料里的 `nodejs` token，不再依赖 `node` 恰好作为双向条目的 canonical 侧被匹配到。

同时：

- 用 `scripts/expand_query.py --emit-worker-table` 重生成 `workers/register-proxy-sw.js` 里的 `QUERY_ALIAS_TABLE`，`QUERY_ALIAS_VERSION` 2 → 3；**没有改 scoring/floor/fusion 代码**。
- Python 检索引擎共用同一张 alias 表，因此 `tests/fixtures/ranking-snapshot.json` 中该 query 的顺序/分数变化是预期行为，已在 WSL 里用 `python3 scripts/gen_ranking_snapshot.py` 重生成（只动 `Node.js 连接被重置` 一行）。
- 未改 `workers/search-dual-floor.test.mjs` 的 floor（EN 16/19、CJK 11/18，其中 CJK top-3 floor 仍为 18），未改 `data/search-floor-queries.jsonl` 的 expected，未改 release-please CHANGELOG。

修复后该 query 展开为：

```
node js econnreset nodejs connection reset
```

## 验证数字

同一命令：`node --test workers/search-dual-floor.test.mjs`

| corpus | 状态 | English hit1/hit3 | CJK hit1/hit3 | `Node.js 连接被重置` |
|---|---|---|---|---|
| main（1,409） | before | 17/20 · 19/20 | 15/22 · 18/22 | rank 3（英文 2） |
| main（1,409） | after | 17/20 · 19/20 | **16/22 · 18/22** | **rank 1**（score 16.16） |
| batch（1,428） | before | 17/20 · 19/20 | 15/22 · 17/22（红） | rank 5（英文 3） |
| batch（1,428） | after | 17/20 · 19/20 | **16/22 · 18/22**（绿） | **rank 1**（score 16.15） |

修复后 `zh-15` 的分差：

- 英文排序：`n8n` **16.16 / 16.15**（命中 node、js、econnreset、connection、reset、nodejs）> `git-push` 12.40 > `websocket-onerror…` 11.88 / 11.90 > `postgresql` 11.55 / 11.59。
- 融合排序（main / batch 相同）：1 `n8n`（RRF 1/61，userScore 胜出）、2 `restricted-windows-sandbox…`（CJK #1）、3 `git-push…`（英文 #2）、4 `services-txt…`（CJK #2）、5 `websocket-onerror…`。与第 4 名有明确层级/分差，且 batch 上不再随 `reset` df 漂移翻面。
- 逐条对比 42 条基线（EN 20 + CJK 22）在 main 和 batch 两个语料上的前后结果：只有 `zh-15 Node.js 连接被重置` 的名次/结果集合变化（main 3→1、batch 5→1）；其余 EN/CJK 行零退化。

其他检查：

```
python3 scripts/expand_query.py --check
python3 -m pytest tests/test_query_aliases.py tests/test_query_alias_wiring.py tests/test_ranking_snapshot.py -q
node --test workers/query-alias-expansion.test.mjs workers/search-cjk-index-channel.test.mjs \
  workers/search-cjk-recall.test.mjs workers/search-cjk-fusion.test.mjs workers/cjk-fusion.test.mjs \
  workers/search-dual-floor-messages.test.mjs workers/relevance-floor-calibration.test.mjs \
  workers/search-floor-real-corpus.test.mjs workers/search-floor-term-space.test.mjs
```

均通过（67 个 Node 测试 + 57 个 Python 测试；snapshot 6 个测试通过）。

## 剩余风险

- 这是词法覆盖修复，不是对所有 CJK 症状的万能解：如果查询完全不含可映射的中文错误短语（例如「飞书机器人收不到消息」这种症状→机制差距），仍会停留在原基线 miss 列表里，floor 只有 18 的紧度没有改变。
- `node.js` → `nodejs` 是 one-way；未做 `bm25Tokenize` 级含点号归一化，因为那会改索引文本、需要 bump `INDEX_TEXT_VERSION` 并重建，超出本次最小修复范围。
- 本地 Windows 生成 ranking snapshot 会有 ~6e-6 平台差异，必须继续按仓库规则在 WSL/Linux 里重生成。
