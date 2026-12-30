// Pi package entry point: a native failure-memory hook + pre-execution guard for Pi 1.12.x.
//
// Two hooks, both fail-open and bounded:
// 1. `tool_call` (before a tool runs): only recognized high-risk shell commands trigger a
//    redacted MisakaNet search (default 4000ms budget). Only a relevant lesson blocks the
//    call ONCE with a reason; retrying the exact command is allowed after a 10-minute
//    cooldown, while timeout/no-match/error failures retry after 60 seconds. No lesson and
//    every error fail open.
// 2. `tool_result` (after a tool fails): high-confidence failures trigger a redacted,
//    locally cached (<=2500ms) search and append ONE short lesson hint to the tool result.
// Ordinary commands, no-match, errors, timeouts, and sensitive queries stay silent.

import { createRuntime } from './lib/runtime.js';

export default function misakanetPiExtension(pi, options = {}) {
  const runtime = createRuntime(options);

  if (pi && typeof pi.on === 'function') {
    pi.on('tool_call', async (event, ctx) => {
      try {
        return await runtime.handleToolCall(event, ctx);
      } catch {
        // A throw from tool_call is a fail-safe block in Pi; keep redaction/lookup fail-open.
        return undefined;
      }
    });
    pi.on('tool_result', async (event, ctx) => runtime.handleToolResult(event, ctx));
  }

  if (pi && typeof pi.registerCommand === 'function') {
    pi.registerCommand('misakanet', {
      description: 'Search MisakaNet failure lessons with a redacted query (/misakanet <query>)',
      handler: async (args, ctx) => runtime.handleCommand(args, ctx),
    });
  }
}

export { createRuntime } from './lib/runtime.js';
export { classifyFailure } from './lib/signature.js';
export { classifyRisk, isRiskLessonRelevant } from './lib/risk.js';
export { sanitizeQuery, redactText, hasSensitiveResidue } from './lib/redact.js';
export { createCache, defaultCacheDir } from './lib/cache.js';
export {
  createSearchClient,
  interpretResponse,
  buildHeaders,
  buildSearchRequestBody,
  DEFAULT_ENDPOINT,
  DEFAULT_TIMEOUT_MS,
  PACKAGE_VERSION,
} from './lib/client.js';
export { formatLessonInjection, formatCommandResult, formatRiskGuard, normalizeLesson } from './lib/format.js';
