// Pure-offline contract tests for the setup CLI's `--verify` three-state verdicts, the
// proxy hint, hook ownership, and idempotent `--uninstall`.
//
// Everything here runs against a throwaway `--home`, a dead loopback endpoint
// (`http://127.0.0.1:9/mcp`), a dead loopback registry, or a localhost stub server. No test
// reaches the real misakanet.org endpoint or npm registry, and none needs a token/credential.
//
// The contract under test (packages/misakanet-setup/README.md, "Exit codes"):
//   exit 0  READY             — endpoint handshake succeeded and no open items
//   exit 1  NOT READY         — a machine problem (files missing, wrong endpoint, unreachable)
//   exit 2  COULD NOT VERIFY  — the tool could not give a machine verdict (timeout / unusable proxy)
//
// The timeout/proxy cases are the middle answer: neither a pass (a script reads 0 as READY) nor a
// machine verdict (1 would send the user to debug a working install).
import assert from 'node:assert/strict';
import test from 'node:test';
import { spawn, spawnSync } from 'node:child_process';
import {
  existsSync, mkdtempSync, mkdirSync, readFileSync, rmSync, writeFileSync, readdirSync,
} from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

// `fileURLToPath(import.meta.url)`, not `import.meta.dirname`: the package supports Node >= 18
// and a test file that needs Node 20.11 to load would hide an 18-incompatibility.
const HERE = dirname(fileURLToPath(import.meta.url));
const CLI = resolve(HERE, '..', 'bin', 'misakanet-setup.mjs');

// A refused loopback connection: fast, deterministic, and no real network involved.
const OFFLINE = 'http://127.0.0.1:9/mcp';
const OFFLINE_REGISTRY = 'http://127.0.0.1:9/latest';
const PROXY_VARS = [
  'HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy',
  'ALL_PROXY', 'all_proxy', 'NO_PROXY', 'no_proxy',
  'NODE_USE_ENV_PROXY',
];

/**
 * Child environment with the proxy posture pinned, then explicit overrides applied last.
 * (The existing workers suite clears proxy variables after spreading; proxy tests there spawn
 * directly. Here overrides are for the tests, so they must survive.)
 */
function childEnv(overrides = {}) {
  const env = { ...process.env };
  for (const name of PROXY_VARS) delete env[name];
  delete env.MISAKANET_REGISTRY_URL;
  delete env.MISAKANET_ENDPOINT;
  delete env.MISAKANET_PROBE_TIMEOUT_MS;
  delete env.MISAKANET_AGENT_DIR;
  delete env.PI_CODING_AGENT_DIR;
  return { ...env, ...overrides };
}

function runSync(home, env, ...flags) {
  return spawnSync(process.execPath, [CLI, '--home', home, ...flags], {
    encoding: 'utf8',
    env,
  });
}

function runAsync(home, env, ...flags) {
  return new Promise((done) => {
    const child = spawn(process.execPath, [CLI, '--home', home, ...flags], { env });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => { stdout += chunk; });
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.on('close', (status) => done({ status, stdout, stderr }));
  });
}

/** A minimal Claude Code home; the installer will detect it and wire all three tiers. */
function makeClaudeHome() {
  const home = mkdtempSync(join(tmpdir(), 'mn-verify-offline-'));
  mkdirSync(join(home, '.claude'), { recursive: true });
  writeFileSync(join(home, '.claude.json'), JSON.stringify({
    mcpServers: { existing: { type: 'http', url: 'https://example.invalid/mcp' } },
  }));
  writeFileSync(join(home, '.claude', 'settings.json'), JSON.stringify({
    hooks: { Stop: [{ hooks: [{ type: 'command', command: 'echo user-hook' }] }] },
  }));
  return home;
}

/** An installed Claude Code home built fully offline: no registration, dead endpoint. */
async function installedHome(env = childEnv({ MISAKANET_ENDPOINT: OFFLINE })) {
  const home = makeClaudeHome();
  const result = await runAsync(home, env, '--only', 'claude', '--no-register');
  assert.equal(result.status, 0, `offline install must succeed:\n${result.stdout}${result.stderr}`);
  return home;
}

/** A local MCP stub: answers tools/list so `--verify` can reach a real READY verdict. */
async function startMcpStub() {
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: payload.id ?? 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }],
        structuredContent: result,
      } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  return {
    server,
    url: `http://127.0.0.1:${server.address().port}/mcp`,
  };
}

/** Relative path -> file contents (byte text; every file here is UTF-8 text). */
function snapshot(dir) {
  const out = {};
  const walk = (path) => {
    for (const entry of readdirSync(path, { withFileTypes: true })) {
      const full = join(path, entry.name);
      if (entry.isDirectory()) walk(full);
      else out[full.slice(dir.length).replaceAll('\\', '/')] = readFileSync(full, 'utf8');
    }
  };
  walk(dir);
  return out;
}

