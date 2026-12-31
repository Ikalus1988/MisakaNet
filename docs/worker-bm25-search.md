# Worker BM25 Search

How the MisakaNet Worker ranks search results today — for both MCP `misakanet_search` and HTTP
`GET /api/lessons?q=...` — and where the index lives.

## Overview

The single production ranking path is the Worker's own BM25 scorer (`searchLessonsBM25`), with a
naive token matcher (`searchLessons`) as the fallback when no index is available:

- **Two lexical channels**:
  - English/alphanumeric tokens (`bm25Tokenize`), with stopwords and hyphen-joined compounds;
  - CJK character bigrams (`cjkBigrams`) in their own channel (`index.cjk`), never mixed into
    `index.terms`, with their own IDF and document lengths.
- **BM25 parameters**: `k1 = 1.5`, `b = 0.5`. The index records `k1`/`b`; a parameter change is a
  freshness-gate trigger and forces a rebuild.
- **Query alias expansion** (`scoringQueryFor`, table from `data/query-aliases.json`, revision
  `QUERY_ALIAS_VERSION = 2`): expands the query before scoring; `MISAKANET_QUERY_ALIASES=0` turns
  it off. Expansion changes the query only — it does not bump `INDEX_TEXT_VERSION`.
- **Relevance floor** (`relevanceFloor`, `RELEVANCE_MIN_COVERAGE = 0.55`): a hit must have at least
  `max(1, min(2, pairable))` matched floor terms, at least one informative term whose document
  frequency is ≤ 30% of `max(docCount, 20)`, and IDF-weighted coverage ≥ 0.55 of the user's typed
  terms. A clean miss returns `no_match` rather than the least-bad unrelated lesson.
- **Channel fusion**: when a query matches both channels, the English ranking and CJK bigram ranking
  are fused with Reciprocal Rank Fusion (`k = 60`).
- **Status handling**: `superseded` lessons are ranked below live ones (`liveBeforeSuperseded`), and
  `?status=`/`statusFilter` narrows the candidate pool before the top-N slice.
- **Progressive enrichment**: BM25 hits are projected from the index and then re-attached to their
  loaded lesson records (`enrichSearchHits`) so callers get `problem`/`fix`/`tags`/`evidence_level`
  without a second lookup. Answered questions from D1 are appended as `type: "faq"` hits on the MCP
  path when their text matches.
- **Vector fallback and CJK fusion stay bounded to live rows**: when BM25 returns nothing, the
  Vectorize semantic fallback (`semanticFallbackHits`) runs; for CJK queries the vector list is
  fused with the lexical ranking by `rrfFuse`. Both paths enrich hits with
  `enrichSearchHits(..., { dropMissing: true })`, so a Vectorize id whose lesson row was deleted
  is dropped instead of being served as an empty shell — the same contract as the on-mode
  term-postings top-k read. If every semantic-fallback candidate was deleted, the result is an
  honest `no_match`; fusion simply keeps the lexical answer. `source` and the servedBy backend
  note only switch to `semantic` / `worker-bm25+semantic` / `worker-bm25+cjk-fuse` when enriched
  rows actually survived, so an all-deleted vector arm cannot pollute lexical attribution.
- **Kind before top** (local stdio #6808 alignment): MCP `kind` filtering runs before the caller's
  `top` slice. When `kind !== "all"`, backends are asked for `SEARCH_KIND_OVERFETCH` (3x)
  candidates, capped at `SEARCH_CANDIDATE_MAX` (120 ids, three 40-id top-k enrichment batches);
  the filtered list is then sliced to `top`. `kind=all` keeps the exact `top` read budget. FAQ
  hits are matched before the filter/slice and are subject to the same kind filter.

`GET /api/lessons?q=` uses the same matchers (`worker-bm25`, or `worker-search` when the index is
unavailable). The old `lessons_fts` / `d1-fts5` path and `buildFtsMatch` were deleted in #2121.
HTTP rows keep the old compat fields (`description`, `rank`) and now also carry `problem`, `fix`,
`root_cause`, `evidence_level`, and — when `evidence_level` is present — the hosted
`evidence_label` + `auto_apply` guardrail from #6768 (labels E0–E4; only E2/E3/E4 allow
`auto_apply: true`; rows without an evidence level keep their legacy shape).

## Index Build and Publish

**The Worker builds and refreshes the index itself.** The historical
`scripts/build_worker_index.py` + `POST /api/search-index` sync flow is still available as a manual
endpoint, but no workflow runs it and it is not how production is populated.

