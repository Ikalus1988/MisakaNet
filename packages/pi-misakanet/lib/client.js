// Minimal JSON-RPC client for the MisakaNet Streamable HTTP endpoint.
//
// The client has a hard timeout (default 4000ms — real Pi runs measured endpoint lookups up to
// ~3.3s, and 2500ms missed 1/4 runs), aborts on timeout or caller abort, and never rejects into
// the agent loop: every failure is returned as a status object that the caller silently ignores.

import { randomBytes } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';
import { hasSensitiveResidue } from './redact.js';
import { normalizeLesson } from './format.js';
import { clipCodePoints } from './text.js';
import { defaultCacheDir } from './cache.js';

export const PACKAGE_VERSION = '0.3.0';
export const DEFAULT_ENDPOINT = 'https://misakanet.org/mcp';
export const DEFAULT_TIMEOUT_MS = 4000;
export const MCP_PROTOCOL_VERSION = '2025-06-18';
export const CLIENT_ID_FILE = 'client-id';
export const CLIENT_ID_RE = /^[A-Za-z0-9._:-]{8,64}$/;
// The env override is the escape hatch for operators and tests (2027-01-01 P0-2).
export const CLIENT_ID_ENV = 'MISAKANET_CLIENT_ID';
// The plugin instance id we look for inside the Cindy user data directory.
export const CINDY_PLUGIN_ID = 'misakanet';

export function generateClientId() {
  return randomBytes(16).toString('hex');
}

export function defaultClientIdFile(env = process.env, homeDir = homedir()) {
  return join(defaultCacheDir(env, homeDir), CLIENT_ID_FILE);
}

function writeClientIdFile(file, id) {
  try {
    mkdirSync(dirname(file), { recursive: true });
    const temp = `${file}.${process.pid}.tmp`;
    writeFileSync(temp, id, { encoding: 'utf8', mode: 0o600 });
    try {
      renameSync(temp, file);
    } catch {
      writeFileSync(file, id, { encoding: 'utf8', mode: 0o600 });
      try { rmSync(temp, { force: true }); } catch { /* best effort */ }
    }
    return true;
  } catch {
    return false;
  }
}

/**
 * Read this installation's stable random client id, creating and persisting one on first use.
 * It is a pseudonym for distinct-client statistics only; no fingerprint or personal data is
 * collected, and it lives in its own 0600 state file rather than in cache.json or logs.
 */
export function loadOrCreateClientId(file = defaultClientIdFile()) {
  try {
    const stored = readFileSync(file, 'utf8').trim();
    if (CLIENT_ID_RE.test(stored)) return stored;
  } catch {
    // Missing/unreadable state regenerates below.
  }
  const fresh = generateClientId();
  writeClientIdFile(file, fresh);
  return fresh;
}

/**
 * The Cindy plugin instance's own client id, if a Cindy plugin instance is installed
 * and it is the active one.
 *
 * Why this direction (Pi → plugin, not plugin → Pi): the plugin runs in a sandbox whose
 * filesystem roots are per-instance (`data` / `workdir` / `save` / `picked`), and both the
 * `library` capability and `ghost-kv` are keyed by instance as well. There is therefore no
 * cross-instance store the plugin could write to. The Pi extension, by contrast, is a plain
 * Node process with normal user permissions — so it is the side that can look the plugin up.
 *
 * Layout (verified on Windows, 2027-01-01):
 *   <userData>/owners/<ownerKey>/ghost-install-state/plugin-instances.v2.json
 *   <userData>/owners/<ownerKey>/ghost-fs/<instanceKey>/client_id
 *
 * Every probe is best-effort: an unreadable directory, a missing file, or a malformed
 * manifest all mean "no plugin id found", never an exception.
 */
export function findPluginClientId(options = {}) {
  const env = options.env || process.env;
  const homeDir = options.homeDir || homedir();
  const fs = options.fs || { existsSync, readFileSync, readdirSync };
  const root = options.userDataDir || cindyUserDataDir(env, homeDir);
  if (!root) return '';
  let owners = [];
  try {
    owners = fs.readdirSync(join(root, 'owners'));
  } catch {
    return '';
  }
  // Deterministic order: several owner directories may exist (one per account).
  for (const owner of owners.slice().sort()) {
    const instance = findActiveMisakaInstance(fs, join(root, 'owners', owner));
    if (!instance) continue;
    let stored = '';
    try {
      stored = fs.readFileSync(
        join(root, 'owners', owner, 'ghost-fs', instance, 'client_id'),
        'utf8',
      ).trim();
    } catch {
      continue;
    }
    if (CLIENT_ID_RE.test(stored)) return stored;
  }
  return '';
}