test('--verify exits 0 READY against a localhost MCP stub (no real network)', async () => {
  const { server, url } = await startMcpStub();
  const env = childEnv({
    MISAKANET_ENDPOINT: url,
    MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
    MISAKANET_PROBE_TIMEOUT_MS: '500',
  });
  const home = makeClaudeHome();
  try {
    const install = await runAsync(home, env, '--only', 'claude', '--no-register');
    assert.equal(install.status, 0, install.stdout + install.stderr);

    const verify = await runAsync(home, env, '--verify');
    assert.equal(verify.status, 0,
      `a complete offline install plus an answering endpoint is READY:\n${verify.stdout}${verify.stderr}`);
    assert.match(verify.stdout, /MCP 握手成功/, verify.stdout);
    assert.match(verify.stdout, /可用性：就绪/, verify.stdout);
    assert.match(verify.stdout, /安装完整性：完整/, verify.stdout);
    assert.match(verify.stdout, /结论：READY/, verify.stdout);
  } finally {
    server.closeAllConnections?.();
    server.close();
    rmSync(home, { recursive: true, force: true });
  }
});

test('--verify exits 1 NOT READY when the endpoint is really unreachable (no proxy)', async () => {
  const home = await installedHome();
  try {
    const env = childEnv({
      MISAKANET_ENDPOINT: OFFLINE,
      MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
      MISAKANET_PROBE_TIMEOUT_MS: '500',
    });
    const verify = await runAsync(home, env, '--verify');
    assert.equal(verify.status, 1,
      `a refused connection with no proxy is a machine/address verdict:\n${verify.stdout}${verify.stderr}`);
    assert.match(verify.stdout, /端点不可达/, verify.stdout);
    assert.doesNotMatch(verify.stdout, /端点探测不可信/,
      'no proxy is configured, so there is nothing uncertain about the failure');
    assert.doesNotMatch(verify.stdout, /结论：READY/, verify.stdout);
    assert.match(verify.stdout, /结论：NOT READY/, verify.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('--verify exits 2 COULD NOT VERIFY on a timeout, deterministically, and --report --strict shares it', async () => {
  // Accept the connection and never answer.
  const server = createServer(() => { /* deliberately no response */ });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  const env = childEnv({
    MISAKANET_ENDPOINT: url,
    MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
    MISAKANET_PROBE_TIMEOUT_MS: '250',
  });
  const home = await installedHome(env);
  try {
    const verify = await runAsync(home, env, '--verify');
    assert.equal(verify.status, 2,
      `a timeout is not a machine verdict (0 or 1):\n${verify.stdout}${verify.stderr}`);
    assert.match(verify.stdout, /端点探测超时/, verify.stdout);
    assert.match(verify.stdout, /timeout after 250ms/, verify.stdout);
    assert.match(verify.stdout, /没能验证/, verify.stdout);
    assert.doesNotMatch(verify.stdout, /结论：READY/, verify.stdout);

    const again = await runAsync(home, env, '--verify');
    assert.equal(again.status, 2, `the verdict must be deterministic:\n${again.stdout}`);

    const strict = await runAsync(home, env, '--report', '--strict');
    assert.equal(strict.status, 2,
      `--report --strict shares the three-code contract:\n${strict.stdout}${strict.stderr}`);
    assert.match(strict.stdout, /^endpoint-probe: timeout$/m, strict.stdout);
    assert.match(strict.stderr, /退出码 2/, strict.stderr);
  } finally {
    server.closeAllConnections?.();
    server.close();
    rmSync(home, { recursive: true, force: true });
  }
});

test('--verify exits 2 with the proxy hint when Node cannot honour the configured proxy', async () => {
  const home = await installedHome();
  const proxy = 'http://127.0.0.1:3128';
  try {
    const env = childEnv({
      MISAKANET_ENDPOINT: OFFLINE,
      MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
      MISAKANET_PROBE_TIMEOUT_MS: '500',
      HTTPS_PROXY: proxy,
      NO_PROXY: '',
    });
    const verify = await runAsync(home, env, '--verify');
    assert.equal(verify.status, 2,
      `an unusable proxy is "could not verify", not READY (0) or NOT READY (1):\n${verify.stdout}${verify.stderr}`);
    assert.match(verify.stdout, /端点探测不可信/, verify.stdout);
    assert.match(verify.stdout, /NODE_USE_ENV_PROXY=1/,
      'the warning must carry the fix, not just the doubt');
    assert.doesNotMatch(verify.stdout, /网络受限？读课程会静默失败/,
      'the endpoint was not shown unreachable');
    assert.doesNotMatch(verify.stdout, /结论：READY/, verify.stdout);

    // Once Node is told to use the proxy, a failed probe is a real failure again -> exit 1.
    const enabled = await runAsync(home, childEnv({
      MISAKANET_ENDPOINT: OFFLINE,
      MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
      MISAKANET_PROBE_TIMEOUT_MS: '500',
      HTTPS_PROXY: proxy,
      NO_PROXY: '',
      NODE_USE_ENV_PROXY: '1',
    }), '--verify');
    assert.equal(enabled.status, 1,
      `with the env proxy enabled, a failed probe is a machine verdict:\n${enabled.stdout}`);
    assert.match(enabled.stdout, /端点不可达/, enabled.stdout);
    assert.doesNotMatch(enabled.stdout, /端点探测不可信/, enabled.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('--verify does not credit a foreign hook that merely mentions hook.mjs (offline)', async () => {
  const env = childEnv({
    MISAKANET_ENDPOINT: OFFLINE,
    MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
    MISAKANET_PROBE_TIMEOUT_MS: '500',
  });
  const home = await installedHome(env);
  try {
    // Our state hook exists, but settings.json now holds only somebody else's hook.
    writeFileSync(
      join(home, '.claude', 'settings.json'),
      JSON.stringify({
        hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'node /home/me/my-hook.mjs' }] }] },
      }),
    );
    const verify = await runAsync(home, env, '--verify');
    assert.match(verify.stdout, /钩子没装|没有本安装器写入的命令/,
      `a foreign hook must not make --verify report our hook as installed:\n${verify.stdout}`);
    assert.doesNotMatch(verify.stdout, /钩子已装且解释器存在/, verify.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('--uninstall is idempotent, keeps the first backup, and preserves a foreign hook (offline)', async () => {
  const env = childEnv({
    MISAKANET_ENDPOINT: OFFLINE,
    MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
    MISAKANET_PROBE_TIMEOUT_MS: '500',
  });
  const home = makeClaudeHome();
  const rulesPath = join(home, '.claude', 'CLAUDE.md');
  const originalRules = '# my own notes\n\nkeep this line.\n';
  writeFileSync(rulesPath, originalRules);
  const settingsPath = join(home, '.claude', 'settings.json');
  const settings = JSON.parse(readFileSync(settingsPath, 'utf8'));
  settings.hooks.UserPromptSubmit = [
    { hooks: [{ type: 'command', command: 'node /home/me/my-hook.mjs' }] },
  ];
  writeFileSync(settingsPath, JSON.stringify(settings, null, 2));

  try {
    const install = await runAsync(home, env, '--only', 'claude', '--no-register');
    assert.equal(install.status, 0, install.stdout + install.stderr);
    assert.equal(readFileSync(`${rulesPath}.misakanet.bak`, 'utf8'), originalRules,
      'the first install backs up the pre-install rules file');

    const first = await runAsync(home, env, '--uninstall');
    assert.equal(first.status, 0, first.stdout + first.stderr);
    assert.equal(readFileSync(rulesPath, 'utf8'), originalRules,
      'uninstall restores the user rules file byte for byte');
    assert.ok(!existsSync(join(home, '.misakanet-agent')), 'state directory is removed');
    assert.ok(!readFileSync(settingsPath, 'utf8').includes('.misakanet-agent'),
      'our hook entries are gone from settings.json');
    assert.ok(readFileSync(settingsPath, 'utf8').includes('my-hook.mjs'),
      'the user\'s own hook survives uninstall');
    const afterFirst = snapshot(home);

    const second = await runAsync(home, env, '--uninstall');
    assert.equal(second.status, 0,
      `a second --uninstall must stay a clean no-op:\n${second.stdout}${second.stderr}`);
    assert.doesNotMatch(second.stdout, /移除规则块|移除 MCP|删除状态目录|移除钩子/,
      `nothing was left to remove:\n${second.stdout}`);
    assert.deepEqual(snapshot(home), afterFirst,
      'a second --uninstall must not change any file, including backups');

    const finalSettings = JSON.parse(readFileSync(settingsPath, 'utf8'));
    const commands = Object.values(finalSettings.hooks || {})
      .flat()
      .flatMap((entry) => (entry.hooks || []).map((h) => h.command));
    assert.ok(commands.includes('node /home/me/my-hook.mjs'),
      'the user\'s own hook (whose name mentions hook.mjs) must survive uninstall');
    assert.ok(!commands.some((c) => c.includes('.misakanet-agent')),
      'our own hooks are removed');
    assert.equal(readFileSync(`${rulesPath}.misakanet.bak`, 'utf8'), originalRules,
      'the backup keeps the original pre-install content across both uninstalls');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('--uninstall on a never-installed home is a no-op and exits 0 (offline)', () => {
  const home = makeClaudeHome();
  const env = childEnv({
    MISAKANET_ENDPOINT: OFFLINE,
    MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
  });
  try {
    const before = snapshot(home);
    const result = runSync(home, env, '--uninstall');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.deepEqual(snapshot(home), before,
      'uninstall on a home with none of our footprint must write nothing');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});
