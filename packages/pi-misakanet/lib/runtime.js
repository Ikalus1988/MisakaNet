// Runtime orchestration for the Pi failure-memory extension.

import { classifyFailure } from './signature.js';
import { sanitizeQuery } from './redact.js';
import { createCache, defaultCacheDir } from './cache.js';
import { createSearchClient, PACKAGE_VERSION, DEFAULT_TIMEOUT_MS } from './client.js';
import { formatLessonInjection, formatCommandResult } from './format.js';
import { contentToText } from './text.js';

const DEFAULT_TIMEOUT_FLOOR_MS = 100;
const DEFAULT_TIMEOUT_CEILING_MS = 4000;
const LESSON_MARKER = '[MisakaNet] 1 failure lesson';

function isDisabledValue(value) {
  const normalized = String(value ?? '').trim().toLowerCase();
  return normalized === '1' || normalized === 'true' || normalized === 'yes';
}

function resolveTimeoutMs(options, env) {
  if (Number.isFinite(options.timeoutMs) && options.timeoutMs > 0) return options.timeoutMs;
  const fromEnv = Number(env?.MISAKANET_PI_TIMEOUT_MS);
  if (Number.isFinite(fromEnv) && fromEnv > 0) {
    return Math.min(DEFAULT_TIMEOUT_CEILING_MS, Math.max(DEFAULT_TIMEOUT_FLOOR_MS, fromEnv));
  }
  return DEFAULT_TIMEOUT_MS;
}

function appendLessonToResult(event, note) {
  const existing = contentToText(event.content);
  if (existing.includes(LESSON_MARKER)) return undefined;
  const block = { type: 'text', text: note };
  const content = Array.isArray(event.content) ? [...event.content, block] : [block];
  const patch = { content };
  // Returning content without structuredContent drops structured content in Pi; preserve it.
  if (Object.prototype.hasOwnProperty.call(event, 'structuredContent') && event.structuredContent !== undefined) {
    patch.structuredContent = event.structuredContent;
  }
  return patch;
}

