// Pi package entry point: a native failure-memory hook for Pi 1.12.x.
//
// The extension listens to Pi's `tool_result` event (which can patch a tool result without
// blocking the session), checks for a high-confidence failure signature, redacts the error
// fragment, consults a local TTL cache before a bounded (<=800ms) MisakaNet lookup, and
// appends ONE short lesson hint to the tool result when there is a hit. Everything else
// stays silent and fails open.

import { createRuntime } from './lib/runtime.js';

export default function misakanetPiExtension(pi, options = {}) {
  const runtime = createRuntime(options);

  if (pi && typeof pi.on === 'function') {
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
export { formatLessonInjection, formatCommandResult, normalizeLesson } from './lib/format.js';
