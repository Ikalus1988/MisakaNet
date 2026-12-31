// Local TTL cache + per-signature cooldown.
//
// The cache stores only the SHA-256 of the signature as key and a normalized lesson
// {id,title,gist}. It never stores the raw error text, query, home path, or tokens.

import { createHash } from 'node:crypto';
import { mkdirSync, readFileSync, renameSync, writeFileSync, rmSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';

export const DEFAULT_TTL_MS = 24 * 60 * 60 * 1000;
export const DEFAULT_NEGATIVE_TTL_MS = 10 * 60 * 1000;
export const DEFAULT_COOLDOWN_MS = 60 * 1000;
export const DEFAULT_MAX_ENTRIES = 200;

export function defaultCacheDir(env = process.env, homeDir = homedir()) {
  const override = String(env?.MISAKANET_PI_CACHE_DIR || '').trim();
  if (override) return override;
  const agentDir = String(env?.PI_CODING_AGENT_DIR || '').trim() || join(homeDir, '.pi', 'agent');
  return join(agentDir, 'cache', 'misakanet-pi');
}

export function cacheKeyFor(signature) {
  return createHash('sha256').update(String(signature ?? '')).digest('hex');
}

function sanitizeLesson(lesson) {
  if (!lesson || typeof lesson !== 'object') return null;
  const id = typeof lesson.id === 'string' ? lesson.id.slice(0, 200) : '';
  const title = typeof lesson.title === 'string' ? lesson.title.slice(0, 300) : '';
  const gist = typeof lesson.gist === 'string' ? lesson.gist.slice(0, 500) : '';
  const path = typeof lesson.path === 'string' ? lesson.path.slice(0, 300) : '';
  if (!id || !title) return null;
  return path ? { id, title, gist, path } : { id, title, gist };
}

function loadEntries(file) {
  try {
    const parsed = JSON.parse(readFileSync(file, 'utf8'));
    if (!parsed || typeof parsed !== 'object' || parsed.version !== 1) return {};
    if (!parsed.entries || typeof parsed.entries !== 'object' || Array.isArray(parsed.entries)) return {};
    const entries = {};
    for (const [key, entry] of Object.entries(parsed.entries)) {
      if (!/^[a-f0-9]{64}$/.test(key) || !entry || typeof entry !== 'object') continue;
      if (typeof entry.lastAttemptAt !== 'number') continue;
      entries[key] = entry;
    }
    return entries;
  } catch {
    return {};
  }
}

function writeEntries(file, entries) {
  const payload = JSON.stringify({ version: 1, entries });
  try {
    mkdirSync(dirname(file), { recursive: true });
    const temp = `${file}.${process.pid}.tmp`;
    writeFileSync(temp, payload, { encoding: 'utf8', mode: 0o600 });
    try {
      renameSync(temp, file);
    } catch {
      writeFileSync(file, payload, { encoding: 'utf8', mode: 0o600 });
      try { rmSync(temp, { force: true }); } catch { /* best effort */ }
    }
    return true;
  } catch {
    return false;
  }
}

export function createCache(options = {}) {
  const dir = options.dir || defaultCacheDir(options.env || process.env, options.homeDir || homedir());
  const file = join(dir, 'cache.json');
  const now = typeof options.now === 'function' ? options.now : () => Date.now();
  const ttlMs = Number.isFinite(options.ttlMs) ? options.ttlMs : DEFAULT_TTL_MS;
  const negativeTtlMs = Number.isFinite(options.negativeTtlMs) ? options.negativeTtlMs : DEFAULT_NEGATIVE_TTL_MS;
  const cooldownMs = Number.isFinite(options.cooldownMs) ? options.cooldownMs : DEFAULT_COOLDOWN_MS;
  const maxEntries = Number.isInteger(options.maxEntries) && options.maxEntries > 0 ? options.maxEntries : DEFAULT_MAX_ENTRIES;

  let entries = null;
  let dirty = false;

  function ensureLoaded() {
    if (entries === null) entries = loadEntries(file);
    return entries;
  }

  function persist() {
    if (!dirty || entries === null) return;
    if (writeEntries(file, entries)) dirty = false;
  }

  function pruneIfNeeded() {
    const keys = Object.keys(entries);
    if (keys.length <= maxEntries) return;
    keys
      .sort((a, b) => (entries[a].lastAttemptAt || 0) - (entries[b].lastAttemptAt || 0))
      .slice(0, keys.length - maxEntries)
      .forEach((key) => { delete entries[key]; });
  }

  function lookup(signatureOrKey, providedNow) {
    const map = ensureLoaded();
    const key = signatureOrKey.length === 64 && /^[a-f0-9]+$/.test(signatureOrKey)
      ? signatureOrKey
      : cacheKeyFor(signatureOrKey);
    const current = Number.isFinite(providedNow) ? providedNow : now();
    const entry = map[key];
    if (!entry) return { state: 'miss', key };

    if (typeof entry.expiresAt === 'number' && entry.expiresAt > current && 'lesson' in entry) {
      return { state: 'hit', key, lesson: entry.lesson ?? null };
    }
    if (typeof entry.cooldownUntil === 'number' && entry.cooldownUntil > current) {
      return { state: 'cooldown', key };
    }
    return { state: 'miss', key };
  }

  // Mark that a lookup was attempted without turning it into a cached hit/miss result.
  // This is what stops a repeatedly failing command from hitting the network each turn.
  function recordAttempt(signatureOrKey, providedNow) {
    const map = ensureLoaded();
    const key = signatureOrKey.length === 64 && /^[a-f0-9]+$/.test(signatureOrKey)
      ? signatureOrKey
      : cacheKeyFor(signatureOrKey);
    const current = Number.isFinite(providedNow) ? providedNow : now();
    const previous = map[key] || {};
    map[key] = {
      ...previous,
      lastAttemptAt: current,
      cooldownUntil: current + cooldownMs,
    };
    dirty = true;
    pruneIfNeeded();
    persist();
    return key;
  }

  function storeHit(signatureOrKey, lesson, providedNow) {
    const normalized = sanitizeLesson(lesson);
    if (!normalized) return false;
    const map = ensureLoaded();
    const key = signatureOrKey.length === 64 && /^[a-f0-9]+$/.test(signatureOrKey)
      ? signatureOrKey
      : cacheKeyFor(signatureOrKey);
    const current = Number.isFinite(providedNow) ? providedNow : now();
    map[key] = {
      lesson: normalized,
      fetchedAt: current,
      expiresAt: current + ttlMs,
      lastAttemptAt: current,
      cooldownUntil: current + cooldownMs,
    };
    dirty = true;
    pruneIfNeeded();
    persist();
    return true;
  }

  function storeMiss(signatureOrKey, providedNow) {
    const map = ensureLoaded();
    const key = signatureOrKey.length === 64 && /^[a-f0-9]+$/.test(signatureOrKey)
      ? signatureOrKey
      : cacheKeyFor(signatureOrKey);
    const current = Number.isFinite(providedNow) ? providedNow : now();
    map[key] = {
      lesson: null,
      fetchedAt: current,
      expiresAt: current + negativeTtlMs,
      lastAttemptAt: current,
      cooldownUntil: current + cooldownMs,
    };
    dirty = true;
    pruneIfNeeded();
    persist();
    return true;
  }

  return {
    dir,
    file,
    keyFor: cacheKeyFor,
    lookup,
    recordAttempt,
    storeHit,
    storeMiss,
    persist,
    // Exposed for tests/diagnostics; never written unless persist() is called.
    snapshot: () => ({ ...ensureLoaded() }),
  };
}