export function createRuntime(options = {}) {
  const env = options.env || process.env || {};
  const disabled = options.disabled === true || isDisabledValue(env.MISAKANET_PI_DISABLE);
  const timeoutMs = resolveTimeoutMs(options, env);
  const now = typeof options.now === 'function' ? options.now : () => Date.now();
  const debug = options.debug === true
    || env.MISAKANET_PI_DEBUG === '1'
    || env.MISAKANET_PI_DEBUG === 'true';

  const logger = typeof options.logger === 'function'
    ? options.logger
    : (debug
      ? (event, fields = {}) => {
        try {
          process.stderr.write(`[misakanet-pi] ${JSON.stringify({ event, ...fields })}\n`);
        } catch {
          // Logging must never break the session.
        }
      }
      : () => {});

  const cacheDir = options.cacheDir || defaultCacheDir(env, options.homeDir);
  const cache = options.cache || createCache({
    dir: cacheDir,
    env,
    homeDir: options.homeDir,
    now,
    ttlMs: options.ttlMs,
    negativeTtlMs: options.negativeTtlMs,
    cooldownMs: options.cooldownMs,
    maxEntries: options.maxEntries,
  });

  const client = options.client || createSearchClient({
    fetchImpl: options.fetchImpl,
    endpoint: options.endpoint,
    timeoutMs,
    version: options.version || PACKAGE_VERSION,
    env,
    homeDir: options.homeDir,
    clientIdFile: options.clientIdFile,
    stateDir: options.stateDir || cacheDir,
  });

  const sanitizeOptions = { env, homeDir: options.homeDir };
  const inFlight = new Map();

  async function performLookup(query, key, category, ctx) {
    // Record the attempt before the network call so a repeated failure in the same burst
    // hits the cooldown even if the fetch hangs or fails.
    cache.recordAttempt(key);
    let outcome;
    try {
      outcome = await client.search(query, { signal: ctx?.signal });
    } catch {
      outcome = { status: 'error', reason: 'network' };
    }
    if (!outcome || typeof outcome !== 'object') outcome = { status: 'error', reason: 'invalid_result' };

    if (outcome.status === 'hit') {
      cache.storeHit(key, outcome.lesson);
      logger('lookup_hit', { category, degraded: outcome.degraded === true });
    } else if (outcome.status === 'empty') {
      cache.storeMiss(key);
      logger('lookup_empty', { category, no_match: outcome.noMatch === true });
    } else if (outcome.status === 'skip') {
      logger('lookup_skip', { category, reason: outcome.reason });
    } else {
      logger('lookup_error', { category, reason: outcome.reason });
    }
    return outcome;
  }

  async function handleToolResult(event, ctx) {
    if (disabled) {
      logger('disabled');
      return undefined;
    }
    if (!event || typeof event !== 'object') return undefined;

    const classification = classifyFailure(event);
    if (!classification) return undefined;

    const sanitized = sanitizeQuery(classification.fragment, sanitizeOptions);
    if (!sanitized.ok) {
      logger('redaction_skip', { category: classification.category, reason: sanitized.reason });
      return undefined;
    }

    const signature = `${classification.category}|${sanitized.query.toLowerCase()}`;
    const key = cache.keyFor(signature);

    // Join an in-flight lookup before checking cooldown: the first caller recorded the
    // attempt (cooldown), and a concurrent identical failure should still receive the hit.
    let pending = inFlight.get(key);
    if (!pending) {
      const cached = cache.lookup(key);
      if (cached.state === 'hit') {
        if (!cached.lesson) {
          logger('cache_hit_no_match', { category: classification.category });
          return undefined;
        }
        const note = formatLessonInjection(cached.lesson);
        if (!note) return undefined;
        logger('cache_hit_lesson', { category: classification.category });
        return appendLessonToResult(event, note);
      }
      if (cached.state === 'cooldown') {
        logger('cooldown', { category: classification.category });
        return undefined;
      }
      pending = performLookup(sanitized.query, key, classification.category, ctx)
        .catch(() => ({ status: 'error', reason: 'network' }));
      inFlight.set(key, pending);
      pending.finally(() => {
        if (inFlight.get(key) === pending) inFlight.delete(key);
      }).catch(() => {});
    }
    const outcome = await pending;

    if (outcome && outcome.status === 'hit') {
      const note = formatLessonInjection(outcome.lesson);
      if (!note) return undefined;
      return appendLessonToResult(event, note);
    }
    return undefined;
  }

  function notify(ctx, message, level = 'info') {
    try {
      if (ctx && typeof ctx.ui?.notify === 'function') ctx.ui.notify(message, level);
    } catch {
      // UI notification failure must not break the command.
    }
  }

  async function handleCommand(args, ctx) {
    if (disabled) {
      logger('command_disabled');
      notify(ctx, 'MisakaNet Pi extension is disabled (MISAKANET_PI_DISABLE=1).', 'warning');
      return { status: 'skip', reason: 'disabled' };
    }
    const raw = typeof args === 'string' ? args.trim() : '';
    if (!raw) {
      notify(ctx, 'Usage: /misakanet <query>', 'info');
      return { status: 'skip', reason: 'empty' };
    }
    const sanitized = sanitizeQuery(raw, sanitizeOptions);
    if (!sanitized.ok) {
      logger('command_skip', { reason: sanitized.reason });
      notify(ctx, `MisakaNet: query rejected (${sanitized.reason}); nothing was sent.`, 'warning');
      return { status: 'skip', reason: sanitized.reason };
    }

    logger('command_lookup');
    const outcome = await client.search(sanitized.query, { signal: ctx?.signal });
    const message = formatCommandResult(outcome);
    notify(ctx, message, outcome.status === 'error' ? 'warning' : 'info');
    return outcome;
  }

  return {
    disabled,
    timeoutMs,
    cacheDir,
    cache,
    client,
    handleToolResult,
    handleCommand,
  };
}
