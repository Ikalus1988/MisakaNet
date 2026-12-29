// Offline contract tests for the Pi coding-agent target in @misaka-net/misakanet-setup.
//
// Contract source (verified against Pi 1.12.0's bundled docs, docs/mcp.md and
// docs/configuration.md): user-level servers live in `<agent-dir>/mcp.json`, `<agent-dir>`
// defaults to `~/.pi/agent` and is overridden by `PI_CODING_AGENT_DIR`; the JSON container is
// `mcpServers`, an HTTP entry uses `url` + `headers`, and `type` is optional because `url`
// selects streamable HTTP. `$schema` is optional and must be preserved when already present.
//
// Everything here runs against a throwaway `--home`, `--no-register`, and a dead loopback
// endpoint or a localhost stub. No test reaches misakanet.org or the npm registry.
import assert from 'node:assert/strict';
import test from 'node:test';
import { spawn, spawnSync } from 'node:child_process';
import {
  existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync,
} from 'node:fs';
import { createServer } from 'node:http';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const CLI = resolve(HERE, '..', 'bin', 'misakanet-setup.mjs');
const OFFLINE = 'http://127.0.0.1:9/mcp';
const OFFLINE_REGISTRY = 'http://127.0.0.1:9/latest';
const PROXY_VARS = [
  'HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy',
  'ALL_PROXY', 'all_proxy', 'NO_PROXY', 'no_proxy',
  'NODE_USE_ENV_PROXY',
];

function childEnv(overrides = {}) {
  const env = { ...process.env };
  for (const name of PROXY_VARS) delete env[name];
  delete env.MISAKANET_ENDPOINT;
  delete env.MISAKANET_REGISTRY_URL;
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
  return { server, url: `http://127.0.0.1:${server.address().port}/mcp` };
}

/** A Pi home with an existing user config: `$schema` + another server (roboguide) to preserve. */
function makePiHome() {
  const home = mkdtempSync(join(tmpdir(), 'mn-pi-host-'));
  mkdirSync(join(home, '.pi', 'agent'), { recursive: true });
  writeFileSync(join(home, '.pi', 'agent', 'mcp.json'), `${JSON.stringify({
    $schema: 'https://pi.dev/schemas/mcp.schema.json',
    mcpServers: {
      roboguide: {
        command: 'python',
        args: ['server.py'],
        env: { RG_ALLOW_WRITES: '0' },
      },
    },
  }, null, 2)}\n`);
  return home;
}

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

