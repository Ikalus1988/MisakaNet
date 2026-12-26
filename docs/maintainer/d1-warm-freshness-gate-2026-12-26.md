# D1 语料预热的「新鲜度闸门」（2026-12-26）

> 目标：15 分钟 cron 的 `warmCorpusCache(env, { loadFresh })` 以前**每 tick 无条件**触发一次
> full rich `lessons` SELECT，并重写约 4.38 MB 的 KV 语料（`corpus:v1`）。语料没变时，这两件事
> 都不改变任何读者看到的东西。本次加一个新鲜度闸门：没变化就既不重读 D1、也不重写 KV。
>
> 变更范围：`workers/register-proxy-sw.js`（`storeKvCorpus`、`warmCorpusCache`、新增常量与
> metadata key）+ `workers/corpus-kv-cache.test.mjs`。`readKvCorpus` 未改。

## 阈值

```js
const CORPUS_KV_WARM_MIN_INTERVAL_MS = 1800000; // 30 分钟，必须 < CORPUS_KV_TTL_SECONDS * 1000
```

**必须小于 `CORPUS_KV_TTL_SECONDS * 1000 = 3_600_000`（即 1 小时）。** KV 语料写入时的
`expirationTtl` 是 `CORPUS_KV_TTL_SECONDS + 30`，读取端 `readKvCorpus` 只接受比
`CORPUS_KV_MAX_AGE_MS` 更新的值。如果闸门窗口 ≥ TTL，就会出现：上一次 warm 写下的 key 在
下一次 warm 之前就过期了，读者读到 `key not found` —— 正是 2026-11-25 修掉的旧 300 s 回归的
翻版。30 分钟留了一小时窗口一半以上的余量，不会踩到。

新鲜度上 30 分钟也安全：`lessons.synced_at` 是「一次 sync 写全表」的单一值（一天最多动一次），
所以 30 分钟的 warm 窗口永远不会比每日 sync 更旧。

## metadata key

```js
const CORPUS_KV_META_KEY = "corpus:v1:meta"; // { ts, sync_stamp }
```

- `storeKvCorpus(env, rows, meta?)` 在**语料写入成功后**追加写一次 meta；`meta` 可选，只有 warm
  路径传入 `{ sync_stamp }`。请求路径（`loadLessons` → `storeKvCorpus(env, rows)`）不传 meta，
  因此只写语料、不写 meta —— 一条没有 stamp 的 meta 永远匹配不了闸门，写了也没用。
- `ts` 与语料 payload 的 `ts` 同源（同一次写入），`sync_stamp` 是这次读取时的 `MAX(synced_at)`。

## 闸门逻辑与不变量

`warmCorpusCache` 在**加载 rows 之前**判断：

1. 若 `hasDurableStore(env)` 为真，用 `fetchD1SyncStamp(env)` 取当前 `MAX(synced_at)`
   （一次走覆盖索引的单行查询，**不是**语料读）。
2. 读 `CORPUS_KV_META_KEY` 的 `{ ts, sync_stamp }`。
3. 若 `meta.ts` 是有限数、`Date.now() - meta.ts < CORPUS_KV_WARM_MIN_INTERVAL_MS`、
   且 `meta.sync_stamp === 当前 sync_stamp` ⇒ **直接 `return false`**：不读 D1 语料、不写 KV。

不变量：

- **拿不到 sync stamp（空串）或读 KV 抛异常 ⇒ 退回原行为**：照常 warm。降级方向永远是「多加热
  一次」，而不是「漏刷新」。
- 函数返回值语义不变：真正 warm 了 → `true`；no-op / 失败 → `false`。
- `sharedFreshLessons` / `createSharedFreshLessons` 的「一 tick 内两个 job 共享一次读取」不变。
  闸门命中时 warm 不调用共享 loader，于是 `refreshSearchIndex` 里既有的 `storedIndexLooksFresh`
  可以让整个 tick **零 rich SELECT**。
- `readKvCorpus`（读 `corpus:v1` 的 `ts`/`rows`）保持原样不动。

## 回退

- 若闸门逻辑异常（例如 `fetchD1SyncStamp` 或 `kv.get` 抛错），已 catch 并退回无条件 warm，
  只是多一次读/写，不会让语料或索引变旧。
- 若发现阈值不合适：调 `CORPUS_KV_WARM_MIN_INTERVAL_MS` 即可，**硬约束是它必须
  小于 `CORPUS_KV_TTL_SECONDS * 1000`**。完全关掉闸门可把该常量设成 `0`（则永远不满足
  `< 0`，退回每 tick 必 warm 的旧行为）。

## 测试

`workers/corpus-kv-cache.test.mjs` 新增用例：

- 第二次 warm：KV 里已有新鲜 meta（`ts=now`、`sync_stamp` 相同）⇒ 返回 `false`、**零 full rich
  SELECT、零 KV put**；
- meta 的 `sync_stamp` 变了，或 `ts` 过期 ⇒ 照常 warm（`true`，一次 rich SELECT、一次
  `corpus:v1` put、并刷新 meta）；
- 真实 warm 后写下带活 stamp 的 meta，紧接着的下一次 warm 即为 no-op；
- 无 KV / 无 D1 时仍分别 `false`（保留既有行为）。

跑法：

```bash
node --test workers/corpus-kv-cache.test.mjs workers/cron-corpus-read-dedupe.test.mjs
```