- `refreshSearchIndex(env)` runs from the Worker cron (`workers/wrangler.toml`: `*/15 * * * *` plus
  the daily entry). It rebuilds when the stored index is missing or:
  - older than `BM25_INDEX_MAX_AGE_MS` (20 hours),
  - `docCount` no longer matches the corpus,
  - `textMode` changed (`rich` vs `lean`),
  - `textVersion` changed (current `INDEX_TEXT_VERSION = 5`),
  - `k1`/`b` differ from the current constants, or
  - D1's `MAX(synced_at)` (`syncStamp`) moved.
- A *fresh* tick does not rebuild the main index, but when `MISAKANET_TERM_POSTINGS` is not `off`
  it still backfills the term-postings sidecar if its meta is missing or stale.
- Source data comes from D1 (`loadLessonsFresh`, rich projection with lesson bodies). A snapshot
  fallback is accepted only when it carries body text (`detectTextMode === "rich"`), because an
  index built from summaries alone loses body-only queries. `indexShapeProblem` refuses to publish
  such a build and records the reason in the health row instead.
- Searchable text per lesson comes from `lessonIndexText`: title/name, `indexText`, description,
  summary, problem, root_cause, solution, preview, tags, and domain, capped at 6,000 characters.

### Index shape

```json
{
  "version": 1,
  "built_at": "2026-12-18T00:00:00Z",
  "docCount": 1317,
  "avgDocLen": 96.1,
  "k1": 1.5,
  "b": 0.5,
  "textMode": "rich",
  "textVersion": 5,
  "syncStamp": "2026-12-18 00:03:21",
  "terms": {
    "docker": { "df": 45, "idf": 2.1234, "docs": [{ "doc": 0, "tf": 3, "len": 15 }] }
  },
  "docs": [{ "id": "...", "title": "...", "domain": "devops", "path": "...", "len": 15 }],
  "cjk": {
    "version": 1,
    "docCount": 1317,
    "avgDocLen": 48.2,
    "docLen": [0],
    "terms": {
      "代理": { "df": 12, "idf": 1.2345, "docs": [{ "doc": 3, "tf": 1, "len": 48 }] }
    }
  }
}
```

BM25 scoring uses `idf = ln((N − df + 0.5) / (df + 0.5) + 1)`, rounded to 4 decimals.

## Storage and Sharding

- Writes go through `storePut` (**D1-first** into `kv_store`, KV only as fallback), not KV alone.
  Both the index and the term-postings meta/health use `BM25_INDEX_TTL_SECONDS` (30-day storage
  expiry); freshness is decided separately by `BM25_INDEX_MAX_AGE_MS` (20 hours) on the cron.
- The stored JSON is compressed with `gzip+base64` when that is smaller than plain JSON, wrapped as
  `{ "__indexEncoding": "gzip+base64", "payload": "..." }`. Legacy plain rows still decode.
- **Single row vs sharded**:
  - encoded payload ≤ `INDEX_SINGLE_ROW_BYTES` (1.9 MB) → one row at `worker_search_index`;
  - larger payload → split at UTF-8 byte boundaries into ≤ `INDEX_CHUNK_BYTES` (1.5 MB) chunks at
    `worker_search_index:chunk:<generation>:<i>`, written first, then a manifest written last at
    `worker_search_index` (`{ sharded, gen, chunks, bytes, ... }`). Old-generation chunks are pruned
    only after the new manifest lands; a missing chunk is a logged miss, never a half index.
- D1's documented row cap is 2,000,000 bytes. Status, `storedBytes`, `chunks` and whether the
  payload crossed the cap are reported by `GET /api/search-index`.
- The last refresh outcome is recorded in its own row, `worker_search_index_health`, on every
  attempt (published, fresh, refused, failed, crashed), so a failed index write cannot hide its own
  diagnosis.

## Term-Level Postings (experimental, default OFF)

`#6768` adds a D1-backed term-postings path controlled by `MISAKANET_TERM_POSTINGS`:

- **Default is `off`** (`off`/`0`/`false`/`no`/empty). `shadow` and `on` are opt-in deployment
  settings; this repository does not claim production has either enabled. Enabling requires the
  `term_postings_buckets` migration (`workers/d1/2026-12-17_term_postings_buckets.sql`) to be
  applied and the variable set on the Worker.
- **Storage**: table `term_postings_buckets`, 8 logical hash buckets (FNV-1a over
  `channel:term`), compact payloads (`[idf, docs/tf]` for `en`; `[idf, docIds]` for `cjk`).
  Double-buffered without a schema change: logical bucket `b` in slot `s` is stored at physical
  bucket `s * TERM_POSTINGS_SLOT_STRIDE + b`, where `TERM_POSTINGS_SLOT_STRIDE = 1024` (slot 0 uses
  rows 0–1023, slot 1 uses 1024–2047). The fixed stride keeps the slots disjoint when the logical
  bucket count grows (8 → 16/32); legacy metadata without `slotStride` falls back to
  `meta.bucketCount` (the old `s * bucketCount + b` layout) so old rows stay readable and migrate on
  the next publish without overwriting rows still referenced by the old meta. The inactive slot is
  written in a D1 batch and only then is `worker_term_postings_meta` switched to it. Meta carries the
  gzip+base64 doc block (`ids`, `domains`, domain indices, `enLens`, `cjkLens`, optional `statuses`).
  Readers verify `sync_stamp` and `version`; a missing/stale bucket rejects the whole view rather
  than assembling a half-set with shifted doc indices.
