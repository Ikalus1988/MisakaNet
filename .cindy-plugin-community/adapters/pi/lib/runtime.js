// Runtime orchestration for the Pi failure-memory extension.

import { classifyFailure } from './signature.js';
import { classifyRisk, isRiskLessonRelevant, isFailureLessonRelevant } from './risk.js';
import { sanitizeQuery } from './redact.js';
import { createCache, defaultCacheDir } from './cache.js';
import { createSearchClient, PACKAGE_VERSION, DEFAULT_TIMEOUT_MS } from './client.js';
import {
  formatLessonInjection,
  formatCommandResult,
  formatRiskGuard,
  formatSearchToolResult,
  formatLessonToolResult,
} from './format.js';
import { contentToText } from './text.js';

const DEFAULT_TIMEOUT_FLOOR_MS = 100;
const DEFAULT_TIMEOUT_CEILING_MS = 4000;
const DEFAULT_PREFLIGHT_TIMEOUT_MS = 4000;
const PREFLIGHT_TIMEOUT_FLOOR_MS = 100;
const PREFLIGHT_TIMEOUT_CEILING_MS = 6000;
const PREFLIGHT_FAILURE_COOLDOWN_MS = 60 * 1000;
const MAX_PREFLIGHT_SEEN = 100;
const MAX_PREFLIGHT_BLOCKED = 100;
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

