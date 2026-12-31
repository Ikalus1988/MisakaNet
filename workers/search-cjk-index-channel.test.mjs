// The CJK side of the index — written, stored, and deliberately not read yet (issue #2355).
//
// WHY THIS FILE EXISTS. `bm25Tokenize` drops CJK entirely (`[^a-z0-9]+` → space), so a Chinese question
// reached the scorer with **zero** terms and returned `[]`, and a Chinese *lesson* contributed no term
// statistics to the index at all. Measured on production MCP (2026-09-27):
//
//   `macOS Chrome headless PDF 写完了但进程不退`  → the right lesson (the Latin half carried it)
//   `wsl2 landlock 文件系统沙箱`                  → an **unrelated** lesson (`chrome-relay-…`), because
//                                                   the two Latin tokens decided the answer
//
// The tokenizer half landed in #2361 (`cjkBigrams()`); this is the index channel that consumes it. Rank
// fusion landed in #2356 (`rankCjkChannel` + `fuseRankings`, tested in `search-cjk-fusion.test.mjs`) and the
// confidently-wrong case stays pinned in #2358 — **nothing in this file changes what a query returns**,
// which was the point: the write side was reviewable and mergeable on its own.
//
// The three risks the design named, and the check for each:
//
//   1. **English dilution.** `avgDocLen` normalises every document's BM25 score (`b = 0.75`), so a
//      bigram stream mixed into the shared text would move every English score even though no English
//      token changed. The channel is a separate map with its own lengths, and the test below proves the
//      English half is byte-identical to a build without the channel.
//   2. **Index growth.** D1 caps a row at 2 MB — the ceiling that froze search on 2026-09-26. The index
//      is published through the same sharding writer as the corpus cache: a payload over 1.9 MB is
//      split into <=1.5 MB rows plus a tiny manifest. The last test measures the real corpus and
//      proves every row stays under the D1 cap while the full CJK channel survives the round trip
//      (the answer to growth is sharding/extra rows, never thinning the channel).
//   3. **A stale build served as if it had the channel.** `INDEX_TEXT_VERSION` 3 → 4, and the index
//      records it, so `refreshSearchIndex`'s `textChanged` rebuilds instead of serving an English-only
//      index to a CJK query.
//
// Run: node --test workers/search-cjk-index-channel.test.mjs
import assert from 'node:assert/strict';
import { cpSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
import test from 'node:test';
import { LIVE_SKIP } from './_live-corpus.mjs';
import {
  BM25_INDEX_KEY,
  D1_ROW_LIMIT_BYTES,
  INDEX_CHUNK_BYTES,
  INDEX_CHUNK_MARK,
  INDEX_SINGLE_ROW_BYTES,
  INDEX_TEXT_VERSION,
  bm25Tokenize,
  buildBM25Index,
  cjkBigrams,
  encodeIndexForStorage,
  matchTokens,
  readStoredIndex,
  utf8Bytes,
  writeStoredIndex,
} from './register-proxy-sw.js';

const WORKER = new URL('./register-proxy-sw.js', import.meta.url);
const SOURCE = readFileSync(WORKER, 'utf8');
const ANCHOR = /function cjkBigrams\(text\) \{/;
assert.ok(ANCHOR.test(SOURCE), 'cjkBigrams() is gone or renamed — the channel is built on it');

// A fixture with one CJK-only lesson, one mixed lesson and one English-only lesson, so "did a bigram
// leak into the English map" and "does the CJK map know which document a query belongs to" are both
// answerable without the real corpus.
const CORPUS = [
  {
    id: "cjk-only-lesson",
    title: "磁盘空间不足怎么清理",
    domain: "ops",
    tags: ["磁盘"],
    description: "写入文件时报 No space left on device，需要清理缓存与临时文件。",
    indexText: "磁盘空间不足怎么清理 写入文件或构建向量库时报 No space left on device ENOSPC。清理缓存目录与临时文件后恢复。",
  },
  {
    id: "mixed-lesson",
    title: "pip install 超时：公司代理导致的 SSL 失败",
    domain: "python",
    tags: ["pip", "proxy"],
    description: "pip install 在公司代理后超时，需要设置 HTTPS_PROXY 并使用内部镜像。",
    indexText: "pip install timeout behind corporate proxy, fix by setting HTTPS_PROXY and an internal mirror. 公司代理导致 pip 安装超时。",
  },
  {
    id: "english-lesson",
    title: "Playwright snap chromium missing libnss3",
    domain: "testing",
    tags: ["playwright"],
    description: "Chromium fails to launch in a sandbox because libnss3 is missing.",
    indexText: "Playwright snap chromium missing libnss3 libnspr4 in a sandbox: install the packages.",
  },
];

const INDEX = buildBM25Index(CORPUS);

function scratchWorkerThatIgnoresCjk() {
  const dir = mkdtempSync(path.join(tmpdir(), 'cjk-channel-'));
  cpSync(new URL('./lib', import.meta.url), path.join(dir, 'lib'), { recursive: true });
  const file = path.join(dir, 'worker-without-cjk.js');
  // A build *as it was before this change*: the real tokenizer is still there (renamed, so nothing
  // calls it) and `cjkBigrams` returns nothing, which is exactly what an empty channel looks like.
  // Renaming rather than replacing the body keeps the patched file valid JavaScript — the first
  // version of this produced `SyntaxError: Unexpected token 'import'` from a half-replaced function.
  const patched = SOURCE
    .replace(ANCHOR, 'function cjkBigramsOriginal(text) {')
    .replace('const CJK_CHAR = new RegExp', 'function cjkBigrams() { return []; }\nconst CJK_CHAR = new RegExp');
  writeFileSync(file, patched);
  return file;
}

test('the channel is a versioned, separate map', () => {
  // `>= 4` because 4 is the version that introduced the channel: a later bump is fine, dropping below
  // 4 would mean the channel silently left the index. The current value is read from the constant —
  // pinning the literal made a correct bump look like a broken test.
  assert.equal(INDEX.textVersion, INDEX_TEXT_VERSION, 'the index must carry the current text version');
  assert.ok(INDEX.textVersion >= 4, 'the CJK channel (#2355) must stay in the indexed text');
  assert.ok(INDEX.cjk, 'the index has no cjk channel at all');
  assert.equal(INDEX.cjk.version, 1);
  assert.equal(INDEX.cjk.docCount, CORPUS.length);
  assert.equal(INDEX.cjk.docLen.length, CORPUS.length, 'one length per document, in document order');
  assert.equal(INDEX.cjk.docLen[2], 0, 'an English-only lesson has no bigrams');
});

test('a CJK-only query reaches the channel', () => {
  // The write-side acceptance: the query has no Latin token at all, so this is the case that used to
  // reach the scorer with zero terms.
  const query = "磁盘空间不足";
  const grams = cjkBigrams(query);
  assert.ok(grams.length > 0, 'the tokenizer produced no bigrams for a CJK-only query');
  const missing = grams.filter((gram) => !INDEX.cjk.terms[gram]);
  assert.deepEqual(missing, [], `these query bigrams are not in the channel: ${missing}`);

  // …and the postings point at the lesson, which is what #2356 will rank on.
  const hit = INDEX.cjk.terms[grams[0]];
  assert.ok(hit.docs.some((entry) => entry.doc === 0),
    `a bigram of the query does not point at the lesson that contains it: ${JSON.stringify(hit)}`);
  assert.equal(hit.df, 1, 'only the one lesson carries this bigram');
});

test('the English index is byte-identical with and without the channel', () => {
  // The acceptance criterion that makes this a channel and not a change: the calibration table must print
  // the same numbers, and the cheapest honest form of that is "the same bytes".
  const english = (index) => JSON.stringify({
    avgDocLen: index.avgDocLen,
    docCount: index.docCount,
    terms: index.terms,
    docs: index.docs,
  });
  return import(pathToFileURL(scratchWorkerThatIgnoresCjk()).href).then((mod) => {
    const without = mod.buildBM25Index(CORPUS);
    assert.equal(english(without), english(INDEX),
      'the CJK channel moved the English posting list or avgDocLen — that is the dilution the design '
      + 'forbids (avgDocLen normalises every BM25 score, b = 0.75)');
    assert.equal(without.cjk.docCount, CORPUS.length);
    assert.deepEqual(Object.keys(without.cjk.terms), [], 'the control build is not actually CJK-free');
  });
});

test('no bigram leaked into the English term map', () => {
  const cjkInTerms = Object.keys(INDEX.terms).filter((term) => /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]/u.test(term));
  assert.deepEqual(cjkInTerms, [], `CJK terms reached index.terms: ${cjkInTerms.slice(0, 5)}`);
  // And the two maps are disjoint by construction: a bigram key must not exist on the English side.
  const overlap = Object.keys(INDEX.cjk.terms).filter((gram) => gram in INDEX.terms);
  assert.deepEqual(overlap, [], `these keys exist in both maps: ${overlap.slice(0, 5)}`);
  // The premise of the channel, stated as a test: the *indexer's* tokenizer erases CJK, so no Chinese
  // term can ever reach `index.terms`. (`matchTokens`, the matcher's tokenizer, does keep whole CJK runs
  // — that asymmetry is why `indexShapeProblem` has to exclude them from its body-only sample; nothing
  // here depends on it.)
  assert.deepEqual(bm25Tokenize("磁盘空间"), [],
    'bm25Tokenize began emitting CJK — the channel is then a duplicate of the English path, not an addition');
  assert.ok(matchTokens("磁盘空间").some((token) => /[\u4e00-\u9fff]/u.test(token)),
    'matchTokens stopped keeping CJK runs — the matcher and the shape guard both assume it does');
});

test('every stored index row stays under the D1 ceiling on the real corpus, with the full CJK channel', { skip: LIVE_SKIP }, async () => {
  // The 2 MB D1 row ceiling is what froze search on 2026-09-26. The encoded index can legitimately be
  // larger than one row now (it was 2,004,410 bytes at 1,473 lessons): what must stay bounded is each
  // row the storage writer publishes, not the total payload. The worker's `writeStoredIndex` splits a
  // payload over 1.9 MB into <=1.5 MB rows plus a small manifest; this test drives that real writer
  // against a row-capped store so a regression to single-row storage fails like D1 would, and proves
  // the read path returns the complete CJK channel unchanged (never a thinned channel).
  const corpus = JSON.parse(readFileSync(new URL('../data/lessons.json', import.meta.url), 'utf8'))
    .map((l) => ({
      id: l.id, title: l.title || '', domain: l.domain || '', tags: l.tags || [], path: l.url || '',
      description: (l.summary || '').slice(0, 400),
      indexText: `${l.summary || ''} ${l.preview || ''}`.slice(0, 6000),
    }));
  const index = buildBM25Index(corpus);
  const plain = JSON.stringify(index);
  const cjkOnly = JSON.stringify({ ...index, cjk: undefined });
  const stored = await encodeIndexForStorage(plain);
  const storedBytes = utf8Bytes(stored);

  const rows = new Map();
  const rejected = [];
  const kv = {
    async get(key, type) {
      if (!rows.has(key)) return null;
      const raw = rows.get(key);
      return type === 'json' ? JSON.parse(raw) : raw;
    },
    async put(key, value) {
      const raw = String(value);
      const bytes = utf8Bytes(raw);
      if (bytes >= D1_ROW_LIMIT_BYTES) {
        rejected.push({ key: String(key), bytes });
        throw new Error(`row too large: ${bytes} >= ${D1_ROW_LIMIT_BYTES}`);
      }
      rows.set(String(key), raw);
      return { success: true };
    },
    async delete(key) { rows.delete(String(key)); },
  };
  const env = { MISAKANET_KV: kv };
  const result = await writeStoredIndex(env, stored);

  const cjkTerms = Object.keys(index.cjk.terms).length;
  console.log(`  corpus ${index.docCount} docs · english terms ${Object.keys(index.terms).length} · `
    + `cjk bigrams ${cjkTerms} · cjk avgDocLen ${index.cjk.avgDocLen}`);
  console.log(`  plainBytes ${plain.length} (without the channel ${cjkOnly.length}) · `
    + `storedBytes ${storedBytes} · sharded ${result.sharded} · chunks ${result.chunks}`);
  assert.ok(cjkTerms > 1000, `only ${cjkTerms} bigrams were indexed — the channel is not carrying the corpus`);
  assert.equal(result.written, true, `the sharded index did not publish: ${JSON.stringify(result)}`);
  assert.equal(result.bytes, storedBytes, 'storedBytes must be the full encoded payload, not a truncated slice');
  assert.deepEqual(rejected, [], `no row may be at or over D1's ${D1_ROW_LIMIT_BYTES}-byte cap`);

  // Every row we wrote — manifest and chunks — is strictly under D1's per-row ceiling.
  const rowSizes = [...rows.entries()].map(([key, raw]) => ({ key, bytes: utf8Bytes(raw) }));
  assert.ok(rowSizes.length >= 1, 'the writer published no rows');
  for (const { key, bytes } of rowSizes) {
    assert.ok(bytes < D1_ROW_LIMIT_BYTES,
      `row ${key} is ${bytes} bytes, at or over D1's ${D1_ROW_LIMIT_BYTES}-byte row ceiling`);
  }

  const manifest = JSON.parse(rows.get(BM25_INDEX_KEY));
  if (storedBytes > INDEX_SINGLE_ROW_BYTES) {
    assert.equal(result.sharded, true, JSON.stringify(result));
    assert.equal(manifest.sharded, true, JSON.stringify(manifest));
    assert.equal(manifest.chunks, result.chunks, JSON.stringify(manifest));
    assert.equal(manifest.bytes, storedBytes, JSON.stringify(manifest));
    assert.ok(result.chunks >= 2, JSON.stringify(result));
    assert.ok(utf8Bytes(rows.get(BM25_INDEX_KEY)) <= INDEX_SINGLE_ROW_BYTES,
      'the shard manifest itself must stay a small row');
    for (let i = 0; i < manifest.chunks; i += 1) {
      const key = `${BM25_INDEX_KEY}${INDEX_CHUNK_MARK}${manifest.gen}:${i}`;
      const bytes = utf8Bytes(rows.get(key));
      assert.ok(bytes <= INDEX_CHUNK_BYTES, `chunk ${key} is ${bytes} bytes, over the ${INDEX_CHUNK_BYTES} chunk budget`);
      assert.ok(bytes < D1_ROW_LIMIT_BYTES, `chunk ${key} is ${bytes} bytes, over the D1 row ceiling`);
    }
  } else {
    assert.equal(result.sharded, false, JSON.stringify(result));
  }

  // Reading through the same store returns the complete index — including the CJK channel byte-for-byte.
  const loaded = await readStoredIndex(env);
  assert.ok(loaded, 'the stored index did not read back');
  assert.equal(loaded.docCount, index.docCount, 'document count changed across storage');
  assert.deepEqual(loaded.cjk, index.cjk,
    'the CJK channel changed across storage — the shard writer/reader must preserve it, not thin it out');
  assert.equal(Object.keys(loaded.cjk.terms).length, cjkTerms);
});