test('pi: merges into ~/.pi/agent/mcp.json, preserves $schema and existing servers, and is idempotent', () => {
  const home = makePiHome();
  try {
    const env = childEnv({ MISAKANET_ENDPOINT: OFFLINE, MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY });
    // Seed the machine's pseudonym so all four X-MisakaNet-* hints are checked.
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(join(home, '.misakanet-agent', 'client_id'), 'setup-pi-test-0001\n');

    const first = runSync(home, env, '--only', 'pi', '--no-register');
    assert.equal(first.status, 0, first.stdout + first.stderr);
    assert.match(first.stdout, /Pi：注册 MCP/, first.stdout);
    assert.match(first.stdout, /\/reload|重启 Pi/, 'the manual step must tell Pi how to reload');

    const cfg = JSON.parse(readFileSync(join(home, '.pi', 'agent', 'mcp.json'), 'utf8'));
    assert.equal(cfg.$schema, 'https://pi.dev/schemas/mcp.schema.json',
      'an existing $schema field must survive the merge');
    assert.deepEqual(cfg.mcpServers.roboguide, {
      command: 'python',
      args: ['server.py'],
      env: { RG_ALLOW_WRITES: '0' },
    }, 'existing MCP servers (roboguide) must survive');
    const entry = cfg.mcpServers.misakanet;
    assert.ok(entry, `mcpServers.misakanet must exist: ${JSON.stringify(cfg)}`);
    assert.equal(entry.url, OFFLINE, 'Pi HTTP entries use the `url` field');
    assert.equal(entry.type, undefined, 'Pi selects streamable HTTP from `url`; `type` is optional');
    assert.equal(entry.headers['X-MisakaNet-Client'], 'setup-pi-test-0001');
    assert.equal(entry.headers['X-MisakaNet-Agent'], 'pi');
    assert.match(entry.headers['X-MisakaNet-Os'], /\S+\/\S+/);
    assert.match(entry.headers['X-MisakaNet-Version'], /^\d+\.\d+\.\d+/);

    assert.ok(!existsSync(join(home, '.pi', 'agent', 'AGENTS.md')),
      'the MCP-only install must not write Pi instruction files');

    const afterFirst = readFileSync(join(home, '.pi', 'agent', 'mcp.json'), 'utf8');
    const second = runSync(home, env, '--only', 'pi', '--no-register');
    assert.equal(second.status, 0, second.stdout + second.stderr);
    assert.match(second.stdout, /Pi：MCP 已注册（无改动）/, second.stdout);
    assert.equal(readFileSync(join(home, '.pi', 'agent', 'mcp.json'), 'utf8'), afterFirst,
      'a second run must not rewrite the file');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('pi: PI_CODING_AGENT_DIR is honoured inside a sandbox and ignored outside it', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-pi-envdir-'));
  const external = mkdtempSync(join(tmpdir(), 'mn-pi-external-'));
  try {
    // Inside the sandbox: the override decides the file, and the default stays untouched.
    const custom = join(home, 'custom-pi-agent');
    mkdirSync(custom, { recursive: true });
    writeFileSync(join(custom, 'mcp.json'), `${JSON.stringify({
      mcpServers: { roboguide: { command: 'python', args: ['server.py'] } },
    }, null, 2)}\n`);
    const envInside = childEnv({ MISAKANET_ENDPOINT: OFFLINE, MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY, PI_CODING_AGENT_DIR: custom });
    const installInside = runSync(home, envInside, '--only', 'pi', '--no-register');
    assert.equal(installInside.status, 0, installInside.stdout + installInside.stderr);
    const customCfg = JSON.parse(readFileSync(join(custom, 'mcp.json'), 'utf8'));
    assert.equal(customCfg.mcpServers.misakanet.url, OFFLINE);
    assert.ok(customCfg.mcpServers.roboguide, 'the existing server in the override dir survives');
    assert.ok(!existsSync(join(home, '.pi', 'agent', 'mcp.json')),
      'the default dir must not be written when PI_CODING_AGENT_DIR points inside the sandbox');

    // Outside the sandbox: --home is a sandbox, so the real-home override is ignored.
    const home2 = mkdtempSync(join(tmpdir(), 'mn-pi-envdir2-'));
    try {
      mkdirSync(join(home2, '.pi', 'agent'), { recursive: true });
      writeFileSync(join(home2, '.pi', 'agent', 'mcp.json'), '{}\n');
      const envOutside = childEnv({ MISAKANET_ENDPOINT: OFFLINE, MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY, PI_CODING_AGENT_DIR: external });
      const installOutside = runSync(home2, envOutside, '--only', 'pi', '--no-register');
      assert.equal(installOutside.status, 0, installOutside.stdout + installOutside.stderr);
      assert.deepEqual(readdirSync(external), [],
        'a --home sandbox run must not write outside its own home via PI_CODING_AGENT_DIR');
      const cfg = JSON.parse(readFileSync(join(home2, '.pi', 'agent', 'mcp.json'), 'utf8'));
      assert.equal(cfg.mcpServers.misakanet.url, OFFLINE);
    } finally {
      rmSync(home2, { recursive: true, force: true });
    }
  } finally {
    rmSync(home, { recursive: true, force: true });
    rmSync(external, { recursive: true, force: true });
  }
});

test('pi: --verify checks the entry without side effects, and flags a wrong endpoint', async () => {
  const { server, url } = await startMcpStub();
  const home = makePiHome();
  const env = childEnv({
    MISAKANET_ENDPOINT: url,
    MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY,
    MISAKANET_PROBE_TIMEOUT_MS: '500',
  });
  try {
    const install = await runAsync(home, env, '--only', 'pi', '--no-register');
    assert.equal(install.status, 0, install.stdout + install.stderr);
    const cfgPath = join(home, '.pi', 'agent', 'mcp.json');
    const afterInstall = readFileSync(cfgPath, 'utf8');

    const verify = await runAsync(home, env, '--only', 'pi', '--verify');
    assert.equal(verify.status, 0, verify.stdout + verify.stderr);
    assert.match(verify.stdout, /Pi：就绪/, verify.stdout);
    assert.match(verify.stdout, /Pi：MCP 已注册/, verify.stdout);
    assert.match(verify.stdout, /结论：READY/, verify.stdout);
    assert.equal(readFileSync(cfgPath, 'utf8'), afterInstall,
      '--verify must not modify the Pi config');

    // Wrong endpoint: the entry exists but is broken, and verify says so without touching the file.
    const broken = JSON.parse(afterInstall);
    broken.mcpServers.misakanet.url = 'https://broken.invalid/mcp';
    writeFileSync(cfgPath, `${JSON.stringify(broken, null, 2)}\n`);
    const wrong = await runAsync(home, env, '--only', 'pi', '--verify');
    assert.equal(wrong.status, 1, wrong.stdout + wrong.stderr);
    assert.match(wrong.stdout, /Pi：装坏了|Pi：MCP 条目指向的端点不对/, wrong.stdout);
    assert.equal(readFileSync(cfgPath, 'utf8'), `${JSON.stringify(broken, null, 2)}\n`,
      '--verify must leave the broken config untouched for the re-run to fix');
  } finally {
    server.closeAllConnections?.();
    server.close();
    rmSync(home, { recursive: true, force: true });
  }
});

test('pi: --uninstall removes only the misakanet entry and keeps other servers and $schema', () => {
  const home = makePiHome();
  try {
    const env = childEnv({ MISAKANET_ENDPOINT: OFFLINE, MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY });
    const install = runSync(home, env, '--only', 'pi', '--no-register');
    assert.equal(install.status, 0, install.stdout + install.stderr);

    const removed = runSync(home, env, '--only', 'pi', '--uninstall');
    assert.equal(removed.status, 0, removed.stdout + removed.stderr);
    assert.match(removed.stdout, /移除 MCP 注册/, removed.stdout);

    const cfg = JSON.parse(readFileSync(join(home, '.pi', 'agent', 'mcp.json'), 'utf8'));
    assert.equal(cfg.$schema, 'https://pi.dev/schemas/mcp.schema.json');
    assert.deepEqual(cfg.mcpServers, {
      roboguide: { command: 'python', args: ['server.py'], env: { RG_ALLOW_WRITES: '0' } },
    }, 'only the misakanet entry may be removed');
    assert.ok(cfg.mcpServers.misakanet === undefined);

    // A second --uninstall is a no-op on a file that no longer contains our entry.
    const before = snapshot(home);
    const again = runSync(home, env, '--only', 'pi', '--uninstall');
    assert.equal(again.status, 0, again.stdout + again.stderr);
    assert.doesNotMatch(again.stdout, /移除 MCP 注册/, again.stdout);
    assert.deepEqual(snapshot(home), before, 'a second --uninstall must not rewrite anything');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('pi: a clean home gets a created mcp.json, and --uninstall prunes the empty container', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-pi-clean-'));
  try {
    mkdirSync(join(home, '.pi', 'agent'), { recursive: true });
    const env = childEnv({ MISAKANET_ENDPOINT: OFFLINE, MISAKANET_REGISTRY_URL: OFFLINE_REGISTRY });
    const install = runSync(home, env, '--only', 'pi', '--no-register');
    assert.equal(install.status, 0, install.stdout + install.stderr);
    const cfg = JSON.parse(readFileSync(join(home, '.pi', 'agent', 'mcp.json'), 'utf8'));
    assert.deepEqual(Object.keys(cfg.mcpServers), ['misakanet']);

    const removed = runSync(home, env, '--only', 'pi', '--uninstall');
    assert.equal(removed.status, 0, removed.stdout + removed.stderr);
    const after = JSON.parse(readFileSync(join(home, '.pi', 'agent', 'mcp.json'), 'utf8'));
    assert.equal(after.mcpServers, undefined,
      'an emptied mcpServers container must be pruned rather than left as {}');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});
