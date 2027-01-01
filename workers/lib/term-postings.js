// Term postings offline core for #6768. Switch MISAKANET_TERM_POSTINGS defaults OFF.
export const TERM_POSTINGS_VERSION = 1;
export const TERM_POSTINGS_BUCKET_COUNT = 8;
// Physical bucket stride per slot. The slot formula used to be `slot * bucketCount + bucket`,
// which threatens the active slot as soon as the logical bucket count grows (slot 1 at 8 buckets
// owns rows 8..15; expanding to 16 buckets makes slot 0 write rows 0..15 and overwrite it). A fixed
// stride keeps two slots disjoint regardless of bucketCount. Old metadata without `slotStride`
// falls back to `meta.bucketCount` so existing rows remain readable.
export const TERM_POSTINGS_SLOT_STRIDE = 1024;

export function termPostingsSlotStride(meta, fallback = TERM_POSTINGS_BUCKET_COUNT) {
  const stride = Number(meta && meta.slotStride);
  if (Number.isInteger(stride) && stride > 0) return stride;
  const legacy = Number(meta && meta.bucketCount);
  if (Number.isInteger(legacy) && legacy > 0) return legacy;
  const supplied = Number(fallback);
  return Number.isInteger(supplied) && supplied > 0 ? supplied : TERM_POSTINGS_SLOT_STRIDE;
}
export const TERM_POSTINGS_META_KEY = "worker_term_postings_meta";
export const TERM_POSTINGS_HEALTH_KEY = "worker_term_postings_health";
export const TERM_POSTINGS_TABLE = "term_postings_buckets";
export const TERM_POSTINGS_FLAG = "MISAKANET_TERM_POSTINGS";
const OFF_VALUES = new Set(["0", "false", "off", "no", ""]);

export function termPostingsMode(env) {
  const raw = env && env[TERM_POSTINGS_FLAG];
  if (raw === undefined || raw === null) return "off";
  const value = String(raw).trim().toLowerCase();
  if (value === "shadow") return "shadow";
  return OFF_VALUES.has(value) ? "off" : "on";
}

export function termPostingsEnabled(env) {
  return termPostingsMode(env) !== "off";
}

export function utf8Bytes(text) {
  return new TextEncoder().encode(String(text)).length;
}

export function termPostingsBucket(channel, term, bucketCount = TERM_POSTINGS_BUCKET_COUNT) {
  const input = `${channel}:${term}`;
  let hash = 2166136261 >>> 0;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) % Math.max(1, bucketCount | 0);
}

function base64Encode(bytes) {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  }
  return btoa(binary);
}