/** The active `misakanet` instance key of one owner directory ('' when there is none). */
function findActiveMisakaInstance(fs, ownerDir) {
  let parsed = null;
  try {
    parsed = JSON.parse(fs.readFileSync(
      join(ownerDir, 'ghost-install-state', 'plugin-instances.v2.json'),
      'utf8',
    ));
  } catch {
    return '';
  }
  const instances = parsed && typeof parsed === 'object' && parsed.instances;
  if (!instances || typeof instances !== 'object') return '';
  const keys = Object.keys(instances).sort();
  for (const key of keys) {
    const entry = instances[key];
    if (!entry || typeof entry !== 'object') continue;
    if (entry.ghostId !== CINDY_PLUGIN_ID) continue;
    if (entry.active !== true) continue;
    return typeof entry.instanceKey === 'string' && entry.instanceKey ? entry.instanceKey : key;
  }
  return '';
}

/** The Cindy user data directory for this platform (may not exist; that is fine). */
export function cindyUserDataDir(env = process.env, homeDir = homedir()) {
  const appData = String(env?.APPDATA || '').trim();
  if (appData) return join(appData, 'Cindy');
  const xdg = String(env?.XDG_CONFIG_HOME || '').trim();
  if (xdg) return join(xdg, 'Cindy');
  if (process.platform === 'darwin') return join(homeDir, 'Library', 'Application Support', 'Cindy');
  return join(homeDir, '.config', 'Cindy');
}

/**
 * The client id this installation should use.
 *
 * Resolution order (2027-01-01 P0-2):
 *   1. an explicit `clientId` argument (a caller's deliberate choice wins);
 *   2. `MISAKANET_CLIENT_ID` from the environment (operator/test override);
 *   3. the active Cindy plugin instance's client id — so the plugin and the Pi extension
 *      on the same machine look like one client to the endpoint;
 *   4. this extension's own persisted id;
 *   5. a freshly generated id.
 *
 * When (3) wins, the adopted id is written back into this extension's own state file
 * (atomically, 0600). That keeps the id stable after the plugin is uninstalled — without
 * the write-back, uninstalling the plugin would make the Pi extension grow a *new* client
 * id, which the endpoint would count as one more distinct client.
 *
 * Every step is best-effort: a missing or unreadable file falls through to the next one,
 * and a failure to persist never breaks the caller.
 */
export function resolveClientId(options = {}) {
  const env = options.env || process.env;
  const homeDir = options.homeDir || homedir();
  const file = options.clientIdFile || defaultClientIdFile(env, homeDir);

  const explicit = String(options.clientId || '').trim();
  if (CLIENT_ID_RE.test(explicit)) return explicit;

  const fromEnv = String(env?.[CLIENT_ID_ENV] || '').trim();
  if (CLIENT_ID_RE.test(fromEnv)) return fromEnv;

  const pluginId = options.pluginClientId !== undefined
    ? String(options.pluginClientId || '').trim()
    : findPluginClientId({ env, homeDir, fs: options.fs, userDataDir: options.userDataDir });
  if (CLIENT_ID_RE.test(pluginId)) {
    // Adopt the plugin's id and remember it, so the id survives the plugin being removed.
    let current = '';
    try {
      current = readFileSync(file, 'utf8').trim();
    } catch {
      // No state file yet: write one below.
    }
    if (current !== pluginId) {
      try {
        writeClientIdFile(file, pluginId);
      } catch {
        // An unwritable state file is not fatal: the adopted id is still used for this run.
      }
    }
    return pluginId;
  }

  return loadOrCreateClientId(file);
}

export function buildHeaders(version = PACKAGE_VERSION, clientId = '') {
  const headers = {
    'Content-Type': 'application/json',
    Accept: 'application/json',
    'MCP-Protocol-Version': MCP_PROTOCOL_VERSION,
    Origin: 'https://misakanet.org',
    // Not `misakanet-*`: heartbeat_report.py treats that UA prefix as the repository's own
    // probes and excludes it from real-user statistics.
    'User-Agent': `pi-misakanet-ext/${version}`,
    // No X-MisakaNet-Channel: server only accepts community|official, and a Pi extension
    // is neither of those install channels, so declaring one would be misleading.
    'X-MisakaNet-Agent': 'pi',
    'X-MisakaNet-Version': version,
  };
  // Server validates X-MisakaNet-Client as 8-64 chars of [A-Za-z0-9._:-]. A stable per-install
  // random id keeps each installation distinct in search_signals.client_hint (E4 stats).
  if (CLIENT_ID_RE.test(String(clientId || ''))) headers['X-MisakaNet-Client'] = clientId;
  return headers;
}

export function buildToolRequestBody(name, args) {
  return {
    jsonrpc: '2.0',
    id: 1,
    method: 'tools/call',
    params: {
      name,
      arguments: args,
    },
  };
}