function resolvePreflightTimeoutMs(options, env) {
  if (Number.isFinite(options.preflightTimeoutMs) && options.preflightTimeoutMs > 0) return options.preflightTimeoutMs;
  const fromEnv = Number(env?.MISAKANET_PI_PREFLIGHT_TIMEOUT_MS);
  if (Number.isFinite(fromEnv) && fromEnv > 0) {
    return Math.min(PREFLIGHT_TIMEOUT_CEILING_MS, Math.max(PREFLIGHT_TIMEOUT_FLOOR_MS, fromEnv));
  }
  return DEFAULT_PREFLIGHT_TIMEOUT_MS;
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
  const preflightDisabled = disabled
    || options.preflightDisabled === true
    || isDisabledValue(env.MISAKANET_PI_PREFLIGHT_DISABLE);
  const timeoutMs = resolveTimeoutMs(options, env);
  const preflightTimeoutMs = resolvePreflightTimeoutMs(options, env);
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
    userDataDir: options.userDataDir,
    pluginClientId: options.pluginClientId,
  });

  const sanitizeOptions = { env, homeDir: options.homeDir };
  const inFlight = new Map();
  const preflightInFlight = new Map();
  const preflightSeen = new Map();
  // Delivered block verdicts live for the lifetime of this runtime/session. Repeating the same
  // risky command must keep returning the block instead of turning into an allow after a timer.
  const preflightBlocked = new Map();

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
        if (!isFailureLessonRelevant(sanitized.query, cached.lesson, classification.category)) {
          logger('lookup_irrelevant', { category: classification.category, source: 'cache' });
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
      if (!isFailureLessonRelevant(sanitized.query, outcome.lesson, classification.category)) {
        logger('lookup_irrelevant', { category: classification.category });
        return undefined;
      }
      const note = formatLessonInjection(outcome.lesson);
      if (!note) return undefined;
      return appendLessonToResult(event, note);
    }
    return undefined;
  }

  async function performPreflight(query, classification, ctx) {
    let outcome;
    try {
      outcome = await client.search(query, { signal: ctx?.signal, timeoutMs: preflightTimeoutMs });
    } catch {
      outcome = { status: 'error', reason: 'network' };
    }
    if (!outcome || typeof outcome !== 'object') outcome = { status: 'error', reason: 'invalid_result' };
    if (outcome.status === 'hit') {
      logger('preflight_hit', { category: classification.category, degraded: outcome.degraded === true });
    } else if (outcome.status === 'empty') {
      logger('preflight_empty', { category: classification.category, no_match: outcome.noMatch === true });
    } else if (outcome.status === 'skip') {
      logger('preflight_skip_result', { category: classification.category, reason: outcome.reason });
    } else {
      logger('preflight_error', { category: classification.category, reason: outcome.reason });
    }
    return outcome;
  }

  async function handleToolCallImpl(event, ctx) {
    if (disabled) {
      logger('disabled');
      return undefined;
    }
    if (preflightDisabled) {
      logger('preflight_disabled');
      return undefined;
    }
    if (!event || typeof event !== 'object') return undefined;

    const classification = classifyRisk(event);
    if (!classification) return undefined;

    const sanitized = sanitizeQuery(classification.command, {
      ...sanitizeOptions,
      minChars: 8,
      maxChars: 280,
    });
    if (!sanitized.ok) {
      logger('preflight_skip', { category: classification.category, reason: sanitized.reason });
      return undefined;
    }

    const signature = `${classification.category}|${sanitized.query.toLowerCase()}`;
    const nowMs = now();
    for (const [key, entry] of preflightSeen) {
      if (!entry || typeof entry.expiresAt !== 'number' || entry.expiresAt <= nowMs) preflightSeen.delete(key);
    }

    // A delivered block is sticky for this runtime/session: the model cannot bypass it by calling
    // the same command again, even after a long delay. Only timeout/no-match/error entries use a
    // short 60 s cooldown so transient lookup failures do not mute the guard indefinitely.
    const blocked = preflightBlocked.get(signature);
    if (blocked) {
      logger('preflight_block_repeat', {
        category: classification.category,
        lesson_id: blocked.lessonId || '',
      });
      return { block: true, reason: blocked.reason };
    }

    // Join an identical in-flight check (both callers get the same verdict). Cooldown is
    // recorded only after a failed/empty/irrelevant lookup settles.
    let pending = preflightInFlight.get(signature);
    if (!pending) {
      const seen = preflightSeen.get(signature);
      if (seen && seen.expiresAt > nowMs) {
        logger('preflight_cooldown', {
          category: classification.category,
          reason: 'failure_cooldown',
        });
        return undefined;
      }
      if (preflightSeen.size >= MAX_PREFLIGHT_SEEN) {
        const oldest = [...preflightSeen.entries()].sort((a, b) => a[1].expiresAt - b[1].expiresAt)[0];
        if (oldest) preflightSeen.delete(oldest[0]);
      }
      pending = performPreflight(sanitized.query, classification, ctx)
        .then((outcome) => {
          let verdict;
          if (outcome && outcome.status === 'hit' && outcome.lesson
            && isRiskLessonRelevant(sanitized.query, outcome.lesson)) {
            const reason = formatRiskGuard(outcome.lesson, classification);
            if (reason) {
              logger('preflight_block', { category: classification.category, lesson_id: outcome.lesson.id });
              verdict = { block: true, reason };
            }
          } else if (outcome && outcome.status === 'hit' && outcome.lesson) {
            logger('preflight_irrelevant', { category: classification.category });
          }
          if (verdict) {
            if (preflightBlocked.size >= MAX_PREFLIGHT_BLOCKED) {
              const oldest = [...preflightBlocked.entries()].sort((a, b) => a[1].at - b[1].at)[0];
              if (oldest) preflightBlocked.delete(oldest[0]);
            }
            preflightBlocked.set(signature, {
              reason: verdict.reason,
              lessonId: outcome.lesson && outcome.lesson.id ? outcome.lesson.id : '',
              at: now(),
            });
            // A delivered block replaces any earlier failure cooldown entry for this signature.
            preflightSeen.delete(signature);
          } else {
            preflightSeen.set(signature, { expiresAt: now() + PREFLIGHT_FAILURE_COOLDOWN_MS });
          }
          return verdict;
        })
        .catch(() => {
          try { logger('preflight_error', { category: classification.category, reason: 'exception' }); } catch { /* ignore */ }
          preflightSeen.set(signature, { expiresAt: now() + PREFLIGHT_FAILURE_COOLDOWN_MS });
          return undefined;
        });
      preflightInFlight.set(signature, pending);
      pending.finally(() => {
        if (preflightInFlight.get(signature) === pending) preflightInFlight.delete(signature);
      }).catch(() => {});
    }

    return await pending;
  }

  async function handleToolCall(event, ctx) {
    try {
      return await handleToolCallImpl(event, ctx);
    } catch {
      // Pi treats an exception from a tool_call handler as a fail-safe block; this hook must
      // instead fail open, so any unexpected error (including a throwing custom client/logger)
      // returns undefined and lets the tool proceed.
      try { logger('preflight_error', { category: 'exception' }); } catch { /* ignore */ }
      return undefined;
    }
  }

  async function handleSearchTool(params, ctx) {
    if (disabled) {
      logger('tool_search_disabled');
      return {
        content: [{ type: 'text', text: 'MisakaNet Pi extension is disabled (MISAKANET_PI_DISABLE=1).' }],
        details: { status: 'skip', reason: 'disabled' },
      };
    }
    const raw = params && typeof params.query === 'string' ? params.query.trim() : '';
    // Model queries are often short natural phrases ("force pushing git"); the manual-command
    // 20-char floor would reject most proactive pre-action searches, so use a small floor here.
    const sanitized = sanitizeQuery(raw, { ...sanitizeOptions, minChars: 4 });
    if (!sanitized.ok) {
      logger('tool_search_skip', { reason: sanitized.reason });
      return {
        content: [{ type: 'text', text: `MisakaNet: query rejected (${sanitized.reason}); nothing was sent.` }],
        details: { status: 'skip', reason: sanitized.reason },
      };
    }
    logger('tool_search');
    let outcome;
    try {
      outcome = await client.search(sanitized.query, { signal: ctx?.signal });
    } catch {
      outcome = { status: 'error', reason: 'network' };
    }
    const text = formatSearchToolResult(outcome);
    const details = { status: outcome?.status || 'error' };
    if (outcome?.status === 'hit' && outcome.lesson?.id) details.lessonId = outcome.lesson.id;
    return { content: [{ type: 'text', text }], details };
  }

  async function handleGetLessonTool(params, ctx) {
    if (disabled) {
      logger('tool_get_lesson_disabled');
      return {
        content: [{ type: 'text', text: 'MisakaNet Pi extension is disabled (MISAKANET_PI_DISABLE=1).' }],
        details: { status: 'skip', reason: 'disabled' },
      };
    }
    const target = params && typeof params === 'object' ? { id: params.id, path: params.path } : {};
    logger('tool_get_lesson');
    let outcome;
    try {
      outcome = typeof client.getLesson === 'function'
        ? await client.getLesson(target, { signal: ctx?.signal })
        : { status: 'error', reason: 'unavailable' };
    } catch {
      outcome = { status: 'error', reason: 'network' };
    }
    const text = formatLessonToolResult(outcome);
    const details = { status: outcome?.status || 'error' };
    if (outcome?.status === 'hit' && outcome.path) details.lessonPath = outcome.path;
    return { content: [{ type: 'text', text }], details };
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
    preflightDisabled,
    timeoutMs,
    preflightTimeoutMs,
    cacheDir,
    cache,
    client,
    handleToolCall,
    handleToolResult,
    handleCommand,
    handleSearchTool,
    handleGetLessonTool,
  };
}