function base64Decode(text) {
  const binary = atob(String(text || ""));
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

async function gzipBlock(text) {
  if (typeof CompressionStream !== "function" || typeof btoa !== "function") {
    return { encoding: "plain", payload: text };
  }
  try {
    const bytes = new Uint8Array(await new Response(
      new Blob([text]).stream().pipeThrough(new CompressionStream("gzip")),
    ).arrayBuffer());
    return { encoding: "gzip+base64", payload: base64Encode(bytes) };
  } catch {
    return { encoding: "plain", payload: text };
  }
}

async function gunzipBlock(block) {
  if (!block || typeof block !== "object") return "";
  if (block.encoding !== "gzip+base64") return String(block.payload || "");
  const bytes = base64Decode(block.payload);
  return await new Response(
    new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip")),
  ).text();
}

export function compactTermPayload(channel, entry) {
  if (channel === "en") {
    const flat = [];
    for (const posting of entry.docs || []) flat.push(posting.doc, posting.tf);
    return [entry.idf, flat];
  }
  return [entry.idf, (entry.docs || []).map((posting) => posting.doc)];
}

export function decodeTermPosting(channel, payload, enLens = [], cjkLens = []) {
  const parsed = typeof payload === "string" ? JSON.parse(payload) : payload;
  if (!Array.isArray(parsed)) throw new Error("bad term posting payload");
  const idf = parsed[0];
  if (typeof idf !== "number" || !Number.isFinite(idf)) {
    throw new Error(`bad term posting idf: ${String(idf)}`);
  }
  if (channel === "en") {
    if (!Array.isArray(parsed[1])) throw new Error("bad term posting en payload: expected flat array");
    const flat = parsed[1];
    if (flat.length % 2 !== 0) {
      throw new Error(`bad term posting en payload: odd flat length ${flat.length}`);
    }
    const docs = [];
    for (let i = 0; i < flat.length; i += 2) {
      const doc = flat[i];
      const tf = flat[i + 1];
      if (!Number.isInteger(doc) || doc < 0) {
        throw new Error(`bad term posting en doc: ${String(doc)}`);
      }
      if (typeof tf !== "number" || !Number.isFinite(tf) || tf <= 0) {
        throw new Error(`bad term posting en tf: ${String(tf)}`);
      }
      docs.push({ doc, tf, len: enLens[doc] || 0 });
    }
    return { df: docs.length, idf, docs };
  }
  if (!Array.isArray(parsed[1])) throw new Error("bad term posting cjk payload: expected array");
  const ids = parsed[1];
  const docs = ids.map((doc) => {
    if (!Number.isInteger(doc) || doc < 0) {
      throw new Error(`bad term posting cjk doc: ${String(doc)}`);
    }
    return { doc, tf: 1, len: cjkLens[doc] || 0 };
  });
  return { df: docs.length, idf, docs };
}

export function termPostingStorageKey(channel, term) {
  return `${channel}:${term}`;
}

export async function packTermPostings(index, options = {}) {
  const bucketCount = Math.max(1, Number(options.bucketCount) || TERM_POSTINGS_BUCKET_COUNT);
  const slot = Math.max(0, Number(options.slot) || 0);
  const slotStride = Math.max(1, Number(options.slotStride) || TERM_POSTINGS_SLOT_STRIDE);
  if (!index || !index.terms || !index.docs) throw new Error("packTermPostings needs an index");
  const domains = [];
  const domainIndex = new Map();
  for (const doc of index.docs) {
    const domain = doc.domain || "";
    if (!domainIndex.has(domain)) { domainIndex.set(domain, domains.length); domains.push(domain); }
  }
  // Status is needed by the on-mode ranker (superseded demotion) without loading the
  // whole lesson corpus. It is tiny, gzip-compressed with the rest of the doc block.
  let statuses = index.docs.map((doc) => String(doc.status || ""));
  if (options.statuses instanceof Map) {
    statuses = index.docs.map((doc) => String(options.statuses.get(String(doc.id || "")) || ""));
  } else if (Array.isArray(options.statuses)) {
    statuses = index.docs.map((_, i) => String(options.statuses[i] == null ? "" : options.statuses[i]));
  }
  const docBlock = JSON.stringify({
    ids: index.docs.map((doc) => doc.id || ""),
    domains,
    domainIdx: index.docs.map((doc) => domainIndex.get(doc.domain || "")),
    enLens: index.docs.map((doc) => Number(doc.len) || 0),
    cjkLens: ((index.cjk && index.cjk.docLen) || []).map((n) => Number(n) || 0),
    ...(statuses.some(Boolean) ? { statuses } : {}),
  });
  const encodedDocs = await gzipBlock(docBlock);
  const meta = {
    version: TERM_POSTINGS_VERSION,
    slot,
    slotStride,
    bucketCount,
    docCount: index.docCount || index.docs.length,
    avgDocLen: index.avgDocLen || 0,
    k1: index.k1,
    b: index.b,
    textVersion: index.textVersion,
    built_at: index.built_at,
    textMode: index.textMode,
    syncStamp: options.syncStamp !== undefined ? options.syncStamp : index.syncStamp,
    cjk: {
      version: index.cjk && index.cjk.version,
      docCount: index.cjk && index.cjk.docCount,
      avgDocLen: index.cjk && index.cjk.avgDocLen,
    },
    docs: encodedDocs,
  };
  const metaText = JSON.stringify(meta);
  const maps = Array.from({ length: bucketCount }, () => Object.create(null));
  let postingCount = 0;
  for (const [term, entry] of Object.entries(index.terms)) {
    const bucket = termPostingsBucket("en", term, bucketCount);
    maps[bucket][termPostingStorageKey("en", term)] = compactTermPayload("en", entry);
    postingCount += 1;
  }
  const cjkTerms = (index.cjk && index.cjk.terms) || {};
  for (const [term, entry] of Object.entries(cjkTerms)) {
    const bucket = termPostingsBucket("cjk", term, bucketCount);
    maps[bucket][termPostingStorageKey("cjk", term)] = compactTermPayload("cjk", entry);
    postingCount += 1;
  }
  const buckets = maps.map((map, bucket) => {
    const text = JSON.stringify(map);
    return { bucket, entries: Object.keys(map).length, text, bytes: utf8Bytes(text) };
  });
  return {
    version: TERM_POSTINGS_VERSION,
    slot,
    slotStride,
    bucketCount,
    metaText,
    metaBytes: utf8Bytes(metaText),
    buckets,
    postingCount,
    totalBytes: utf8Bytes(metaText) + buckets.reduce((sum, b) => sum + b.bytes, 0),
  };
}

export async function unpackTermPostingsMeta(metaText) {
  const raw = typeof metaText === "string" ? JSON.parse(metaText) : metaText;
  if (!raw || typeof raw !== "object") throw new Error("bad term postings meta");
  const blockText = await gunzipBlock(raw.docs);
  const block = JSON.parse(blockText);
  return {
    version: raw.version,
    slot: Number.isInteger(raw.slot) && raw.slot >= 0 ? raw.slot : 0,
    slotStride: termPostingsSlotStride(raw),
    bucketCount: raw.bucketCount || TERM_POSTINGS_BUCKET_COUNT,
    docCount: raw.docCount || 0,
    avgDocLen: raw.avgDocLen || 0,
    k1: raw.k1,
    b: raw.b,
    textVersion: raw.textVersion,
    built_at: raw.built_at,
    textMode: raw.textMode,
    syncStamp: raw.syncStamp,
    cjk: raw.cjk || {},
    docs: {
      ids: block.ids || [],
      domains: block.domains || [],
      domainIdx: block.domainIdx || [],
      enLens: block.enLens || [],
      cjkLens: block.cjkLens || [],
      statuses: block.statuses || [],
    },
  };
}

export function assembleTermPostingsIndex(meta, rows) {
  const terms = Object.create(null);
  const cjkTerms = Object.create(null);
  for (const row of rows || []) {
    if (!row || !row.term) continue;
    if (row.channel === "en") {
      terms[row.term] = decodeTermPosting("en", row.payload, meta.docs.enLens, []);
    } else if (row.channel === "cjk") {
      cjkTerms[row.term] = decodeTermPosting("cjk", row.payload, [], meta.docs.cjkLens);
    }
  }
  const docs = meta.docs.ids.map((id, i) => ({
    id,
    title: "",
    domain: meta.docs.domains[meta.docs.domainIdx[i]] || "",
    path: "",
    len: meta.docs.enLens[i] || 0,
    status: (meta.docs.statuses && meta.docs.statuses[i]) || "",
  }));
  return {
    version: 1,
    docCount: meta.docCount,
    avgDocLen: meta.avgDocLen,
    k1: meta.k1,
    b: meta.b,
    terms,
    docs,
    cjk: {
      version: (meta.cjk && meta.cjk.version) || 1,
      docCount: meta.cjk && meta.cjk.docCount,
      avgDocLen: meta.cjk && meta.cjk.avgDocLen,
      docLen: meta.docs.cjkLens,
      terms: cjkTerms,
    },
  };
}

export function createTermPostingsStore(packed) {
  const maps = packed.buckets.map((bucket) => {
    try {
      const parsed = JSON.parse(bucket.text);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return Object.create(null);
      const map = Object.create(null);
      for (const [key, value] of Object.entries(parsed)) map[key] = value;
      return map;
    } catch {
      return Object.create(null);
    }
  });
  const bucketBytes = packed.buckets.map((bucket) => (
    typeof bucket.bytes === "number" ? bucket.bytes : utf8Bytes(bucket.text)
  ));
  return {
    bucketCount: packed.bucketCount,
    metaText: packed.metaText,
    async readMeta() {
      return { text: packed.metaText, bytes: utf8Bytes(packed.metaText), rowsRead: 1 };
    },
    async readTerms(enTerms, cjkTerms, bucketCount = packed.bucketCount, _meta = null) {
      const wanted = new Map();
      const add = (channel, term) => {
               const bucket = termPostingsBucket(channel, term, bucketCount);
        const key = termPostingStorageKey(channel, term);
        if (!wanted.has(bucket)) wanted.set(bucket, []);
        wanted.get(bucket).push({ channel, term, key });
      };
      for (const term of enTerms || []) add("en", term);
      for (const term of cjkTerms || []) add("cjk", term);
      const rows = [];
      const bucketsRead = new Set();
      let rowsRead = 0;
      let postingBytes = 0;
      let bucketScanBytes = 0;
      for (const bucket of [...wanted.keys()].sort((a, b) => a - b)) {
        bucketsRead.add(bucket);
        rowsRead += 1;
        // D1's json_extract(payload, ...) still reads the whole bucket row; keep that cost visible.
        bucketScanBytes += bucketBytes[bucket] || 0;
        const map = maps[bucket] || Object.create(null);
        for (const item of wanted.get(bucket)) {
          if (!Object.prototype.hasOwnProperty.call(map, item.key)) continue;
          const payload = JSON.stringify(map[item.key]);
          rows.push({ channel: item.channel, term: item.term, payload, bucket });
          postingBytes += utf8Bytes(payload);
        }
      }
      return {
        rows,
        bucketsRead: bucketsRead.size,
        bucketQueries: wanted.size,
        rowsRead,
        postingBytes,
        bucketScanBytes,
      };
    },
  };
}

export async function loadTermPostingsIndexFromStore(store, enTerms, cjkTerms) {
  const metaRead = await store.readMeta();
  if (!metaRead || !metaRead.text) return null;
  const meta = await unpackTermPostingsMeta(metaRead.text);
  // A payload from another format version cannot be decoded by this reader: fail closed.
  if (Number(meta.version) !== TERM_POSTINGS_VERSION) return null;
  const termRead = await store.readTerms(
    enTerms || [], cjkTerms || [], meta.bucketCount || store.bucketCount, meta,
  );
  // A missing/stale bucket means the meta and buckets are from different generations;
  // reject the whole view rather than assemble a half-set with shifted doc indices.
  if (!termRead) return null;
  const index = assembleTermPostingsIndex(meta, termRead.rows);
  const metaBytes = metaRead.bytes || utf8Bytes(metaRead.text);
  const postingBytes = termRead.postingBytes || 0;
  const bucketScanBytes = termRead.bucketScanBytes || 0;
  return {
    index,
    meta,
    metrics: {
      bytes_search: metaBytes + postingBytes,
      meta_bytes: metaBytes,
      posting_bytes: postingBytes,
      bucket_scan_bytes: bucketScanBytes,
      slot: meta.slot || 0,
      buckets_read: termRead.bucketsRead || 0,
      bucket_queries: termRead.bucketQueries || 0,
      rows_read: (metaRead.rowsRead || 1) + (termRead.rowsRead || 0),
      term_rows: (termRead.rows || []).length,
      term_count: (enTerms || []).length + (cjkTerms || []).length,
    },
  };
}

export function enrichTopKHits(results, records) {
  const byId = new Map();
  const byPath = new Map();
  for (const record of Array.isArray(records) ? records : []) {
    if (!record) continue;
    if (record.id) byId.set(String(record.id), record);
    if (record.path) byPath.set(String(record.path), record);
    if (record.url) byPath.set(String(record.url), record);
  }
  return (results || []).map((hit) => {
    const record = byId.get(String(hit.id || "")) || byPath.get(String(hit.path || ""));
    if (!record) return hit;
    return {
      id: hit.id,
      title: record.title || record.name || "",
      domain: record.domain || "",
      path: record.url || record.path || "",
      score: hit.score,
      ...(typeof hit.rank_score === "number" && Number.isFinite(hit.rank_score)
        ? { rank_score: hit.rank_score } : {}),
    };
  });
}