export function buildSearchRequestBody(query) {
  return buildToolRequestBody('misakanet_search', {
    query,
    top: 1,
    detail: 'summary',
  });
}

export function buildGetLessonRequestBody(target) {
  return buildToolRequestBody('misakanet_get_lesson', target);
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

/**
 * Parser for a misakanet_get_lesson tools/call response. The endpoint returns
 * { path, content } possibly plus truncated/content_length/full_content_url.
 */
export function interpretLessonResponse(payload) {
  const parsed = resultData(payload);
  if (parsed.error) return { status: 'error', reason: parsed.error };
  const data = parsed.data;
  if (!data || typeof data !== 'object') return { status: 'error', reason: 'invalid_result' };
  const content = typeof data.content === 'string' ? data.content : '';
  if (!content.trim()) return { status: 'empty' };
  const outcome = {
    status: 'hit',
    path: typeof data.path === 'string' ? data.path : '',
    content,
  };
  if (data.truncated === true) outcome.truncated = true;
  if (Number.isFinite(data.content_length)) outcome.contentLength = data.content_length;
  if (typeof data.full_content_url === 'string' && data.full_content_url) outcome.fullContentUrl = data.full_content_url;
  return outcome;
}

function normalizeLessonTarget(target) {
  if (typeof target === 'string') target = { id: target };
  if (!target || typeof target !== 'object') return null;
  const id = typeof target.id === 'string' ? target.id.trim() : '';
  if (id && /^[A-Za-z0-9._:-]{1,200}$/.test(id)) return { id };
  const path = typeof target.path === 'string' ? target.path.trim() : '';
  if (path && /^[A-Za-z0-9._:/-]{1,300}$/.test(path)
    && !path.startsWith('/') && !path.includes('..')) return { path };
  return null;
}

export function createSearchClient(options = {}) {
  const fetchImpl = options.fetchImpl || globalThis.fetch;
  const endpoint = options.endpoint || DEFAULT_ENDPOINT;
  const timeoutMs = Number.isFinite(options.timeoutMs) ? options.timeoutMs : DEFAULT_TIMEOUT_MS;
  const version = options.version || PACKAGE_VERSION;
  const maxQueryChars = Number.isFinite(options.maxQueryChars) ? options.maxQueryChars : 300;
  const clientIdFile = options.clientIdFile
    || (options.stateDir ? join(options.stateDir, CLIENT_ID_FILE) : defaultClientIdFile(options.env, options.homeDir));
  const clientId = resolveClientId({
    clientId: options.clientId,
    clientIdFile,
    env: options.env,
    homeDir: options.homeDir,
    fs: options.fs,
    userDataDir: options.userDataDir,
    pluginClientId: options.pluginClientId,
  });
  const headers = buildHeaders(version, clientId);

  async function callTool(body, callOptions, parser) {
    if (typeof fetchImpl !== 'function') return { status: 'error', reason: 'fetch_unavailable' };

    const external = callOptions.signal;
    if (external && external.aborted) return { status: 'error', reason: 'aborted' };

    const controller = new AbortController();
    let externalListener;
    if (external) {
      externalListener = () => controller.abort();
      external.addEventListener('abort', externalListener, { once: true });
    }

    const budget = Number.isFinite(callOptions.timeoutMs) ? callOptions.timeoutMs : timeoutMs;
    let timedOut = false;
    let timer;
    const timeoutPromise = new Promise((resolve) => {
      timer = setTimeout(() => {
        timedOut = true;
        controller.abort();
        resolve({ status: 'error', reason: 'timeout' });
      }, budget);
    });

    const work = (async () => {
      try {
        const response = await fetchImpl(endpoint, {
          method: 'POST',
          headers,
          body: JSON.stringify(body),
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
        return parser(payload);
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

  async function search(query, searchOptions = {}) {
    if (typeof query !== 'string') return { status: 'skip', reason: 'empty' };
    const clipped = clipCodePoints(query.trim(), maxQueryChars);
    if (!clipped) return { status: 'skip', reason: 'empty' };
    // Defence in depth: the runtime already calls sanitizeQuery; the client refuses again
    // before any text can reach fetch().
    if (hasSensitiveResidue(clipped)) return { status: 'skip', reason: 'sensitive_residue' };
    return callTool(buildSearchRequestBody(clipped), searchOptions, interpretResponse);
  }

  async function getLesson(target, callOptions = {}) {
    const normalized = normalizeLessonTarget(target);
    if (!normalized) return { status: 'skip', reason: 'invalid_target' };
    return callTool(buildGetLessonRequestBody(normalized), callOptions, interpretLessonResponse);
  }

  return { search, getLesson, endpoint, timeoutMs, version };
}