- **`shadow` mode**: computes the legacy BM25 result and the term-postings result, returns the
  legacy result, and compares top-5 parity. Per-isolate counters (`comparisons`, `parityMismatches`,
  `unavailable`, `lastParity`, `maxBytes`, `maxBuckets`, `lastAt`) are exposed under
  `termPostings.shadowSummary` on `GET /api/search-index`; `unavailable` is counted explicitly so an
  unavailable path cannot read as zero mismatches.
- **`on` mode**: the successful path loads only the query's buckets plus a bounded top-k D1
  enrichment read, instead of the full corpus/BM25 index. If the sidecar is unavailable, the
  top-k read fails, or the view is stale, it falls back to the legacy path.
- **Health and telemetry**: dual-write snapshots are stored at `worker_term_postings_health`
  (`lastDualWrite`); `GET /api/search-index` reports `termPostings`:
  `{ mode, buckets, syncStamp, lastDualWrite, shadowSummary }` (`syncStamp: null`, `buckets: 0`
  when meta was never written). Completed MCP searches append `termPostingsBytes`,
  `termPostingsBuckets`, and `top5Parity` as Analytics Engine doubles `double8..10`.
- **Offline core and benchmark**: `workers/lib/term-postings.js` implements packing/unpacking and an
  in-memory store; `scripts/benchmarks/bench_term_postings.mjs` is an offline synthetic benchmark
  (`evidence_source: "offline-synthetic-mock"`), not a measurement of production D1 or Worker
  memory/latency.

## API Endpoints

### `GET /api/lessons?q=...` (and `/api/lessons.json`)

Ranked search over the lesson index with optional `domain`, `status`, `tag`, `id`, `limit`
(clamped 1–50, default 20).

- Response rows include `id`, `title`, `domain`, `status`, `path`, `tags`, `description`, `problem`,
  `fix`, `root_cause`, `evidence_level`, `updated`, `created`, `score`, `rank`, plus
  `evidence_label`/`auto_apply` when `evidence_level` is present.
- `source`: `"worker-bm25"` or `"worker-search"`; `no_match: true` + hint when nothing matched;
  `source: "timeout"` or `"unavailable"` with a hint when the corpus cannot be read.
- Responses for `?q=` are cached at the edge for `LESSONS_CACHE_CONTROL`; errors/hints are not
  cached.

### `POST /api/search-index`

Manual index sync endpoint (kept for tooling; not used by production cron). Requires
`X-Sync-Token` matching `SYNC_TOKEN`; validates `{ version, terms, docs }` and publishes through
`writeStoredIndex` with a 7-day TTL. Response:
`{ success, docCount, termCount, storedBytes, sharded, chunks, overRowLimit }`.

### `GET /api/search-index`

Current index statistics, no auth. Key fields:

- `available`, `docCount`, `termCount`, `avgDocLen`, `builtAt`, `textMode`, `textVersion`,
  `expectedTextVersion`, `textVersionCurrent`, `cjkChannel`, `syncStamp`;
- `stale` (older than 20h or unreadable `built_at`);
- `liveCorpusCount`, `behindBy` (live D1 lesson count minus published `docCount`);
- `servedBy` (today's `{ bm25, fallback }` counters), `lastRefresh` (the health row);
- storage report: `storedBytes`, `overRowLimit`, `sharded`, `chunks`, optional `reason`;
- `termPostings` (see above), plus `corpusHint`/`channelHint`.

## Monitoring

The Worker logs the search backend (`BM25 search` / `Fallback search` / `term postings shadow`) via
`debugLog`, and increments `servedBy` counters (`bm25` vs `fallback` vs `semantic`). `GET
/api/search-index` is the credential-free health surface: compare `docCount`/`behindBy`, check
`lastRefresh.reason`, `textVersionCurrent`, `cjkChannel`, `sharded`/`overRowLimit`, and
`termPostings` (`mode`, `syncStamp`, `shadowSummary`) rather than guessing from a single field.

## Related Issues

- #1189 (initial BM25 index), #1780 (query alias expansion), #2355 (CJK bigram channel),
  #2386/#2121 (single search implementation), #6768 (term postings + hosted evidence labels),
  #6789/#6798 (term-postings publish/observability), #6776 (index sharding).
