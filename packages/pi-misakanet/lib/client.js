// Minimal JSON-RPC client for the MisakaNet Streamable HTTP endpoint.
//
// The client has a hard timeout (default 800ms), aborts on timeout or caller abort, and
// never rejects into the agent loop: every failure is returned as a status object that the
// caller silently ignores.

import { hasSensitiveResidue } from './redact.js';
import { normalizeLesson } from './format.js';
import { clipCodePoints } from './text.js';

export const PACKAGE_VERSION = '0.1.0';
export const DEFAULT_ENDPOINT = 'https://misakanet.org/mcp';
export const DEFAULT_TIMEOUT_MS = 800;
export const MCP_PROTOCOL_VERSION = '2025-06-18';

export function buildHeaders(version = PACKAGE_VERSION) {
  return {
    'Content-Type': 'application/json',
    Accept: 'application/json',
    'MCP-Protocol-Version': MCP_PROTOCOL_VERSION,
    Origin: 'https://misakanet.org',
    'User-Agent': `misakanet-pi-extension/${version}`,
    // Server validates X-MisakaNet-Client as 8-64 chars of [A-Za-z0-9._:-]; 'pi' was ignored.
    'X-MisakaNet-Client': 'misakanet-pi-ext',
    'X-MisakaNet-Agent': 'pi',
    // No X-MisakaNet-Channel: server only accepts community|official, and a Pi extension
    // is neither of those install channels, so declaring one would be misleading.
    'X-MisakaNet-Version': version,
  };
}

export function buildSearchRequestBody(query) {
  return {
    jsonrpc: '2.0',
    id: 1,
    method: 'tools/call',
    params: {
      name: 'misakanet_search',
      arguments: {
        query,
        top: 1,
        detail: 'summary',
      },
    },
  };
}

function resultData(payload) {
  if (!payload || typeof payload !== 'object') return { error: 'invalid_json' };
  if (payload.error) return { error: 'rpc_error' };
  const result = payload.result ?? payload;
  if (result && typeof result === 'object' && result.structuredContent && typeof result.structuredContent === 'object') {
    return { data: result.structuredContent };
  }
  if (result && typeof result === 'object' && Array.isArray(result.content)) {
    const block = result.content.find((item) => item && item.type === 'text' && typeof item.text === 'string');
    if (!block) return { error: 'invalid_result' };
    try {
      return { data: JSON.parse(block.text) };
    } catch {
      return { error: 'invalid_result' };
    }
  }
  return { data: result };
}

/**
 * Pure parser for an MCP tools/call response. Accepts either structuredContent or the
 * JSON-stringified content[0].text shape the server returns.
 */
export function interpretResponse(payload) {
  const parsed = resultData(payload);
  if (parsed.error) return { status: 'error', reason: parsed.error };
  const data = parsed.data;
  if (!data || typeof data !== 'object') return { status: 'error', reason: 'invalid_result' };

  const results = Array.isArray(data.results) ? data.results : [];
  let sawSuspicious = false;
  for (const item of results) {
    if (!item || typeof item !== 'object') continue;
    if (item.kind === 'faq') continue;
    if (item.suspicious === true) {
      sawSuspicious = true;
      continue;
    }
    const lesson = normalizeLesson(item);
    if (lesson) {
      return {
        status: 'hit',
        lesson,
        degraded: data.degraded === true,
      };
    }
  }
  if (sawSuspicious) return { status: 'skip', reason: 'suspicious' };
  return {
    status: 'empty',
    noMatch: data.no_match === true,
    degraded: data.degraded === true,
  };
}

export function createSearchClient(options = {}) {
  const fetchImpl = options.fetchImpl || globalThis.fetch;
  const endpoint = options.endpoint || DEFAULT_ENDPOINT;
  const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : DEFAULT_TIMEOUT_MS;
  const version = options.version || PACKAGE_VERSION;
  const maxQueryChars = Number.isFinite(options.maxQueryChars) ? options.maxQueryChars : 300;
  const headers = buildHeaders(version);

  async function search(query, searchOptions = {}) {
    if (typeof query !== 'string') return { status: 'skip', reason: 'empty' };
    const clipped = clipCodePoints(query.trim(), maxQueryChars);
    if (!clipped) return { status: 'skip', reason: 'empty' };
    // Defence in depth: the runtime already calls sanitizeQuery; the client refuses again
    // before any text can reach fetch().
    if (hasSensitiveResidue(clipped)) return { status: 'skip', reason: 'sensitive_residue' };
    if (typeof fetchImpl !== 'function') return { status: 'error', reason: 'fetch_unavailable' };

    const external = searchOptions.signal;
    if (external && external.aborted) return { status: 'error', reason: 'aborted' };

    const controller = new AbortController();
    let externalListener;
    if (external) {
      externalListener = () => controller.abort();
      external.addEventListener('abort', externalListener, { once: true });
    }

    let timedOut = false;
    let timer;
    const timeoutPromise = new Promise((resolve) => {
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
        resolve({ status: 'error', reason: 'timeout' });
      }, timeoutMs);
    });

    const work = (async () => {
      try {
        const response = await fetchImpl(endpoint, {
          method: 'POST',
          headers,
          body: JSON.stringify(buildSearchRequestBody(clipped)),
          signal: controller.signal,
        });
        if (!response || typeof response !== 'object') return { status: 'error', reason: 'no_response' };
        const status = typeof response.status === 'number' ? response.status : undefined;
        if (response.ok === false || (status !== undefined && (status < 200 || status >= 300))) {
          return { status: 'error', reason: `http_${status ?? 'error'}` };
        }
        let payload;
        if (typeof response.json === 'function') {
          payload = await response.json();
        } else if (typeof response.text === 'function') {
          payload = JSON.parse(await response.text());
        } else {
          return { status: 'error', reason: 'invalid_response' };
        }
        return interpretResponse(payload);
      } catch {
        if (timedOut) return { status: 'error', reason: 'timeout' };
        if (external && external.aborted) return { status: 'error', reason: 'aborted' };
        return { status: 'error', reason: 'network' };
      }
    })();

    try {
      const outcome = await Promise.race([work, timeoutPromise]);
      if (timedOut) return { status: 'error', reason: 'timeout' };
      return outcome;
    } finally {
      clearTimeout(timer);
      if (external && externalListener) external.removeEventListener('abort', externalListener);
    }
  }

  return { search, endpoint, timeoutMs, version };
}
