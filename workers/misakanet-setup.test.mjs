// Tests for @misaka-net/misakanet-setup (the npx installer).
//
// Why this exists: the audience cannot debug anything, so a broken installer is
// indistinguishable from "the product does nothing". Everything runs against a temporary
// HOME - never the developer's real agent config - and the network is stubbed out by
// pointing MISAKANET_ENDPOINT at a dead port, so a run offline is the *tested* default.
//
// Lives in workers/ because that is the glob CI runs (mcp-stress.yml).
import assert from 'node:assert/strict';
import test from 'node:test';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, mkdirSync, readFileSync, writeFileSync, rmSync, readdirSync, chmodSync, openSync, fstatSync, closeSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { testToken } from './_test-token.mjs';

// `fileURLToPath(import.meta.url)`, not `import.meta.dirname`: the shipped code must run on Node 18
// (package.json engines says >=18), and this suite is what proves it — a test file that needs
// Node 20.11 to *load* would hide an 18-incompatibility instead of reporting it.
const CLI = resolve(dirname(fileURLToPath(import.meta.url)), '..', 'packages', 'misakanet-setup', 'bin', 'misakanet-setup.mjs');
// Every CLI child runs with an explicit offline stub (#2732): any non-loopback fetch/socket is
// rejected before leaving the process, so the suite never depends on the host's connectivity.
const OFFLINE_PRELOAD = resolve(dirname(fileURLToPath(import.meta.url)), '_offline-network.cjs');
const cli = (...argv) => ['--require', OFFLINE_PRELOAD, CLI, ...argv];
// Synthetic, per-run: a literal that looks like a credential is indistinguishable from one
// to a scanner (HARDCODED_SECRET #261), and workers/_test-token.mjs exists for that reason.
const STUB_TOKEN = testToken('setup');
const FILE_TOKEN = testToken('file');
const EXPORTED_TOKEN = testToken('exported');
// The CLI validates the shape before persisting (mcp_ + >=20 chars), so the stub must
// answer like the real server does.
const TOKEN_SHAPE_OK = `mcp_${testToken('node')}`;
const OFFLINE = 'http://127.0.0.1:9/mcp';

function makeHome({ codex = true, claude = true } = {}) {
  const home = mkdtempSync(join(tmpdir(), 'mn-setup-'));
  if (claude) {
    mkdirSync(join(home, '.claude'), { recursive: true });
    writeFileSync(join(home, '.claude.json'), JSON.stringify({ mcpServers: { existing: { type: 'http', url: 'https://x' } } }));
    writeFileSync(join(home, '.claude', 'settings.json'), JSON.stringify({ hooks: { Stop: [{ hooks: [{ type: 'command', command: 'echo hi' }] }] } }));
  }
  if (codex) {
    mkdirSync(join(home, '.codex'), { recursive: true });
    writeFileSync(join(home, '.codex', 'config.toml'), 'model = "gpt-5"\n\n[mcp_servers.context7]\ncommand = "npx"\n');
  }
  return home;
}

/**
 * A home with every config the installer writes an `X-MisakaNet-Client` header into (#3772).
 *
 * One target per syntax the header has to survive: JSON (Claude, OpenClaw, Cursor), TOML (Codex —
 * inside its one-line `http_headers` table, so the value is not at the start of a line) and YAML
 * (Hermes). Codewhale is deliberately absent: its entry has no custom-header field, so it never
 * carries this header and must not be part of the inheritance contract.
 *
 * The token is pre-seeded so a run that is *not* `--no-register` still skips the network — this is
 * what lets the test run the same code path that mints/adopts an id without a stub server.
 */
function makeHeaderHome() {
  const home = makeHome();
  mkdirSync(join(home, '.hermes'), { recursive: true });
  writeFileSync(join(home, '.hermes', 'config.yaml'), 'model: x\n');
  mkdirSync(join(home, '.openclaw'), { recursive: true });
  writeFileSync(join(home, '.openclaw', 'openclaw.json'), JSON.stringify({ mcp: { servers: {} } }));
  mkdirSync(join(home, '.cursor'), { recursive: true });
  writeFileSync(join(home, '.cursor', 'mcp.json'), JSON.stringify({ mcpServers: {} }));
  // mcode is a fourth shape (a plugin manifest) and the one target whose file is not a user config.
  mkdirSync(join(home, '.minimax'), { recursive: true });
  mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
  writeFileSync(join(home, '.misakanet-agent', 'token'), `${TOKEN_SHAPE_OK}\n`);
  return home;
}

/**
 * A child environment whose network posture is decided here, not inherited.
 *
 * The CLI reads HTTPS_PROXY / HTTP_PROXY / NO_PROXY and, when it finds any, deliberately stops
 * claiming "端点不可达" and says the probe is untrustworthy instead (`proxyEnvironment()`,
 * packages/misakanet-setup/bin/misakanet-setup.mjs:639) — correct for a real user behind a
 * corporate proxy, and the reason that path exists.
 *
 * But every runner here used to spread `process.env` wholesale, so that decision leaked in from
 * whichever machine ran the suite. On a developer box or CI runner with a proxy exported, the CLI
 * took the untrustworthy branch and two tests failed — deterministically, on every machine so
 * configured, and never on a machine without one. That is the #2687 shape: a checker whose
 * configured intent and its executed behaviour disagree, this time about the environment rather
 * than the code. The tests were asserting on the developer's shell, not on the installer.
 *
 * So the proxy posture is pinned here, where the test's own intent lives. Everything else in the
 * environment is inherited.
 */
const PROXY_VARS = [
  'HTTPS_PROXY', 'https_proxy', 'HTTP_PROXY', 'http_proxy',
  'ALL_PROXY', 'all_proxy', 'NO_PROXY', 'no_proxy',
  'NODE_USE_ENV_PROXY',
];

function childEnv(overrides = {}) {
  const env = { ...process.env, ...overrides };
  for (const name of PROXY_VARS) delete env[name];
  // Pi's agent dir is a user-level setting like DSH_HOME; a --home sandbox ignores an outside
  // value, but pinning the test environment removes a developer-box variable from the equation.
  delete env.PI_CODING_AGENT_DIR;
  return env;
}

function run(home, ...flags) {
  const result = spawnSync(process.execPath, cli('--home', home, ...flags), {
    encoding: 'utf8',
    env: childEnv({ MISAKANET_ENDPOINT: OFFLINE }),
  });
  return result;
}

/**
 * Structural run: no endpoint override and no registration, so it asserts the real production
 * URL and touches no network (the hook ships inside the package).
 * `run()` above is for the paths that need a dead endpoint on purpose.
 *
 * `MISAKANET_ENDPOINT` stays unset on purpose: the assertions below require the canonical
 * `https://misakanet.org/mcp` in the written configs. 0 outbound requests is guaranteed by the
 * offline preload (`_offline-network.cjs`), which rejects any non-loopback fetch/socket.
 */
function runOfflineWith(home, env, ...flags) {
  return spawnSync(process.execPath, cli('--home', home, '--no-register', ...flags), {
    encoding: 'utf8',
    env,
  });
}

function runOffline(home, ...flags) {
  const env = childEnv();
  delete env.MISAKANET_ENDPOINT;
  return runOfflineWith(home, env, ...flags);
}

/**
 * Does the manifest mention this path, whichever separator the platform prints?
 *
 * The manifest prints the paths it would write, with the host's own separator: `~\.claude.json`
 * on Windows, `~/.claude.json` elsewhere. An assertion shaped like POSIX therefore fails on
 * Windows while the manifest is exactly right — measured 2026-10-26: the
 * `MISAKANET_AGENT_DIR` test went red on all three Windows legs for that reason alone.
 */
function mentions(text, path) {
  return text.replaceAll('\\', '/').includes(path);
}

function snapshot(dir) {
  const out = {};
  const walk = (p) => {
    for (const entry of readdirSync(p, { withFileTypes: true })) {
      const full = join(p, entry.name);
      if (entry.isDirectory()) walk(full);
      else out[full.replace(dir, '')] = readFileSync(full, 'utf8');
    }
  };
  walk(dir);
  return out;
}


/**
 * Async run. Required whenever an in-process stub server is involved: `spawnSync` blocks
 * the event loop, so the stub in this same process can never answer and the child times
 * out (which is exactly how this test failed the first time).
 */
function runAsync(home, env, ...flags) {
  return new Promise((done) => {
    const child = spawn(process.execPath, cli('--home', home, ...flags), { env });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => { stdout += chunk; });
    child.stderr.on('data', (chunk) => { stderr += chunk; });
    child.on('close', (status) => done({ status, stdout, stderr }));
  });
}

test('childEnv pins the network posture instead of inheriting the developer\'s', () => {
  // The invariant behind #2732. Every runner used to spread `process.env` wholesale, so a
  // developer box or CI runner with a proxy exported decided two tests' outcome: the CLI sees
  // proxy variables, takes its "probe is untrustworthy" branch, and stops saying 端点不可达.
  // Same suite, 107/109 on a proxied machine and 109/109 on a clean one — the tests were
  // asserting on the shell they happened to be launched from.
  //
  // Provenance matters here. A failure that only reproduces on some machines is exactly the
  // shape that gets filed as "flaky" and retried, so this pins the mechanism, not the symptom.
  const saved = Object.fromEntries(PROXY_VARS.map((n) => [n, process.env[n]]));
  try {
    for (const name of PROXY_VARS) process.env[name] = 'http://proxy.invalid:8080';
    process.env.MISAKANET_UNRELATED_SENTINEL = 'keep-me';

    const env = childEnv({ MISAKANET_ENDPOINT: OFFLINE });
    for (const name of PROXY_VARS) {
      assert.equal(env[name], undefined, `${name} must not reach the child`);
    }
    assert.equal(env.MISAKANET_ENDPOINT, OFFLINE, 'an explicit override must survive');
    assert.equal(env.MISAKANET_UNRELATED_SENTINEL, 'keep-me', 'the rest of the env is inherited');
    assert.equal(
      childEnv().MISAKANET_ENDPOINT, undefined,
      'with no override the child gets no endpoint, so the CLI writes the real production URL',
    );
  } finally {
    for (const [name, value] of Object.entries(saved)) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
    delete process.env.MISAKANET_UNRELATED_SENTINEL;
  }
});

test('runOffline intercepts every outbound request — default endpoint and npm registry included', () => {
  // #2732: runOffline keeps MISAKANET_ENDPOINT unset so the canonical `https://misakanet.org/mcp`
  // assertions stay structural. That means the CLI does try to probe that URL (and install mode
  // asks the npm registry for the latest version) — the offline preload must intercept both
  // before any socket exists, so an online developer box gets the same offline result.
  const home = makeHome();
  const logDir = mkdtempSync(join(tmpdir(), 'mn-net-'));
  const log = join(logDir, 'attempts.log');
  try {
    const env = childEnv({ MISAKANET_TEST_NETWORK_LOG: log });
    delete env.MISAKANET_ENDPOINT;

    const install = runOfflineWith(home, env);
    assert.equal(install.status, 0, install.stdout + install.stderr);
    assert.match(install.stdout, /查不到 npm 上的最新版本/,
      `install must not consult the live npm registry:\n${install.stdout}`);

    const verify = runOfflineWith(home, env, '--verify');
    assert.equal(verify.status, 1, verify.stdout + verify.stderr);
    assert.match(verify.stdout, /端点不可达：https:\/\/misakanet\.org\/mcp/, verify.stdout);
    assert.doesNotMatch(verify.stdout, /端点可达/, verify.stdout);
    assert.match(verify.stdout, /查不到最新版本/, verify.stdout);

    const attempts = readFileSync(log, 'utf8').trim().split('\n');
    const blockedUrls = attempts.map((line) => {
      assert.ok(line.startsWith('blocked '),
        `only blocked attempts belong in the log: ${JSON.stringify(attempts)}`);
      return new URL(line.slice('blocked '.length));
    });
    assert.ok(blockedUrls.some((url) =>
      url.hostname === 'misakanet.org' && url.pathname === '/mcp'),
    `the default endpoint probe must be intercepted: ${JSON.stringify(attempts)}`);
    assert.ok(blockedUrls.some((url) =>
      url.hostname === 'registry.npmjs.org'
      && url.pathname === '/@misaka-net%2fmisakanet-setup/latest'),
    `the npm registry lookup must be intercepted: ${JSON.stringify(attempts)}`);

    const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
    assert.equal(claude.mcpServers.misakanet.url, 'https://misakanet.org/mcp',
      'the offline stub must not change the endpoint the installer writes');
  } finally {
    rmSync(home, { recursive: true, force: true });
    rmSync(logDir, { recursive: true, force: true });
  }
});

test('installs all three pieces for Claude Code and Codex', () => {
  const home = makeHome();
  const result = runOffline(home);
  assert.equal(result.status, 0, result.stdout + result.stderr);

  const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  assert.equal(claude.mcpServers.misakanet.url, 'https://misakanet.org/mcp');
  assert.equal(claude.mcpServers.misakanet.type, 'http');
  assert.ok(claude.mcpServers.existing, 'existing servers must survive');

  const settings = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  assert.ok(settings.hooks.Stop, "the user's own hooks must survive");
  const commands = Object.values(settings.hooks).flat().flatMap((e) => e.hooks.map((h) => h.command));
  assert.ok(commands.some((c) => c.includes('hook.mjs') && c.endsWith('prompt')), commands.join('|'));
  assert.ok(commands.some((c) => c.includes('hook.mjs') && c.endsWith('failure')), commands.join('|'));

  assert.ok(existsSync(join(home, '.misakanet-agent', 'hook.mjs')), 'hook ships with the package');
  for (const rel of ['.claude/CLAUDE.md', '.codex/AGENTS.md']) {
    const text = readFileSync(join(home, rel), 'utf8');
    assert.match(text, /misakanet:start/);
    assert.match(text, /misakanet_search/);
  }
  const toml = readFileSync(join(home, '.codex', 'config.toml'), 'utf8');
  assert.match(toml, /\[mcp_servers\.misakanet\]/);
  assert.match(toml, /experimental_use_rmcp_client = true/);
  // the top-level key must precede the first table, or TOML scopes it to that table
  assert.ok(toml.indexOf('experimental_use_rmcp_client') < toml.indexOf('[mcp_servers.'), toml);
  assert.match(toml, /\[mcp_servers\.context7\]/, 'existing servers must survive');
});

test('is idempotent: a second run changes nothing', () => {
  // Scope, stated because this test was mistaken for full coverage (#3776): `runOffline` passes
  // `--no-register`, so ensureIdentity() never runs, no client id is ever minted and no config ever
  // receives `X-MisakaNet-Client`. It proves the rules blocks and the MCP entry are stable; it
  // cannot see the header drift that made a *registering* re-run rewrite every file. The two tests
  // below cover that path — offline with a seeded token, and the full registration chain.
  const home = makeHome();
  runOffline(home);
  const first = snapshot(home);
  const second = runOffline(home);
  assert.equal(second.status, 0);
  assert.deepEqual(snapshot(home), first, 'second run must be a no-op');
  assert.match(second.stdout, /无改动|已存在/, second.stdout);
});

test('a re-run with no id keeps the header the configs already declare (issue #3772)', () => {
  // The measured failure: run 1 mints/receives `setup-fixed-0001`, writes it into every config and
  // does not persist it anywhere else; run 2 has no explicit id and no state file, so the old
  // mcpHeaders() omitted the header, every entry compared unequal, and all five files were
  // rewritten — the header silently deleted while run 2 still reported success.
  const home = makeHeaderHome();
  const first = run(home, '--only', 'claude,codex,hermes,openclaw,cursor,mcode', '--client-id', 'setup-fixed-0001');
  assert.equal(first.status, 0, first.stdout + first.stderr);

  // One target per syntax: JSON, TOML (inline table), YAML, and a plugin manifest. A missed call
  // site shows up as exactly one of these missing, which is why they are asserted one by one.
  const files = {
    claude: '.claude.json',
    codex: '.codex/config.toml',
    hermes: '.hermes/config.yaml',
    openclaw: '.openclaw/openclaw.json',
    cursor: '.cursor/mcp.json',
    mcode: '.minimax/plugins/misakanet/.claude-plugin/plugin.json',
  };
  for (const [agent, rel] of Object.entries(files)) {
    assert.match(readFileSync(join(home, rel), 'utf8'),
      /X-MisakaNet-Client["']?\s*[:=]\s*["']?setup-fixed-0001/,
      `${agent}: the first run must write the explicit id into ${rel}`);
  }

  const before = snapshot(home);
  // No --client-id this time. The only remaining source is the header already in each file, and
  // the first target to read one must hand it to the rest (one machine, one identity).
  // mcode first this time: the adoption has to work from *its* manifest too, not only from
  // whichever file happened to be read first. (A target that drops the header is caught either way,
  // but only the order makes each one prove it can be the first reader.)
  const second = run(home, '--only', 'mcode,claude,codex,hermes,openclaw,cursor');
  assert.equal(second.status, 0, second.stdout + second.stderr);
  assert.deepEqual(snapshot(home), before, 'a re-run with no id must be byte-identical');
  assert.match(second.stdout, /本次实际写入 0 个文件/,
    'the count line must be printed even when it is 0 (#3775)');
  assert.ok(second.stdout.includes('这台机器的身份编号是 setup-fixed-0001'),
    'the adopted id is reported instead of being buried in a config (#3772)');

  // #3775's boundary: the line is install-mode progress, so `--dry-run` keeps saying "nothing
  // written" in its own words rather than restating a 0 that was never attempted.
  const dry = run(home, '--only', 'cursor', '--dry-run');
  assert.doesNotMatch(dry.stdout, /本次实际写入/);
});

test('a registering re-run reuses the minted id and writes nothing (issues #3772, #3776)', async () => {
  // The full chain: registration mints `setup-<uuid>` (the one source no offline test can reach),
  // the id reaches all configs, and the second run — whose ensureIdentity() returns early because
  // the token exists — must recover that id from the config it is about to rewrite instead of
  // deleting the header and reporting every file as fresh.
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] }
        : payload.params?.name === 'misakanet_register'
          ? { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK }
          : { results: [{ id: 'stub', type: 'lesson' }] };
      const reply = JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } });
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(reply);
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  const env = childEnv({ MISAKANET_ENDPOINT: url });

  try {
    const home = makeHome();
    const first = await runAsync(home, env);
    assert.equal(first.status, 0, first.stdout + first.stderr);

    const minted = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'))
      .mcpServers.misakanet.headers['X-MisakaNet-Client'];
    assert.match(minted, /^setup-/, 'the first run mints the identity it declares');
    assert.ok(readFileSync(join(home, '.codex', 'config.toml'), 'utf8')
      .includes(`X-MisakaNet-Client = "${minted}"`), 'both targets start out agreeing');

    const before = snapshot(home);
    const second = await runAsync(home, env);
    assert.equal(second.status, 0, second.stdout + second.stderr);
    assert.deepEqual(snapshot(home), before,
      'a registering re-run must not rewrite a single file');
    assert.match(second.stdout, /本次实际写入 0 个文件/, second.stdout);
    assert.ok(second.stdout.includes(`这台机器的身份编号是 ${minted}`),
      'the reused identity is still reported to the user');
  } finally {
    server.close();
  }
});

// ── the machine identity on the *registering* path (issue #3832) ──────────────────────────
// Both tests below deliberately avoid `runOffline()`: `--no-register` skips ensureIdentity()
// entirely, so it can never reach either hole. A seeded token keeps them off the network while
// still running the real code path (a token already on the machine is the case both holes start
// from), and the dead endpoint covers the failed-registration half.
const CLIENT_ID_FILE = '.misakanet-agent/client_id';

test('a seeded token still gets a declared identity on a target installed for the first time (#3832)', () => {
  // Hole 1: ensureIdentity() returned immediately when the token existed, so it never set
  // `knownClientId`; the npm installer persists nothing; and adoptExistingClientId() only runs for
  // the file it is about to rewrite. A machine that installed one target before therefore wrote
  // its *next* target's config with no `X-MisakaNet-Client` at all — invisible in the statistics.
  const home = makeHome();
  // Claude was configured earlier by an installer that never persisted an id: the only declaration
  // of this machine's identity is the header already inside its config.
  const seeded = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  seeded.mcpServers.misakanet = {
    type: 'http',
    url: 'https://misakanet.org/mcp',
    headers: { 'X-MisakaNet-Client': 'setup-already-here-01', 'X-MisakaNet-Agent': 'claude-code' },
  };
  writeFileSync(join(home, '.claude.json'), `${JSON.stringify(seeded, null, 2)}\n`);
  mkdirSync(join(home, '.minimax'), { recursive: true });
  mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
  writeFileSync(join(home, '.misakanet-agent', 'token'), `${TOKEN_SHAPE_OK}\n`);

  const result = run(home, '--only', 'mcode');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  const plugin = JSON.parse(readFileSync(join(home, MCODE_PLUGIN), 'utf8'));
  assert.equal(plugin.mcpServers.misakanet.headers['X-MisakaNet-Client'], 'setup-already-here-01',
    'the identity another config on this machine already declares must be adopted, not dropped');
  assert.ok(!existsSync(join(home, CLIENT_ID_FILE)),
    'an adopted identity needs no new state file — the config it came from is the record');
});

test('a seeded token with no identity anywhere mints one and pins it (#3832)', () => {
  // The other half of hole 1: nothing on the machine declares an id, so the run has to mint one.
  // Minting it into the config *and* into `<stateDir>/client_id` is what makes the next run
  // agree instead of minting again.
  const home = makeMcodeHome();
  try {
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(join(home, '.misakanet-agent', 'token'), `${TOKEN_SHAPE_OK}\n`);

    // The manifest must name the file this run is about to create — the preview is a promise.
    const listed = run(home, '--only', 'mcode', '--list-writes');
    assert.equal(listed.status, 0, listed.stdout + listed.stderr);
    assert.ok(listed.stdout.replaceAll('\\', '/').includes('.misakanet-agent/client_id'),
      `--list-writes must name the identity file it will create:\n${listed.stdout}`);

    const first = run(home, '--only', 'mcode');
    assert.equal(first.status, 0, first.stdout + first.stderr);
    const minted = readFileSync(join(home, CLIENT_ID_FILE), 'utf8').trim();
    assert.match(minted, /^setup-/, 'a minted pseudonym is what the identity file holds');
    assert.equal(JSON.parse(readFileSync(join(home, MCODE_PLUGIN), 'utf8'))
      .mcpServers.misakanet.headers['X-MisakaNet-Client'], minted,
    'the manifest declares the id the state file pins');

    const before = snapshot(home);
    const second = run(home, '--only', 'mcode');
    assert.equal(second.status, 0, second.stdout + second.stderr);
    assert.deepEqual(snapshot(home), before, 'the pinned id makes the second run a no-op');
    assert.match(second.stdout, /本次实际写入 0 个文件/, second.stdout);
    assert.ok(second.stdout.includes(`这台机器的身份编号是 ${minted}`), second.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('a failed registration keeps one identity across re-runs (#3832)', () => {
  // Hole 2: the minted id was held only in memory, so every re-run minted a new one, rewrote the
  // user's config with it and left a backup behind. The failure path is exactly the path the
  // installer tells the user to walk ("稍后重跑本命令就能拿到 token").
  const home = makeMcodeHome();
  try {
    // run(): the endpoint is dead on purpose, so registration fails the way a blocked network does.
    const first = run(home, '--only', 'mcode');
    assert.match(first.stdout, /匿名注册没成功/, first.stdout);
    const id = readFileSync(join(home, CLIENT_ID_FILE), 'utf8').trim();
    assert.match(id, /^setup-/);
    assert.equal(JSON.parse(readFileSync(join(home, MCODE_PLUGIN), 'utf8'))
      .mcpServers.misakanet.headers['X-MisakaNet-Client'], id,
    'the config that was written declares the id the failed run pinned');
    assert.ok(first.stdout.includes(`这台机器的身份编号是 ${id}`),
      'the id is shown, because the user is the one who will re-run');

    const before = snapshot(home);
    const second = run(home, '--only', 'mcode');
    assert.equal(second.status, 0, second.stdout + second.stderr);
    assert.equal(readFileSync(join(home, CLIENT_ID_FILE), 'utf8').trim(), id,
      'a second failed registration must not mint a new identity');
    assert.deepEqual(snapshot(home), before, 'and must not rewrite a single file');
    assert.match(second.stdout, /本次实际写入 0 个文件/, second.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('dry-run writes nothing at all', () => {
  const home = makeHome();
  const before = snapshot(home);
  const result = runOffline(home, '--dry-run');
  assert.equal(result.status, 0);
  assert.deepEqual(snapshot(home), before);
  assert.ok(!existsSync(join(home, '.misakanet-agent')), 'dry-run must not create state');
});

test('uninstall restores the original config', () => {
  const home = makeHome();
  runOffline(home);
  const result = runOffline(home, '--uninstall');
  assert.equal(result.status, 0, result.stdout + result.stderr);

  const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  assert.deepEqual(claude.mcpServers, { existing: { type: 'http', url: 'https://x' } });

  const settings = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  assert.deepEqual(Object.keys(settings.hooks), ['Stop'], 'empty event keys must not be left behind');
  assert.ok(!readFileSync(join(home, '.codex', 'config.toml'), 'utf8').includes('misakanet'));
  assert.ok(!existsSync(join(home, '.claude', 'CLAUDE.md')), 'a file created only for our block should go');
  assert.ok(!existsSync(join(home, '.misakanet-agent')), 'state directory removed');
});

// ── uninstall on a *bare* home: the case every earlier test missed ────────────────────────
// `makeHome()` above gives the user their own `mcpServers` and `hooks.Stop`, so the containers our
// install writes into already existed and removing only our leaves looked like a full restore.
// On a bare home the leaves left containers behind: `{}` came back as `{"mcpServers": {}}`,
// `{"hooks": {}, "permissions": {"allow": []}}`, `{"mcp": {"servers": {}}}`, `{"servers": {}}`, and
// `model: x` grew a dangling `mcp_servers:` key. Found 2026-09-18 by the packaged-tarball e2e.
// The table below is per agent, and asserts the whole tree — the generic version of that finding.
const BARE_HOMES = {
  claude: (home) => {
    mkdirSync(join(home, '.claude'), { recursive: true });
    writeFileSync(join(home, '.claude.json'), '{}\n');
    writeFileSync(join(home, '.claude', 'settings.json'), '{}\n');
    writeFileSync(join(home, '.claude', 'CLAUDE.md'), '# mine\n');
  },
  codex: (home) => {
    mkdirSync(join(home, '.codex'), { recursive: true });
    writeFileSync(join(home, '.codex', 'config.toml'), 'model = "gpt-5"\n');
  },
  hermes: (home) => {
    mkdirSync(join(home, '.hermes'), { recursive: true });
    writeFileSync(join(home, '.hermes', 'config.yaml'), 'model: x\n');
  },
  openclaw: (home) => {
    mkdirSync(join(home, '.openclaw', 'workspace'), { recursive: true });
    writeFileSync(join(home, '.openclaw', 'openclaw.json'), '{}\n');
  },
  codewhale: (home) => {
    mkdirSync(join(home, '.codewhale'), { recursive: true });
    writeFileSync(join(home, '.codewhale', 'mcp.json'), '{}\n');
  },
  cursor: (home) => {
    mkdirSync(join(home, '.cursor'), { recursive: true });
    writeFileSync(join(home, '.cursor', 'mcp.json'), '{}\n');
  },
  gemini: (home) => {
    mkdirSync(join(home, '.gemini'), { recursive: true });
    writeFileSync(join(home, '.gemini', 'settings.json'), '{}\n');
  },
  copilot: (home) => {
    mkdirSync(join(home, '.copilot'), { recursive: true });
    writeFileSync(join(home, '.copilot', 'mcp-config.json'), '{}\n');
  },
  opencode: (home) => {
    mkdirSync(join(home, '.config', 'opencode'), { recursive: true });
    writeFileSync(join(home, '.config', 'opencode', 'opencode.json'), '{}\n');
  },
  kiro: (home) => {
    mkdirSync(join(home, '.kiro', 'settings'), { recursive: true });
    writeFileSync(join(home, '.kiro', 'settings', 'mcp.json'), '{}\n');
  },
  cline: (home) => {
    mkdirSync(join(home, '.cline', 'data', 'settings'), { recursive: true });
    writeFileSync(join(home, '.cline', 'data', 'settings', 'cline_mcp_settings.json'), '{}\n');
  },
  pi: (home) => {
    mkdirSync(join(home, '.pi', 'agent'), { recursive: true });
    writeFileSync(join(home, '.pi', 'agent', 'mcp.json'), '{}\n');
  },
};

/**
 * The writable clients whose whole install is one MCP entry in one JSON file (the print-only targets
 * are asserted separately below: they write nothing).
 *
 * Every `container` and `urlField` here comes from that vendor's own documentation, and they differ
 * on purpose: Gemini CLI's remote field is `httpUrl` (its `url` means SSE), OpenCode nests under
 * `mcp` rather than `mcpServers`, Copilot CLI needs `type: "http"`, OpenCode `type: "remote"`, while
 * Cursor and Kiro take a bare `url`. A wrong key here is a **silent** failure — the server simply
 * never appears — so the shape is asserted per client rather than assumed.
 */
const MCP_ONLY_SHAPES = [
  { agent: 'cursor', label: 'Cursor', rel: '.cursor/mcp.json', container: 'mcpServers', urlField: 'url' },
  { agent: 'gemini', label: 'Gemini CLI', rel: '.gemini/settings.json', container: 'mcpServers', urlField: 'httpUrl' },
  { agent: 'copilot', label: 'Copilot CLI', rel: '.copilot/mcp-config.json', container: 'mcpServers', urlField: 'url', type: 'http' },
  { agent: 'opencode', label: 'OpenCode', rel: '.config/opencode/opencode.json', container: 'mcp', urlField: 'url', type: 'remote' },
  { agent: 'kiro', label: 'Kiro', rel: '.kiro/settings/mcp.json', container: 'mcpServers', urlField: 'url' },
  // Cline CLI's own settings file (docs.cline.bot/mcp/configuring-mcp-servers): remote entry is
  // `{ "type": "streamableHttp", "url", "headers" }`, container `mcpServers`.
  { agent: 'cline', label: 'Cline', rel: '.cline/data/settings/cline_mcp_settings.json', container: 'mcpServers', urlField: 'url', type: 'streamableHttp' },
  // Pi 1.x native MCP (docs/mcp.md, docs/configuration.md): <agent-dir>/mcp.json (default
  // ~/.pi/agent), container mcpServers, HTTP entry `url` + `headers`; `type` is optional.
  { agent: 'pi', label: 'Pi', rel: '.pi/agent/mcp.json', container: 'mcpServers', urlField: 'url' },
];

for (const shape of MCP_ONLY_SHAPES) {
  test(`${shape.agent}: writes the entry that client's own docs show, and only that`, () => {
    const home = mkdtempSync(join(tmpdir(), `mn-shape-${shape.agent}-`));
    try {
      mkdirSync(join(home, dirname(shape.rel)), { recursive: true });
      writeFileSync(join(home, shape.rel), JSON.stringify({ [shape.container]: { existing: { url: 'https://x' } } }));
      const first = runOffline(home, '--only', shape.agent);
      assert.equal(first.status, 0, first.stdout + first.stderr);

      const cfg = JSON.parse(readFileSync(join(home, shape.rel), 'utf8'));
      const entry = cfg[shape.container].misakanet;
      assert.ok(entry, `${shape.container}.misakanet must exist: ${JSON.stringify(cfg)}`);
      assert.equal(entry[shape.urlField], 'https://misakanet.org/mcp',
        `${shape.agent} documents ${shape.urlField} as its remote field`);
      assert.equal(entry.headers['X-MisakaNet-Agent'], shape.agent);
      assert.ok(cfg[shape.container].existing, 'the user\'s own servers must survive');
      if (shape.type) assert.equal(entry.type, shape.type);
      else assert.equal(entry.type, undefined,
        `${shape.agent} documents no type key, and adding one is not harmless`);

      // No behaviour layer is written for any of them, and the output says so.
      assert.match(first.stdout, new RegExp(`${shape.label}：没有规则块与钩子`), first.stdout);

      // Snapshot *before* the second run: comparing the file with itself after it would pass no
      // matter what the second run did (the first version of this test did exactly that).
      const afterFirst = readFileSync(join(home, shape.rel), 'utf8');
      const second = runOffline(home, '--only', shape.agent);
      assert.match(second.stdout, /无改动/, second.stdout);
      assert.equal(readFileSync(join(home, shape.rel), 'utf8'), afterFirst,
        'a second run must not rewrite the file — byte drift is invisible to every other check');
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  });
}

// Pi merges into a user-level file that commonly already holds `$schema` and another MCP server
// (e.g. roboguide). Keep both, write the four X-MisakaNet-* hints, and leave the rest alone on
// uninstall — the generic shape loop above covers only a synthetic `existing` entry.
test('pi: merges into an existing roboguide config, verifies the entry, and uninstalls only ours', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-pi-'));
  try {
    mkdirSync(join(home, '.pi', 'agent'), { recursive: true });
    const cfgPath = join(home, '.pi', 'agent', 'mcp.json');
    const original = {
      $schema: 'https://pi.dev/schemas/mcp.schema.json',
      mcpServers: {
        roboguide: { command: 'python', args: ['server.py'], env: { RG_ALLOW_WRITES: '0' } },
      },
    };
    writeFileSync(cfgPath, `${JSON.stringify(original, null, 2)}\n`);
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(join(home, '.misakanet-agent', 'client_id'), 'setup-pi-worker-0001\n');

    const install = runOffline(home, '--only', 'pi');
    assert.equal(install.status, 0, install.stdout + install.stderr);
    assert.match(install.stdout, /Pi：注册 MCP/, install.stdout);
    assert.match(install.stdout, /\/reload|重启 Pi/, install.stdout);
    const cfg = JSON.parse(readFileSync(cfgPath, 'utf8'));
    assert.equal(cfg.$schema, original.$schema, 'an existing $schema must survive');
    assert.deepEqual(cfg.mcpServers.roboguide, original.mcpServers.roboguide,
      'an existing MCP server must survive');
    const entry = cfg.mcpServers.misakanet;
    assert.equal(entry.url, 'https://misakanet.org/mcp');
    assert.equal(entry.type, undefined, 'Pi selects HTTP from `url`; no type key');
    assert.equal(entry.headers['X-MisakaNet-Client'], 'setup-pi-worker-0001');
    assert.equal(entry.headers['X-MisakaNet-Agent'], 'pi');
    assert.ok(entry.headers['X-MisakaNet-Os']);
    assert.ok(entry.headers['X-MisakaNet-Version']);

    // Keep the verification offline too: dead loopback endpoint + dead registry, and only assert
    // the per-client integrity lines (the availability verdict is expected to be NOT READY).
    const verify = runOfflineWith(home, childEnv({
      MISAKANET_ENDPOINT: OFFLINE,
      MISAKANET_REGISTRY_URL: 'http://127.0.0.1:9/latest',
      MISAKANET_PROBE_TIMEOUT_MS: '500',
    }), '--only', 'pi', '--verify');
    assert.match(verify.stdout, /Pi：就绪/, verify.stdout);
    assert.match(verify.stdout, /Pi：MCP 已注册/, verify.stdout);

    const removed = runOffline(home, '--only', 'pi', '--uninstall');
    assert.equal(removed.status, 0, removed.stdout + removed.stderr);
    assert.deepEqual(JSON.parse(readFileSync(cfgPath, 'utf8')), original,
      'uninstall must restore the original config exactly, keeping roboguide and $schema');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

/**
 * The print-only clients: their install is a precise snippet, never a file write (VS Code's format
 * is mid-migration, Windsurf's path is build/platform-specific behind a discovery switch, Continue's
 * config is YAML, Zed's is JSONC at a platform-specific path). Each `need` the exact snippet; each
 * must leave every client file untouched. Same contract the Cindy target is held to.
 */
const PRINT_ONLY_SHAPES = [
  { agent: 'vscode', label: 'VS Code (Copilot)', dir: '.vscode', marker: /"servers"/ },
  { agent: 'windsurf', label: 'Windsurf', dir: '.codeium', marker: /serverUrl/ },
  { agent: 'continue', label: 'Continue', dir: '.continue', marker: /streamable-http/ },
  { agent: 'zed', label: 'Zed', dir: '.config/zed', marker: /context_servers/ },
];

for (const shape of PRINT_ONLY_SHAPES) {
  test(`${shape.agent}: print-only — writes no client config, prints the exact snippet`, () => {
    const home = mkdtempSync(join(tmpdir(), `mn-print-${shape.agent}-`));
    try {
      mkdirSync(join(home, shape.dir), { recursive: true });
      const install = runOffline(home, '--only', shape.agent);
      assert.equal(install.status, 0, install.stdout + install.stderr);

      // Nothing outside the installer's own state directory may be written.
      const written = Object.keys(snapshot(home)).filter((p) => !p.includes('.misakanet-agent'));
      assert.deepEqual(written, [],
        `${shape.agent} is print-only, so it must not write a client file: ${written.join(', ')}`);

      // The snippet and its host are printed, and the run says it wrote nothing.
      assert.ok(install.stdout.includes(`${shape.label}：安装器只打印配置`),
        `the manual step must name ${shape.label} and that it writes nothing:\n${install.stdout}`);
      assert.match(install.stdout, shape.marker, `the printed snippet must show ${shape.marker}`);

      // --verify cannot read a file it never wrote, so it says 「查不了」 and exits 2 (a machine it
      // could not read), not 0 (ready) and not 1 (a failed install).
      const verify = run(home, '--only', shape.agent, '--verify');
      assert.equal(verify.status, 2, verify.stdout + verify.stderr);
      assert.match(verify.stdout, /查不了/, verify.stdout);
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  });
}

// P1 regression (found on the new-user journey): `--list-writes` runs every path through the token
// redactor, whose `mcp_[A-Za-z0-9_-]{8,}` also matched the `mcp_settings` inside Cline's real file
// name — so the preview printed `cline_<REDACTED>.json`, a path the user could not act on. The
// redaction threshold is now `{20,}` (the same shape real tokens are validated against), which
// redacts tokens but leaves the filename intact.
test('--list-writes keeps the Cline settings filename (token redaction must not eat cline_mcp_settings.json)', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-listwrites-cline-'));
  try {
    BARE_HOMES.cline(home);
    const out = run(home, '--list-writes');
    assert.equal(out.status, 0, out.stdout + out.stderr);
    assert.match(out.stdout, /cline_mcp_settings\.json/,
      'the Cline config path must survive redaction in --list-writes:\n' + out.stdout);
    assert.doesNotMatch(out.stdout, /cline_<REDACTED>/,
      'the mcp_ token redaction must not redact the Cline config filename:\n' + out.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

function makeCursorHome() {
  const home = mkdtempSync(join(tmpdir(), 'mn-cursor-'));
  mkdirSync(join(home, '.cursor'), { recursive: true });
  writeFileSync(join(home, '.cursor', 'mcp.json'),
    JSON.stringify({ mcpServers: { existing: { url: 'https://x' } } }));
  return home;
}

/** The tree without the documented `.misakanet.bak` safety copies (`--uninstall` keeps them). */
const withoutBackups = (tree) => Object.fromEntries(
  Object.entries(tree).filter(([rel]) => !rel.includes('.misakanet.bak')));

for (const [agent, build] of Object.entries(BARE_HOMES)) {
  test(`uninstall: a bare ${agent} home comes back as it was`, () => {
    const home = mkdtempSync(join(tmpdir(), `mn-bare-${agent}-`));
    try {
      build(home);
      const before = snapshot(home);
      const install = runOffline(home, '--only', agent);
      assert.equal(install.status, 0, install.stdout + install.stderr);
      const removed = runOffline(home, '--only', agent, '--uninstall');
      assert.equal(removed.status, 0, removed.stdout + removed.stderr);

      const after = withoutBackups(snapshot(home));
      assert.deepEqual(after, before,
        `--uninstall must hand a bare home back exactly; left: ${JSON.stringify(after)}`);
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  });
}

// The counter-proof for the pruning above: it must not eat a container the user filled themselves.
test('uninstall: a home with the user\'s own servers and keys keeps all of them', () => {
  const home = makeHome();
  const json = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  json.myOwnKey = { keep: true };
  writeFileSync(join(home, '.claude.json'), `${JSON.stringify(json, null, 2)}\n`);
  const settings = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  settings.permissions = { allow: ['Bash(git status)'] };
  writeFileSync(join(home, '.claude', 'settings.json'), `${JSON.stringify(settings, null, 2)}\n`);

  try {
    assert.equal(runOffline(home).status, 0);
    assert.equal(runOffline(home, '--uninstall').status, 0);

    const after = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
    assert.deepEqual(after.myOwnKey, { keep: true }, 'a top-level key of theirs must survive');
    assert.deepEqual(after.mcpServers, { existing: { type: 'http', url: 'https://x' } },
      'their own MCP server must survive, and the container must stay because it is not empty');
    const afterSettings = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
    assert.deepEqual(afterSettings.permissions.allow, ['Bash(git status)'],
      'their own permission grants must survive');
    assert.ok(JSON.stringify(afterSettings).includes('my-hook.mjs') || afterSettings.hooks.Stop,
      'their own hook must survive');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify fails clearly when nothing is installed, and says what to do', () => {
  const home = makeHome();
  const result = run(home, '--verify');
  assert.equal(result.status, 1, 'an unconfigured home must not report READY');
  assert.match(result.stdout, /NOT READY/);
  assert.match(result.stdout, /端点不可达|缺失|没装/);
});

test('verify: a stale ~/.claude directory is not a reason to report a missing hook (#3699)', () => {
  const home = makeHome({ claude: false, codex: false });
  try {
    // A leftover directory from an earlier experiment; no ~/.claude.json, so Claude Code is not in
    // use on this machine.
    mkdirSync(join(home, '.claude'), { recursive: true });
    writeFileSync(join(home, '.claude', 'settings.json'), '{}');
    mkdirSync(join(home, '.openclaw'), { recursive: true });
    writeFileSync(join(home, '.openclaw', 'openclaw.json'), JSON.stringify({ mcp: { servers: {} } }));
    const result = run(home, '--verify');
    assert.ok(!/自动沉淀钩子/.test(result.stdout), result.stdout);
    assert.ok(!/只读 MCP 工具没有放行/.test(result.stdout), result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify: a real ~/.claude.json still checks the hook (#3699)', () => {
  const home = makeHome();
  try {
    const result = run(home, '--verify');
    assert.match(result.stdout, /自动沉淀钩子：缺失/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify passes once installed, against a reachable endpoint', async () => {
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      // tools/list is the handshake the verify probe uses now; it answers with plain fields and
      // no content array, which is the shape the old unwrapping threw on.
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] }
        : payload.params?.name === 'misakanet_register'
          ? { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK }
          : { results: [{ id: 'stub', type: 'lesson' }] };
      const reply = JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } });
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(reply);
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;

  try {
    const home = makeHome();
    const install = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }));
    assert.equal(install.status, 0, install.stdout + install.stderr);

    // the token must reach the config; a token is what unlocks the write path (reads are not
    // metered since 2026-09-18)
    const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
    assert.equal(claude.mcpServers.misakanet.url, url, 'the CLI honours MISAKANET_ENDPOINT');
    assert.equal(claude.mcpServers.misakanet.headers.Authorization, `Bearer ${TOKEN_SHAPE_OK}`);
    const toml = readFileSync(join(home, '.codex', 'config.toml'), 'utf8');
    // One inline table, not "the line looks exactly like this": the entry grew the hint headers, and
    // a second `http_headers` line would be a duplicate TOML key that kills the whole file.
    const headerLines = toml.split('\n').filter((l) => /^\s*http_headers\s*=/.test(l));
    assert.equal(headerLines.length, 1, 'exactly one http_headers line:\n' + toml);
    assert.ok(headerLines[0].includes(`Authorization = "Bearer ${TOKEN_SHAPE_OK}"`),
      'the token must be inside that one table:\n' + toml);
    // The self-declared hints are the same story as the token: they reach the config, and the
    // minted client id is the one this run registered with.
    assert.equal(claude.mcpServers.misakanet.headers['X-MisakaNet-Agent'], 'claude-code');
    assert.match(claude.mcpServers.misakanet.headers['X-MisakaNet-Client'], /^setup-/,
      'the id this run minted must be the one the config declares');
    assert.ok(headerLines[0].includes(`X-MisakaNet-Client = "${claude.mcpServers.misakanet.headers['X-MisakaNet-Client']}"`),
      'codex must declare the same client id as Claude Code:\n' + toml);
    // A run that HAS a token must not claim it has none. The no-token note used to be pushed
    // unconditionally once the header list became one table (found 2026-09-19).
    assert.doesNotMatch(toml, /没有 token/, 'this run has a token, so that note is false:\n' + toml);

    const verify = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify');
    assert.equal(verify.status, 0, verify.stdout + verify.stderr);
    assert.match(verify.stdout, /READY/);
  } finally {
    server.close();
  }
});

// ── the gaps a real machine found (2026-10-23) ───────────────────────────────
//
// `--verify` had no row for codex or codewhale at all: a machine whose Codex entry pointed at
// `https://BROKEN.invalid/mcp` and whose rules block had lost its markers still reported READY
// with exit code 0, while `--report`'s `detected-agents` listed both as present — so a machine
// that was 100% unusable passed the CI gate. The gate was effective for every other target
// (deleting Claude's entry made it NOT READY), so the hole was exactly these two.
//
// And "the entry exists" was the whole of the endpoint check: an entry pointing at a dead URL was
// reported as `✓ MCP 已注册（https://BROKEN.invalid/mcp）` — a green tick next to a URL nobody can
// reach, with the dead URL printed after it.

test('verify: a codex pointing at a dead endpoint is NOT READY, even when the endpoint works', async () => {
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] }
        : payload.params?.name === 'misakanet_register'
          ? { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK }
          : { results: [{ id: 'stub', type: 'lesson' }] };
      const reply = JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } });
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(reply);
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  try {
    const home = makeHome();
    const install = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }));
    assert.equal(install.status, 0, install.stdout + install.stderr);

    // The machine is installed and its endpoint answers. Break Codex — and only Codex.
    const tomlPath = join(home, '.codex', 'config.toml');
    writeFileSync(tomlPath, readFileSync(tomlPath, 'utf8')
      .replace(`url = "${url}"`, 'url = "https://BROKEN.invalid/mcp"'));

    const verify = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify');
    assert.equal(verify.status, 1, 'a broken codex must not report READY:\n' + verify.stdout);
    assert.match(verify.stdout, /端点不对/, 'the item must name the endpoint:\n' + verify.stdout);
    assert.match(verify.stdout, /Codex/, 'and it must say whose entry it is:\n' + verify.stdout);

    // The CI form must refuse to pass it too.
    const strict = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--report', '--strict');
    assert.equal(strict.status, 1, '--report --strict must fail a broken codex:\n' + strict.stdout);
    assert.match(strict.stdout, /NOT READY/);
  } finally {
    server.close();
  }
});

test('verify: a codex whose rules block lost its markers is NOT READY', () => {
  const home = makeHome();
  run(home, '--no-register');
  const rules = join(home, '.codex', 'AGENTS.md');
  const text = readFileSync(rules, 'utf8');
  writeFileSync(rules, text.replace('<!-- misakanet:start -->\n', '').replace('<!-- misakanet:end -->\n', ''));

  const verify = run(home, '--verify');
  assert.match(verify.stdout, /Codex：规则块没装/,
    'a rules block without its markers is not installed:\n' + verify.stdout);
});

test('verify: an entry pointing at a foreign URL is never a green tick', () => {
  const home = makeHome();
  mkdirSync(join(home, '.cursor'), { recursive: true });
  writeFileSync(join(home, '.cursor', 'mcp.json'), JSON.stringify({
    mcpServers: { misakanet: { url: 'https://BROKEN.invalid/mcp' } },
  }));

  const verify = run(home, '--verify');
  assert.doesNotMatch(verify.stdout, /BROKEN\.invalid[\s\S]*?✓/,
    'a dead URL must not be reported as registered:\n' + verify.stdout);
  assert.match(verify.stdout, /端点不对/, 'and the reason must be named:\n' + verify.stdout);
});

test('install: a rules block that lost its markers is repaired, not duplicated', () => {
  const home = makeHome();
  run(home, '--no-register');
  const rules = join(home, '.codex', 'AGENTS.md');
  const text = readFileSync(rules, 'utf8');
  writeFileSync(rules, text.replace('<!-- misakanet:start -->\n', '').replace('<!-- misakanet:end -->\n', ''));

  run(home, '--no-register');
  const after = readFileSync(rules, 'utf8');
  const copies = (after.match(/调用规则（按顺序照做）/g) || []).length;
  assert.equal(copies, 1, 'the rules must appear once, not twice:\n' + after);
  assert.match(after, /<!-- misakanet:start -->/, 'and the markers must be back:\n' + after);
});

test('uninstall: takes back a rules block whose markers are gone', () => {
  const home = makeHome();
  run(home, '--no-register');
  const rules = join(home, '.codex', 'AGENTS.md');
  const text = readFileSync(rules, 'utf8');
  writeFileSync(rules, text.replace('<!-- misakanet:start -->\n', '').replace('<!-- misakanet:end -->\n', ''));

  run(home, '--uninstall');
  const after = existsSync(rules) ? readFileSync(rules, 'utf8') : '';
  assert.doesNotMatch(after, /调用规则（按顺序照做）/,
    'an unmarked copy of our own block must not survive the uninstall:\n' + after);
});

test('uninstall: removes the codex config.toml when our blocks were all it had', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-codex-only-'));
  mkdirSync(join(home, '.codex'), { recursive: true });
  try {
    run(home, '--only', 'codex', '--no-register');
    const toml = join(home, '.codex', 'config.toml');
    assert.ok(existsSync(toml), 'the install must have written the entry');

    run(home, '--uninstall');
    assert.ok(!existsSync(toml),
      'the entry must not survive the uninstall that removed it:\n'
      + (existsSync(toml) ? readFileSync(toml, 'utf8') : ''));
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('offline install still leaves a working read path and says so', () => {
  const home = makeHome();
  const result = run(home);
  assert.equal(result.status, 0);
  assert.match(result.stdout, /注册没成功|离线/, 'the user must be told, in plain words');
  assert.ok(!existsSync(join(home, '.misakanet-agent', 'token')), 'no fake token');
  const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  const headers = claude.mcpServers.misakanet.headers || {};
  assert.equal(headers.Authorization, undefined, 'no token => no Authorization header');
  assert.equal(headers['X-MisakaNet-Agent'], 'claude-code',
    'the self-declared hints are not credentials and are written anyway (analytics, 2026-09-18)');
  assert.equal(typeof headers['X-MisakaNet-Version'], 'string',
    'the installer knows its own version and writes it as a hint');
  assert.ok(headers['X-MisakaNet-Version'].length > 0, 'and it is not empty');
  assert.match(headers['X-MisakaNet-Os'], /^[a-z0-9]+\/[a-z0-9]+$/,
    'platform/arch, which is what the endpoint records');
});

test('a machine with no agents gets told what to do, and reports failure', () => {
  // The name was right and the assertion was wrong: this test pinned `status === 0`, i.e. exactly
  // the silent success it claims to prevent. Install mode had no `process.exit` at all, so
  // "nothing to install", "registration failed" and a clean install were indistinguishable, and
  // `npx … && echo ok` asserted a success that had not happened (reproduced 2026-09-17).
  const home = mkdtempSync(join(tmpdir(), 'mn-empty-'));
  try {
    const result = runOffline(home);
    assert.equal(result.status, 1, 'installing nothing must not report success');
    assert.match(result.stdout, /没检测到/, result.stdout);
    assert.match(result.stderr, /没有装上任何助手/, result.stderr);
    assert.ok(!existsSync(join(home, '.misakanet-agent')), 'nothing to configure, nothing to litter');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('the verification probe never forwards the stored token', async () => {
  // CodeQL js/file-access-to-http #268 was exactly this: read the token file, attach it to
  // a request. The probe does not need a credential, so it sends none - the token's job is
  // to be written into the agent's MCP config, which is file-to-file.
  const { createServer } = await import('node:http');
  const seen = [];
  const server = createServer((req, res) => {
    seen.push(req.headers.authorization || null);
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }] }
        : { results: [{ id: 'stub', type: 'lesson' }] };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;

  try {
    const home = makeHome();
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(join(home, '.misakanet-agent', 'token'), FILE_TOKEN);
    const result = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify');
    assert.equal(seen.length > 0, true, 'the verify probe must have been made');
    for (const header of seen) {
      assert.equal(header, null, `file token leaked to a custom endpoint: ${header}`);
    }
    assert.equal(result.status, 1, 'a home with no MCP entry still reports NOT READY');

    // ...and an exported token is not forwarded by the probe either (it is the agent's
    // MCP config that carries it, not this process).
    seen.length = 0;
    await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url, MISAKANET_TOKEN: EXPORTED_TOKEN }), '--verify');
    assert.equal(seen[0], null, `probe must stay anonymous, saw ${seen[0]}`);
  } finally {
    server.close();
  }
});

// ── OpenClaw (issue #1680) ──────────────────────────────────────────────────
// OpenClaw is configured by writing its own config file, the same way this installer already
// handles ~/.claude.json and ~/.codex/config.toml. It used to shell out to `openclaw mcp add`,
// which put the token in argv and tripped the plugin scanner's SHELL_INJECTION_PATTERN
// (alert #269, 2026-09-15); the tests below pin the property that replaced it.

function makeOpenclawHome() {
  const home = mkdtempSync(join(tmpdir(), 'mn-openclaw-'));
  mkdirSync(join(home, '.openclaw', 'workspace'), { recursive: true });
  writeFileSync(join(home, '.openclaw', 'openclaw.json'),
    JSON.stringify({ meta: { keep: true }, mcp: { servers: { other: { url: 'https://x' } } } }, null, 2));
  return home;
}

const readOpenclaw = (home) =>
  JSON.parse(readFileSync(join(home, '.openclaw', 'openclaw.json'), 'utf8'));

test('openclaw: dry-run says what it would write, and writes nothing', () => {
  const home = makeOpenclawHome();
  const before = snapshot(home);
  try {
    const result = runOffline(home, '--only', 'openclaw', '--dry-run');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, /OpenClaw：规则块 added/, result.stdout);
    assert.match(result.stdout, /OpenClaw：注册 MCP/, result.stdout);
    assert.deepEqual(snapshot(home), before, 'dry-run must write nothing');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// The precheck ("may I write here?") used to ask about `dirname(path)` exactly once, so a target
// whose *parent* did not exist yet — the normal state on a first install, because the installer is
// about to create that parent — came back ENOENT and was reported to the user as "这些文件改不了
// （只读或权限不足）". The agent was then skipped entirely (`continue`), so the MCP registration —
// which needs no workspace at all — never happened either, and the message blamed the user's
// permissions. `makeOpenclawHome()` always pre-creates `workspace/`, which is why no test caught it.
// Reproduced 2026-09-18 against the published 0.5.4 tarball.
test('openclaw: a home without a workspace directory is not reported as a permissions problem', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-openclaw-fresh-'));
  try {
    mkdirSync(join(home, '.openclaw'), { recursive: true });
    writeFileSync(join(home, '.openclaw', 'openclaw.json'),
      JSON.stringify({ mcp: { servers: {} } }, null, 2));

    const result = runOffline(home, '--only', 'openclaw');
    assert.doesNotMatch(result.stdout, /改不了/,
      'a directory the installer is about to create is not a permission problem');
    assert.equal(result.status, 0, result.stdout + result.stderr);

    // The truth about the missing workspace, and no invented one: the MCP entry lands, the rules
    // block waits for openclaw to create its own workspace.
    assert.match(result.stdout, /找不到 workspace/, result.stdout);
    const cfg = JSON.parse(readFileSync(join(home, '.openclaw', 'openclaw.json'), 'utf8'));
    assert.equal(cfg.mcp.servers.misakanet.url, 'https://misakanet.org/mcp');
    assert.ok(!existsSync(join(home, '.openclaw', 'workspace')),
      'the installer must not fabricate a workspace it did not find');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// The counter-proof for the test above: the walk-up must not turn the precheck into a rubber stamp.
// A genuinely unwritable directory is still reported, and the file it protects is untouched.
test('openclaw: an unwritable config directory is still refused, and left untouched',
  { skip: process.platform === 'win32' || process.getuid?.() === 0 }, () => {
    const home = mkdtempSync(join(tmpdir(), 'mn-openclaw-ro-'));
    const cfg = join(home, '.openclaw', 'openclaw.json');
    try {
      mkdirSync(join(home, '.openclaw'), { recursive: true });
      writeFileSync(cfg, JSON.stringify({ mcp: { servers: {} } }, null, 2));
      const before = readFileSync(cfg, 'utf8');
      chmodSync(join(home, '.openclaw'), 0o500);
      try {
        const result = runOffline(home, '--only', 'openclaw');
        assert.match(result.stdout, /这些文件改不了/, result.stdout);
        assert.equal(result.status, 1, 'nothing was installed, so this is not success');
        assert.equal(readFileSync(cfg, 'utf8'), before, 'the refusal must come before any write');
        assert.ok(!existsSync(join(home, '.openclaw', 'openclaw.json.misakanet-tmp')),
          'and it must not leave a temp file behind');
      } finally {
        chmodSync(join(home, '.openclaw'), 0o700);
      }
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  });

test('cursor: writes the entry Cursor documents, and claims no behaviour layer', () => {
  const home = makeCursorHome();
  try {
    const result = runOffline(home, '--only', 'cursor');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, /Cursor：注册 MCP/, result.stdout);

    const cfg = JSON.parse(readFileSync(join(home, '.cursor', 'mcp.json'), 'utf8'));
    // Cursor's documented remote shape: url + headers, and deliberately no type/transport key
    // (that is the Claude Code entry's shape, not Cursor's — copying it is a silent no-op there).
    assert.equal(cfg.mcpServers.misakanet.url, 'https://misakanet.org/mcp');
    assert.equal(cfg.mcpServers.misakanet.type, undefined);
    assert.equal(cfg.mcpServers.misakanet.transport, undefined);
    assert.equal(cfg.mcpServers.misakanet.headers['X-MisakaNet-Agent'], 'cursor');
    assert.ok(cfg.mcpServers.existing, 'existing servers must survive');

    // The honesty half: no rules block exists for Cursor, and nothing may imply one was written.
    assert.match(result.stdout, /Cursor：没有规则块与钩子/, result.stdout);

    const report = runOffline(home, '--only', 'cursor', '--report');
    assert.match(report.stdout, /^detected-agents: \[cursor\]$/m, report.stdout);
    assert.match(report.stdout, /^install-scope: mcp-only$/m,
      `a Cursor install is an endpoint, not a behaviour layer: ${report.stdout}`);
    assert.match(report.stdout, /^hook: absent$/m,
      `no hook may be written for a machine whose agents cannot consume it: ${report.stdout}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('cursor: idempotent — a second run changes nothing', () => {
  const home = makeCursorHome();
  try {
    runOffline(home, '--only', 'cursor');
    const afterFirst = readFileSync(join(home, '.cursor', 'mcp.json'), 'utf8');
    const second = runOffline(home, '--only', 'cursor');
    assert.match(second.stdout, /Cursor：MCP 已注册（无改动）/, second.stdout);
    assert.equal(readFileSync(join(home, '.cursor', 'mcp.json'), 'utf8'), afterFirst,
      'a second run must not rewrite the file (byte drift is invisible to every other check)');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// ── MiniMax Code (mcode): a plugin directory, not a config file (issue #3777) ──────────────────
//
// mcode is the one target whose "MCP config" is not a user config file: it reads plugin directories,
// and `~/.minimax/config.yaml`'s `mcpServers` is ignored. So the assertions here are about a
// *directory* (the manifest mcode reads as source `LOCAL_CLAUDE`) plus the one rules file that gives
// it a behaviour layer — and about the two things that are absent on purpose: no hook, and no
// overwrite of a manifest that is not ours.
const MCODE_PLUGIN = '.minimax/plugins/misakanet/.claude-plugin/plugin.json';
const MCODE_RULES = '.minimax/AGENTS.md';

function makeMcodeHome() {
  const home = mkdtempSync(join(tmpdir(), 'mn-mcode-'));
  // Detection is "~/.minimax exists": the CLI's own directory, which the installer does not create
  // on a machine that does not have mcode.
  mkdirSync(join(home, '.minimax'), { recursive: true });
  return home;
}

test('mcode: writes the plugin manifest and the global rules block', () => {
  const home = makeMcodeHome();
  try {
    const result = runOffline(home, '--only', 'mcode');
    assert.equal(result.status, 0, result.stdout + result.stderr);

    const plugin = JSON.parse(readFileSync(join(home, MCODE_PLUGIN), 'utf8'));
    // The manifest shape is what mcode reads; `name` is also the installer's ownership marker.
    assert.equal(plugin.name, 'misakanet');
    assert.equal(typeof plugin.version, 'string', 'the installer version is recorded on the manifest');
    assert.equal(plugin.mcpServers.misakanet.type, 'http');
    assert.equal(plugin.mcpServers.misakanet.url, 'https://misakanet.org/mcp');
    assert.equal(plugin.mcpServers.misakanet.headers['X-MisakaNet-Agent'], 'mcode');

    const rules = readFileSync(join(home, MCODE_RULES), 'utf8');
    assert.match(rules, /<!-- misakanet:start -->/, 'the rules block must be marked for uninstall');
    assert.match(rules, /misakanet_search/, 'the block is what makes the agent search on its own');

    // The honesty half: mcode has no hook mechanism, and the run must say so instead of implying a
    // checkpoint was installed.
    assert.match(result.stdout, /没有 Claude Code 那种钩子/, result.stdout);
    // The two runtime facts a file cannot carry: the plugin-list criterion and the proxy caveat.
    assert.match(result.stdout, /mcode plugin list/, result.stdout);
    assert.match(result.stdout, /NODE_USE_ENV_PROXY=1/, result.stdout);
    assert.match(result.stdout, /LOCAL_PLUGIN_INSTALL_UNSUPPORTED/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: idempotent — a second run changes nothing, byte for byte', () => {
  const home = makeMcodeHome();
  try {
    assert.equal(runOffline(home, '--only', 'mcode').status, 0);
    const plugin = readFileSync(join(home, MCODE_PLUGIN), 'utf8');
    const rules = readFileSync(join(home, MCODE_RULES), 'utf8');

    const second = runOffline(home, '--only', 'mcode');
    assert.equal(second.status, 0, second.stdout + second.stderr);
    assert.match(second.stdout, /插件清单已是目标内容（无改动）/, second.stdout);
    assert.match(second.stdout, /规则块 unchanged/, second.stdout);
    assert.match(second.stdout, /本次实际写入 0 个文件/, second.stdout);
    assert.equal(readFileSync(join(home, MCODE_PLUGIN), 'utf8'), plugin);
    assert.equal(readFileSync(join(home, MCODE_RULES), 'utf8'), rules);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: --mcp-only writes the manifest and no rules block', () => {
  const home = makeMcodeHome();
  try {
    const result = runOffline(home, '--only', 'mcode', '--mcp-only');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.ok(existsSync(join(home, MCODE_PLUGIN)), 'tier ① is the plugin manifest');
    assert.ok(!existsSync(join(home, MCODE_RULES)), '--mcp-only must not write the rules block');
    assert.match(result.stdout, /规则块未写/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: --list-writes names both files, with the tiers they belong to', () => {
  const home = makeMcodeHome();
  try {
    const before = snapshot(home);
    const result = runOffline(home, '--list-writes', '--only', 'mcode');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.deepEqual(snapshot(home), before, '--list-writes must be a pure read');

    const rows = result.stdout.split('\n').filter((line) => line.startsWith('tier'));
    // The manifest prints the platform's own separators (Windows: `~\.minimax\...`); compare in
    // one dialect so a red test means "the path is wrong", not "the runner happens to be Windows".
    const posix = (text) => text.replaceAll('\\', '/');
    const pluginRow = rows.find((row) => posix(row).includes('.minimax/plugins/misakanet/.claude-plugin/plugin.json'));
    const rulesRow = rows.find((row) => posix(row).includes('.minimax/AGENTS.md'));
    assert.ok(pluginRow, `the plugin manifest is missing from the manifest:\n${result.stdout}`);
    assert.ok(rulesRow, `the rules file is missing from the manifest:\n${result.stdout}`);
    assert.ok(pluginRow.startsWith('tier1'), `the endpoint registration is tier ①: ${pluginRow}`);
    assert.ok(rulesRow.startsWith('tier2'), `the rules block is tier ②: ${rulesRow}`);
    // A permission to "add an MCP server" is not a permission to change behaviour, which is the
    // whole point of separating the tiers.
    assert.match(rulesRow, /规则块/, rulesRow);
    // mcode has no hook mechanism: tier ③ is the state directory, so the approval line must not
    // tell the operator they are approving hooks (#3777 follow-up).
    assert.doesNotMatch(result.stdout, /③ 装钩子/);
    assert.match(result.stdout, /③ 钩子\/状态目录/);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: --list-writes --mcp-only does not ask for the rules block', () => {
  const home = makeMcodeHome();
  try {
    const result = runOffline(home, '--list-writes', '--mcp-only', '--only', 'mcode');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    const rows = result.stdout.split('\n').filter((line) => line.startsWith('tier'));
    assert.ok(rows.some((row) => row.includes('plugin.json')), result.stdout);
    assert.ok(!rows.some((row) => row.includes('.minimax/AGENTS.md')),
      `--mcp-only must not ask for tier ②:\n${result.stdout}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// ── mcode: the data directory is resolved, never assumed (issue #3838) ────────────────────────
//
// Three layouts are real: `~/.minimax` (default), `~/.mavis` (an alias mcode's own runtime reads)
// and `$MINIMAX_DATA_DIR` (explicit override). The installer used to hardcode `~/.minimax` on every
// write, so on the other two it reported "写入插件清单" at a path the machine's mcode never reads —
// success reported, nothing installed.

test('mcode: MINIMAX_DATA_DIR decides where the plugin lands — and the report names that path', () => {
  // No `--home` on purpose: `MINIMAX_DATA_DIR` is mcode's own override and may point anywhere —
  // that branch only applies when the install addresses the real home, so this run fakes the real
  // home by exporting HOME/USERPROFILE (os.homedir() reads them) instead of sandboxing with
  // `--home`. Both directories are test-owned, so nothing on the real machine is touched.
  const home = mkdtempSync(join(tmpdir(), 'mn-mcode-home-'));
  const dataDir = mkdtempSync(join(tmpdir(), 'mn-mcode-data-'));
  try {
    // The decoy: the layout the old installer would have written to, which must stay untouched.
    mkdirSync(join(home, '.minimax'), { recursive: true });
    const env = childEnv({ HOME: home, USERPROFILE: home, MINIMAX_DATA_DIR: dataDir });
    delete env.MISAKANET_ENDPOINT;
    const result = spawnSync(process.execPath, cli('--no-register', '--only', 'mcode'),
      { encoding: 'utf8', env });
    assert.equal(result.status, 0, result.stdout + result.stderr);

    const plugin = join(dataDir, 'plugins', 'misakanet', '.claude-plugin', 'plugin.json');
    assert.ok(existsSync(plugin), `the plugin must land in MINIMAX_DATA_DIR:\n${result.stdout}`);
    assert.match(result.stdout, /写入插件清单/, result.stdout);
    assert.ok(result.stdout.includes(plugin),
      `the report must name the resolved path so the user can check it:\n${result.stdout}`);
    assert.ok(!existsSync(join(home, '.minimax', 'plugins')),
      'the default layout must stay untouched when MINIMAX_DATA_DIR points elsewhere');
    assert.ok(existsSync(join(dataDir, 'AGENTS.md')),
      'the rules block belongs to the same resolved data dir');
  } finally {
    rmSync(home, { recursive: true, force: true });
    rmSync(dataDir, { recursive: true, force: true });
  }
});

test('mcode: a --home sandbox ignores a MINIMAX_DATA_DIR that points outside it', () => {
  // The measured failure shape this pins is the dsh one (DSH_HOME, 2026-10-30): a run with
  // `--home <sandbox>` inherited a shell-exported config-dir var and wrote the user's real files
  // from inside the test suite.
  const home = makeMcodeHome();
  const outside = mkdtempSync(join(tmpdir(), 'mn-mcode-outside-'));
  try {
    const env = childEnv({ MINIMAX_DATA_DIR: outside });
    delete env.MISAKANET_ENDPOINT;
    const result = spawnSync(process.execPath,
      cli('--home', home, '--no-register', '--only', 'mcode'), { encoding: 'utf8', env });
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.ok(existsSync(join(home, MCODE_PLUGIN)), 'the sandbox keeps its own writes');
    assert.ok(!existsSync(join(outside, 'plugins')),
      `a sandbox run must not be redirected out of --home by an exported var:\n${result.stdout}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
    rmSync(outside, { recursive: true, force: true });
  }
});

test('mcode: a ~/.mavis layout is detected and installed into (issue #3838 case 1)', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-mcode-mavis-'));
  try {
    // The machine from the issue: mcode runs from `~/.mavis`, and `~/.minimax` does not exist —
    // the installer answered "没有检测到任何受支持的助手" and installed nothing.
    mkdirSync(join(home, '.mavis'), { recursive: true });
    const result = runOffline(home, '--only', 'mcode');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.doesNotMatch(result.stdout, /没有检测到任何受支持的助手/, result.stdout);

    const plugin = join(home, '.mavis', 'plugins', 'misakanet', '.claude-plugin', 'plugin.json');
    assert.ok(existsSync(plugin), `the plugin must land in the .mavis alias:\n${result.stdout}`);
    assert.ok(result.stdout.includes(plugin),
      `the report must name the resolved path:\n${result.stdout}`);
    assert.ok(!existsSync(join(home, '.minimax')),
      'nothing may be written to the layout this machine is not using');
    const rules = readFileSync(join(home, '.mavis', 'AGENTS.md'), 'utf8');
    assert.match(rules, /<!-- misakanet:start -->/, 'the rules block must be marked for uninstall');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: MINIMAX_DATA_DIR alone is evidence — no ~/.minimax anywhere and still detected', () => {
  // Issue #3838 case 2, the worst shape of it: the old installer reported success writing to
  // `~/.minimax` while this machine's mcode read `$MINIMAX_DATA_DIR` — detection and write must
  // both see the resolved directory.
  const home = mkdtempSync(join(tmpdir(), 'mn-mcode-envonly-'));
  const dataDir = join(home, 'mcode-data');
  try {
    mkdirSync(dataDir, { recursive: true }); // mcode created its data dir; no layout dir exists
    const env = childEnv({ MINIMAX_DATA_DIR: dataDir });
    delete env.MISAKANET_ENDPOINT;
    const result = spawnSync(process.execPath,
      cli('--home', home, '--no-register', '--only', 'mcode'), { encoding: 'utf8', env });
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.doesNotMatch(result.stdout, /没有检测到任何受支持的助手/, result.stdout);
    assert.ok(existsSync(join(dataDir, 'plugins', 'misakanet', '.claude-plugin', 'plugin.json')),
      `the plugin must land in the env-named data dir:\n${result.stdout}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: --uninstall locates the plugin through the same resolution (issue #3838 AC)', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-mcode-uninst-'));
  try {
    mkdirSync(join(home, '.mavis'), { recursive: true });
    assert.equal(runOffline(home, '--only', 'mcode').status, 0);
    const pluginDir = join(home, '.mavis', 'plugins', 'misakanet');
    assert.ok(existsSync(pluginDir), 'the install must have placed the plugin under .mavis');

    const result = runOffline(home, '--uninstall');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.ok(!existsSync(pluginDir),
      `--uninstall must find the plugin through the resolver, not ~.minimax:\n${result.stdout}`);
    assert.ok(!existsSync(join(home, '.mavis', 'AGENTS.md')) || !/misakanet:start/.test(
      readFileSync(join(home, '.mavis', 'AGENTS.md'), 'utf8')),
    'the rules block must be gone from the resolved rules file');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// ── dsh: the rules half is a file target, the plugin half is printed (2026-10-30) ─────────────
//
// dsh is the one target whose *tools* a file cannot install: they ship in the `misakanet` plugin
// bundle and only `dsh plugin` can write them. So the target is exactly one file — and the run has
// to say so, because a reader who skips the printed command ends up with rules and no tools. The
// other thing pinned here is a defect this work exposed: `dshHome()` honoured `DSH_HOME` even when
// `--home <sandbox>` was given, so this suite wrote the developer's real `~/.dsh/AGENTS.md`
// (truncated to 35 bytes, measured 2026-10-30). A sandbox run stays inside its home.
const DSH_RULES = '.dsh/AGENTS.md';
// The one manual step, as the run prints it: `--profile` follows DSH_PROFILE, defaulting to web.
const DSH_PLUGIN = 'dsh plugin --profile web add misakanet';

function makeDshHome() {
  const home = mkdtempSync(join(tmpdir(), 'mn-dsh-'));
  // Detection is "the dsh home exists". For a sandbox `--home`, that is `<home>/.dsh` — DSH_HOME is
  // deliberately ignored there (see the isolation test below).
  mkdirSync(join(home, '.dsh'), { recursive: true });
  return home;
}

test('dsh: writes the marked rules block and prints the plugin command', () => {
  const home = makeDshHome();
  try {
    const result = runOffline(home, '--only', 'dsh');
    assert.equal(result.status, 0, result.stdout + result.stderr);

    const rules = readFileSync(join(home, DSH_RULES), 'utf8');
    assert.match(rules, /<!-- misakanet:start -->/, 'the block must be marked for --uninstall');
    assert.match(rules, /<!-- misakanet:end -->/);
    assert.match(rules, /misakanet_search/, 'the block is what makes the agent search on its own');

    // No MCP config is written for dsh — the installer has no path into the plugin bundle, and a
    // fabricated entry would look installed while registering nothing. One file is the whole
    // footprint under `$DSH_HOME`; `profiles/` belongs to `dsh plugin`, not to this run.
    assert.deepEqual(readdirSync(join(home, '.dsh')), ['AGENTS.md'],
      'the installer writes the rules file and nothing else under $DSH_HOME');
    // The honesty half: the one manual step, and what skipping it costs.
    assert.ok(result.stdout.includes(DSH_PLUGIN), `the manual step is not printed:\n${result.stdout}`);
    assert.match(result.stdout, /只有规则、没有 mcp__misakanet__\* 工具/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('dsh: idempotent — a second run changes nothing, byte for byte', () => {
  const home = makeDshHome();
  try {
    assert.equal(runOffline(home, '--only', 'dsh').status, 0);
    const rules = readFileSync(join(home, DSH_RULES), 'utf8');

    const second = runOffline(home, '--only', 'dsh');
    assert.equal(second.status, 0, second.stdout + second.stderr);
    assert.match(second.stdout, /规则块 unchanged/, second.stdout);
    assert.match(second.stdout, /本次实际写入 0 个文件/, second.stdout);
    assert.equal(readFileSync(join(home, DSH_RULES), 'utf8'), rules);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('dsh: --mcp-only writes no rules block', () => {
  const home = makeDshHome();
  try {
    const result = runOffline(home, '--only', 'dsh', '--mcp-only');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.ok(!existsSync(join(home, DSH_RULES)), '--mcp-only must not write tier ②');
    assert.match(result.stdout, /规则块未写/, result.stdout);
    // The printed manual step survives: the tools are not tier ②, so --mcp-only cannot remove it.
    assert.match(result.stdout, /dsh plugin --profile/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('dsh: --list-writes names the rules file and its tier, and writes nothing', () => {
  const home = makeDshHome();
  try {
    const before = snapshot(home);
    const result = runOffline(home, '--list-writes', '--only', 'dsh');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.deepEqual(snapshot(home), before, '--list-writes must be a pure read');

    const rows = result.stdout.split('\n').filter((line) => line.startsWith('tier'));
    const rulesRow = rows.find((row) => mentions(row, '.dsh/AGENTS.md'));
    assert.ok(rulesRow, `the rules file is missing from the manifest:\n${result.stdout}`);
    assert.ok(rulesRow.startsWith('tier2'), `the rules block is tier ②: ${rulesRow}`);
    // dsh has no installer tier ①: the endpoint entry lives in the plugin bundle, not in a file.
    assert.ok(!rows.some((row) => mentions(row, '.dsh/') && row.startsWith('tier1')), result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('dsh: --uninstall strips the block and leaves the user\'s own text byte-identical', () => {
  const home = makeDshHome();
  try {
    const mine = '# my own dsh rules\n\n- keep this line\n';
    writeFileSync(join(home, DSH_RULES), mine);

    assert.equal(runOffline(home, '--only', 'dsh').status, 0);
    assert.ok(readFileSync(join(home, DSH_RULES), 'utf8').length > mine.length,
      'the install must append the block to the user\'s file, not replace it');

    const removed = runOffline(home, '--only', 'dsh', '--uninstall');
    assert.equal(removed.status, 0, removed.stdout + removed.stderr);
    assert.match(removed.stdout, /移除规则块/, removed.stdout);
    assert.equal(readFileSync(join(home, DSH_RULES), 'utf8'), mine,
      'uninstall must give the user back exactly the text they had');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('dsh: --verify reports the rules block, and says which half it cannot see', () => {
  // Measured before this check existed (2026-10-30): with `$DSH_HOME/AGENTS.md` deleted,
  // `--verify --only dsh` still printed "安装完整性：完整" — a green with nothing underneath it.
  const home = makeDshHome();
  try {
    assert.equal(runOffline(home, '--only', 'dsh').status, 0);

    const done = run(home, '--only', 'dsh', '--verify');
    assert.match(done.stdout, /dsh：规则块已装/, done.stdout);
    // The half it cannot check has to be named, not silently counted as intact.
    assert.match(done.stdout, /工具在插件包里，--verify 看不到它/, done.stdout);

    rmSync(join(home, DSH_RULES));
    const missing = run(home, '--only', 'dsh', '--verify');
    assert.match(missing.stdout, /dsh：没装过/, missing.stdout);
    assert.match(missing.stdout, /规则块没装/, missing.stdout);
    assert.doesNotMatch(missing.stdout, /安装完整性：完整/, missing.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('dsh: a sandbox --home ignores DSH_HOME (the suite must never write the real ~/.dsh)', () => {
  // The measured failure: a run with `--home /tmp/…` inherited DSH_HOME from the developer's shell
  // and wrote the *real* `~/.dsh/AGENTS.md` instead of the sandbox one.
  const home = makeDshHome();
  const elsewhere = mkdtempSync(join(tmpdir(), 'mn-dsh-home-'));
  try {
    const env = childEnv({ DSH_HOME: elsewhere });
    delete env.MISAKANET_ENDPOINT;
    const result = spawnSync(process.execPath,
      cli('--home', home, '--no-register', '--only', 'dsh'), { encoding: 'utf8', env });
    assert.equal(result.status, 0, result.stdout + result.stderr);

    assert.ok(existsSync(join(home, DSH_RULES)), 'the block belongs to the sandbox home');
    assert.deepEqual(readdirSync(elsewhere), [],
      `DSH_HOME is a user setting: a sandbox run must not write ${elsewhere}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
    rmSync(elsewhere, { recursive: true, force: true });
  }
});

// Two numbers describe one run: the preview ("将涉及 N 个文件", the *scope*) and the closing count
// ("本次实际写入 N 个文件", what was *touched*). Both have to be true of the disk — the preview named
// `~/.misakanet-agent/hook.mjs` on every non-Claude target (where no hook can exist), and the count
// was one short on every fresh install because `stampVersion()` wrote outside `writeText()`.
function previewPaths(stdout) {
  // One line per file, between the "将涉及 N 个文件" header and the ways-out footer.
  const lines = stdout.split('\n');
  const start = lines.findIndex((line) => /^将涉及 \d+ 个文件/.test(line));
  if (start < 0) return null;
  const paths = [];
  for (const line of lines.slice(start + 1)) {
    if (!line.startsWith('  ')) break;
    paths.push(line.slice(2).split(/\s+\+ /)[0].trim());
  }
  return paths;
}

/** Resolve a `~`-redacted preview path onto the test home (either platform's separator). */
function previewTarget(home, shown) {
  return join(home, ...shown.replace(/^~[\\/]/, '').split(/[\\/]/).filter(Boolean));
}

test('mcode: the preview only names files this target really writes (#3833)', () => {
  const home = makeMcodeHome();
  try {
    const result = runOffline(home, '--only', 'mcode');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    const paths = previewPaths(result.stdout);
    assert.ok(paths && paths.length, `no preview in the output:\n${result.stdout}`);
    // mcode has no hook mechanism — the same run says so in its "跳过" section.
    assert.ok(!paths.some((shown) => shown.endsWith('hook.mjs')),
      `mcode has no hook, so hook.mjs must not be promised:\n${paths.join('\n')}`);
    for (const shown of paths) {
      assert.ok(existsSync(previewTarget(home, shown)),
        `the preview named ${shown}, which the run never wrote`);
    }
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('"本次实际写入 N" counts exactly the files the run changed (#3833)', () => {
  // mcode: the state directory + two config files, no hook. claude: hook and version stamp too —
  // the case where the old raw `writeFileSync` calls made the count short by two.
  for (const [label, build, flags] of [
    ['mcode', () => makeMcodeHome(), ['--only', 'mcode']],
    ['claude', () => makeHome(), ['--only', 'claude']],
  ]) {
    const home = build();
    try {
      const before = snapshot(home);
      const result = runOffline(home, ...flags);
      assert.equal(result.status, 0, `${label}: ${result.stdout}${result.stderr}`);
      const after = snapshot(home);
      const changed = Object.keys(after).filter((rel) => after[rel] !== before[rel]
        && !rel.includes('.misakanet.bak'));
      const reported = Number((result.stdout.match(/本次实际写入 (\d+) 个文件/) || [])[1]);
      assert.equal(reported, changed.length,
        `${label}: the count says ${reported}, ${changed.length} files changed (${changed.join(', ')})`);
      // The other half of the same promise: every path the preview named exists now.
      for (const shown of previewPaths(result.stdout) || []) {
        assert.ok(existsSync(previewTarget(home, shown)),
          `${label}: the preview named ${shown}, which the run never wrote`);
      }
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  }
});

test('the token row says it depends on a successful registration (#3833)', () => {
  // The token is a file the run *may* write — only when the network lets the anonymous registration
  // through. Listing it as an unconditional write is the same false promise as the hook was.
  const home = makeHome();
  try {
    const manifest = run(home, '--only', 'claude', '--list-writes');
    assert.equal(manifest.status, 0, manifest.stdout + manifest.stderr);
    const tokenRow = manifest.stdout.split('\n')
      .find((row) => row.startsWith('tier') && /[\\/]token(\s|$)/.test(row.replaceAll('\\', '/')));
    assert.ok(tokenRow, `the token is in scope for a registering run:\n${manifest.stdout}`);
    assert.match(tokenRow, /取决于注册/, tokenRow);

    // …and the preview, which is what a user actually reads, says it too.
    const dry = run(home, '--only', 'claude', '--dry-run');
    assert.match(dry.stdout, /[\\/]token\s+.*取决于注册/, dry.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: uninstall takes back both files and leaves no shell of its own', () => {
  const home = makeMcodeHome();
  try {
    const before = snapshot(home);
    assert.equal(runOffline(home, '--only', 'mcode').status, 0);
    const removed = runOffline(home, '--uninstall');
    assert.equal(removed.status, 0, removed.stdout + removed.stderr);

    // The documented backups are the only things allowed to survive.
    assert.deepEqual(withoutBackups(snapshot(home)), before,
      'uninstall must hand a bare home back exactly; left: ' + JSON.stringify(withoutBackups(snapshot(home))));
    assert.ok(!existsSync(join(home, '.minimax', 'plugins', 'misakanet')),
      'our plugin directory must be gone');
    assert.ok(existsSync(join(home, '.minimax', 'plugins')),
      'the user\'s plugins/ namespace is not ours to delete, even when it ends up empty');
    assert.ok(existsSync(join(home, '.minimax')), '~/.minimax is the CLI\'s directory, not ours');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// ── mcode uninstall: the same ownership rule as the install (issue #3831) ─────────────────
// The install side refuses a plugin directory whose manifest is not ours and says "已原样保留";
// uninstall used to `rmSync` the whole subtree unconditionally, so it destroyed exactly the thing
// the install had just promised to keep (measured 2026-10-25). A plugin directory is a user-owned
// space, so uninstall has to answer the same question the install answers.
const MCODE_DIR = '.minimax/plugins/misakanet';

for (const [label, prepare] of [
  ['manifest name is someone else\'s', (pluginPath) => ({ name: 'someone-elses-plugin', version: '1.0.0' })],
  ['manifest is missing', null],
  ['manifest is not valid JSON', 'not json at all'],
]) {
  test(`mcode: uninstall preserves a plugin directory it did not write — ${label} (#3831)`, () => {
    const home = makeMcodeHome();
    const pluginPath = join(home, MCODE_PLUGIN);
    try {
      mkdirSync(dirname(pluginPath), { recursive: true });
      if (prepare === null) {
        // a directory with no manifest at all: owned by nobody, so it is not ours to delete
        writeFileSync(join(dirname(pluginPath), 'README.md'), 'my plugin\n');
      } else if (typeof prepare === 'string') {
        writeFileSync(pluginPath, prepare);
      } else {
        writeFileSync(pluginPath, `${JSON.stringify(prepare(pluginPath), null, 2)}\n`);
      }
      const before = snapshot(home);

      const removed = runOffline(home, '--uninstall');
      assert.equal(removed.status, 0, removed.stdout + removed.stderr);

      // The data is still there, byte for byte.
      assert.deepEqual(withoutBackups(snapshot(home)), before,
        `uninstall deleted a plugin directory it did not write; left: ${JSON.stringify(withoutBackups(snapshot(home)))}`);
      assert.ok(existsSync(join(home, MCODE_DIR)), 'the directory must survive');

      // …and the run says so, as a step for a human — not as something it completed.
      assert.match(removed.stdout, /已保留/, removed.stdout);
      assert.doesNotMatch(removed.stdout, /移除插件目录/,
        `"移除插件目录" is a claim the run must not make about a directory it kept:\n${removed.stdout}`);
      const manualSection = (removed.stdout.split('需要你手动一步')[1] || '').split('跳过（')[0];
      assert.match(manualSection, /已保留/,
        `the skipped directory belongs in the manual section, not "已完成":\n${removed.stdout}`);
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  });
}

test('mcode: verify reads the manifest and the rules block, and names a missing manifest', () => {
  const home = makeMcodeHome();
  try {
    assert.equal(runOffline(home, '--only', 'mcode').status, 0);

    const verify = run(home, '--verify');
    assert.match(verify.stdout, /MiniMax Code：插件清单已注册/, verify.stdout);
    assert.match(verify.stdout, /MiniMax Code：规则块已装/, verify.stdout);
    assert.notEqual(verify.status, 0, 'a dead endpoint is still NOT READY');

    // `--report` carries the same facts while the install is intact: mcode is detected, and its
    // install scope is the endpoint (there is no hook to call it `full`). `install-scope` is judged
    // from `mcpEntryPresent`, so this line proves the manifest is readable by that path too.
    const report = run(home, '--report', '--only', 'mcode');
    assert.match(report.stdout, /^detected-agents: \[mcode\]$/m, report.stdout);
    assert.match(report.stdout, /^install-scope: mcp-only$/m, report.stdout);

    // The integrity check has to be able to fail: remove the manifest and the same command must
    // name it instead of reporting the install as complete.
    rmSync(join(home, MCODE_PLUGIN), { force: true });
    const broken = run(home, '--verify');
    assert.match(broken.stdout, /MiniMax Code：插件清单缺失或不是合法 JSON/, broken.stdout);
    assert.doesNotMatch(broken.stdout, /MiniMax Code：插件清单已注册/, broken.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('mcode: a manifest that is not ours is preserved, not overwritten', () => {
  const home = makeMcodeHome();
  const pluginPath = join(home, MCODE_PLUGIN);
  try {
    mkdirSync(dirname(pluginPath), { recursive: true });
    const foreign = `${JSON.stringify({ name: 'someone-else', version: '1.0.0' }, null, 2)}\n`;
    writeFileSync(pluginPath, foreign);

    const result = runOffline(home, '--only', 'mcode');
    // A plugin directory is a user-owned space: installing ours must not delete their plugin.
    assert.equal(readFileSync(pluginPath, 'utf8'), foreign, 'their manifest must be untouched');
    assert.match(result.stdout, /不是本安装器写的/, result.stdout);
    assert.ok(!existsSync(join(home, MCODE_RULES)),
      'no rules block for an install that could not register the endpoint');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('a machine without Claude Code is not told its hook is missing', () => {
  // The verify block used to run the Claude Code hook checks whenever the hook file existed, so a
  // Codex-only or Cursor-only install reported NOT READY with two complaints about a target that was
  // never selected. This is the same lie the OpenClaw and Hermes checks already refused to tell.
  const home = makeCursorHome();
  try {
    const install = runOffline(home, '--only', 'cursor');
    assert.equal(install.status, 0, install.stdout + install.stderr);
    const verify = run(home, '--verify');
    assert.doesNotMatch(verify.stdout, /Claude Code/,
      `a Cursor-only machine must never be told about Claude Code: ${verify.stdout}`);
    assert.match(verify.stdout, /Cursor：MCP 已注册/, verify.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('openclaw: writes the MCP entry beside the servers the user already has', () => {
  const home = makeOpenclawHome();
  try {
    const result = runOffline(home, '--only', 'openclaw');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, /OpenClaw：注册 MCP/, result.stdout);

    const cfg = readOpenclaw(home);
    assert.equal(cfg.mcp.servers.misakanet.url, 'https://misakanet.org/mcp');
    assert.equal(cfg.mcp.servers.misakanet.transport, 'streamable-http');
    assert.ok(cfg.mcp.servers.other, 'existing servers must survive');
    assert.ok(cfg.meta.keep, 'unrelated top-level keys must survive');
    assert.match(readFileSync(join(home, '.openclaw', 'workspace', 'AGENTS.md'), 'utf8'),
      /misakanet:start/);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('openclaw: the token reaches the config and never an argv', () => {
  const home = makeOpenclawHome();
  try {
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(join(home, '.misakanet-agent', 'token'), TOKEN_SHAPE_OK);
    // Must NOT pass --no-register, or there is no bearer to check; and a stored token means
    // ensureIdentity returns it without any network call.
    const env = childEnv();
    delete env.MISAKANET_ENDPOINT;
    const result = spawnSync(process.execPath,
      cli('--home', home, '--only', 'openclaw'), { encoding: 'utf8', env });
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.equal(readOpenclaw(home).mcp.servers.misakanet.headers.Authorization,
      `Bearer ${TOKEN_SHAPE_OK}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('openclaw: an unreadable config becomes a manual step, not a silent pass', () => {
  const home = makeOpenclawHome();
  try {
    writeFileSync(join(home, '.openclaw', 'openclaw.json'), '{ this is not json');
    const before = readFileSync(join(home, '.openclaw', 'openclaw.json'), 'utf8');
    const result = runOffline(home, '--only', 'openclaw');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, /读不到或解析不了/, result.stdout);
    assert.match(result.stdout, /openclaw mcp add misakanet --url/);
    assert.equal(readFileSync(join(home, '.openclaw', 'openclaw.json'), 'utf8'), before,
      'a config we cannot parse must be left exactly as it was');
    // the half that does not need the config is still installed
    assert.match(readFileSync(join(home, '.openclaw', 'workspace', 'AGENTS.md'), 'utf8'),
      /misakanet:start/);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('openclaw: idempotent — a second run changes nothing', () => {
  const home = makeOpenclawHome();
  try {
    runOffline(home, '--only', 'openclaw');
    const first = snapshot(home);
    const second = runOffline(home, '--only', 'openclaw');
    assert.match(second.stdout, /MCP 已注册（无改动）/, second.stdout);
    assert.deepEqual(snapshot(home), first, 'second run must be a no-op');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('openclaw: verify reads the registry file and reports both states', () => {
  const home = makeOpenclawHome();
  try {
    // not registered yet: the rules may be in place, the MCP entry is not
    let verify = run(home, '--verify');
    assert.match(verify.stdout, /OpenClaw：MCP 未注册/, verify.stdout);
    assert.equal(verify.status, 1, 'not-registered must not report READY');

    runOffline(home, '--only', 'openclaw');
    verify = run(home, '--verify');
    assert.match(verify.stdout, /OpenClaw：MCP 已注册/, verify.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// Root ignores file permissions, so `chmod 0400` would leave the file writable and this test
// would quietly exercise the *other* branch (the one that says "没装") — a passing test that
// tested nothing. Skip instead of pretending.
const RUNS_AS_ROOT = typeof process.getuid === 'function' && process.getuid() === 0;

test('openclaw: verify says a file it cannot write is unwritable, and not "没装" (issue #3696)', {
  skip: RUNS_AS_ROOT ? 'root ignores file permissions, so the unwritable branch is unreachable here' : false,
}, () => {
  const home = makeOpenclawHome();
  const rules = join(home, '.openclaw', 'workspace', 'AGENTS.md');
  try {
    // The OpenClaw trialer's machine: the workspace is owned by root and read-only. The file is
    // there, and this process may not write it.
    writeFileSync(rules, '# owned by root\n');
    chmodSync(rules, 0o400);
    const verify = run(home, '--verify');
    const line = verify.stdout.split('\n').find((l) => l.includes('AGENTS.md'));
    assert.ok(line, `the rules line must be reported at all:\n${verify.stdout}`);
    // "没装" and "装不了" are different facts with different fixes: a re-run writes exactly as
    // much as the last one did, so telling this user to re-run is the one advice that cannot work.
    assert.match(line, /装不了/, `a file we cannot write is "装不了", not "没装":\n${line}`);
    assert.doesNotMatch(line, /没装/, `the wording must not claim the file is missing:\n${line}`);
    assert.doesNotMatch(line, /重跑安装命令/, `re-running is the advice that cannot work here:\n${line}`);
    assert.match(line, /只读|权限/, `the line must name the cause:\n${line}`);
  } finally {
    chmodSync(rules, 0o600);
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify answers the two questions separately: the endpoint answered, the files did not (issue #3696)', {
  skip: RUNS_AS_ROOT ? 'root ignores file permissions, so the unwritable branch is unreachable here' : false,
}, async () => {
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const result = { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;

  const home = makeOpenclawHome();
  const rules = join(home, '.openclaw', 'workspace', 'AGENTS.md');
  try {
    writeFileSync(rules, '# owned by root\n');
    chmodSync(rules, 0o400);

    const verify = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify');
    const out = verify.stdout;

    // Two sections, because there are two questions.
    assert.match(out, /端点\/可用性/, out);
    assert.match(out, /安装完整性/, out);

    // The endpoint answered: the endpoint segment says so, and the install complaint does not
    // leak into it.
    const endpointSection = out.split('── 端点/可用性 ──')[1].split('── 安装完整性 ──')[0];
    assert.match(endpointSection, /端点可达/, endpointSection);
    assert.doesNotMatch(endpointSection, /AGENTS\.md/, endpointSection);

    // The files did not get written: the install segment says so, and the endpoint complaint
    // does not leak into it.
    const installSection = out.split('── 安装完整性 ──')[1];
    assert.match(installSection, /AGENTS\.md/, installSection);

    // And the two verdicts are stated separately, so "NOT READY" cannot be read as "MisakaNet
    // does not work here" — the machine can search, it just cannot install our files.
    assert.match(out, /可用性：就绪/, out);
    assert.match(out, /安装完整性：不完整/, out);
    // The exit code contract is unchanged: a machine that is missing our files is still not ready.
    assert.equal(verify.status, 1, verify.stdout + verify.stderr);
  } finally {
    server.close();
    chmodSync(rules, 0o600);
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify says which token it is looking for, and that the read path is unaffected (issue #3696)', () => {
  const home = makeHome();
  try {
    const verify = run(home, '--verify');
    const line = verify.stdout.split('\n').find((l) => l.includes('写入通道'));
    assert.ok(line, `the token line must be printed:\n${verify.stdout}`);
    assert.match(line, /只检查本安装器状态目录/, `the line must say what it actually looks at:\n${line}`);
    assert.match(line, /读路径完全不受影响/, `the line must say the read path is fine:\n${line}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('openclaw: uninstall removes both the entry we wrote and the rules block', () => {
  const home = makeOpenclawHome();
  try {
    runOffline(home, '--only', 'openclaw');
    const result = runOffline(home, '--uninstall');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    // The path is absolute now: OpenClaw's rules file is located through its config, which may
    // name a workspace anywhere on the machine.
    // Flatten separators first: the line prints an OS path, so it is `openclaw\workspace\AGENTS.md`
    // on Windows. This assertion was POSIX-only until the suite first ran on Windows (2026-09-18).
    assert.match(result.stdout.replace(/\\/g, '/'),
      /移除规则块 → .*openclaw\/workspace\/AGENTS\.md/, result.stdout);
    assert.equal(readOpenclaw(home).mcp.servers.misakanet, undefined);
    assert.ok(readOpenclaw(home).mcp.servers.other, "the user's own servers stay");
    assert.ok(!existsSync(join(home, '.openclaw', 'workspace', 'AGENTS.md')),
      'a file created only for our block should go');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('the installer never hands a value to another program', () => {
  // Property, not incident: alert #269 (plugin scanner, 2026-09-15) was "file-derived value
  // interpolated into a shell execution call" from the old `openclaw mcp add` path, and argv
  // is visible to every process on the box. Every target is configured by writing its config.
  // Matched on import and call shapes, not the bare words: the comment above the import that
  // explains why we do not spawn must not fail this test (it did, first run).
  const source = readFileSync(CLI, 'utf8');
  for (const forbidden of ["'node:child_process'", '"child_process"', 'spawnSync(', 'spawn(',
    'execSync(', 'execFile(']) {
    assert.ok(!source.includes(forbidden), `the installer must not use ${forbidden}`);
  }
});

test('the User-Agent version is bound to the manifest by a test, not by a file read', () => {
  // Both halves matter. The literal must match package.json (otherwise a release ships a stale
  // UA), and it must stay a literal: reading the manifest at runtime made the value flow from a
  // file into a request header, which is CodeQL js/file-access-to-http #268 all over again.
  const declared = JSON.parse(
    readFileSync(join(CLI, '..', '..', 'package.json'), 'utf8')).version;
  // This pin is moved by the release tooling, not by a person: the file is listed in the setup
  // package's `extra-files` and this line carries the `x-release-please-version` marker, so the
  // release pull request bumps it together with the manifest. It is still a tripwire — a version
  // edited **by hand** leaves this line behind and goes red — and without the marker the pin
  // would stay at the old version and every release would be red here instead.
  assert.equal(declared, '0.13.0', 'the release tooling moves this pin with the version');  // x-release-please-version
  // A plain substring, not a RegExp: building a pattern from a value with `.replace(/\./g…)`
  // left backslashes unescaped, which CodeQL correctly reported as incomplete sanitization
  // (js/incomplete-sanitization, high) on the first version of this test.
  assert.ok(readFileSync(CLI, 'utf8').includes(`const VERSION = '${declared}'`),
    `the installer's VERSION literal must equal package.json's ${declared}`);
  assert.ok(!readFileSync(CLI, 'utf8').includes("join(PKG_ROOT, 'package.json')"),
    'the manifest must not be read at runtime');
});

// ── Hermes (issue #1681) ────────────────────────────────────────────────────
// Hermes keeps its MCP registry in ~/.hermes/config.yaml and the token in ~/.hermes/.env,
// which is exactly what `hermes mcp add --auth header` writes. The installer does it by file
// (no subprocess), so these tests own the two files that must stay valid from a plain text
// edit: a YAML mapping and a dotenv file.

const HERMES_CONFIG = [
  'model:',
  '  default: MiniMax-M3',
  'mcp_servers:',
  '  rag:',
  '    command: /usr/local/bin/rag',
  '    args: []',
  'toolsets:',
  '  - hermes-cli',
  '',
].join('\n');

function makeHermesHome(config = HERMES_CONFIG) {
  const home = mkdtempSync(join(tmpdir(), 'mn-hermes-'));
  mkdirSync(join(home, '.hermes'), { recursive: true });
  writeFileSync(join(home, '.hermes', 'config.yaml'), config);
  return home;
}

const readHermes = (home) => readFileSync(join(home, '.hermes', 'config.yaml'), 'utf8');

test('hermes: registers under mcp_servers and keeps the servers already there', () => {
  const home = makeHermesHome();
  try {
    const result = runOffline(home, '--only', 'hermes');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, /Hermes：注册 MCP/, result.stdout);
    const cfg = readHermes(home);
    // The block gained a `headers:` list with the self-declared hints (2026-09-18); the neighbouring
    // `rag:` entry must still survive, which is what this regex is really about.
    assert.match(cfg, /^mcp_servers:\n  misakanet:  # misakanet:start\n    url: https:\/\/misakanet\.org\/mcp\n    headers:\n(?:      \S+: .*\n)*  # misakanet:end\n  rag:/m,
      'the entry must be a child of mcp_servers and sit before the existing server, with no\n'
      + 'blank line invented between them:\n' + cfg);
    assert.match(readFileSync(join(home, '.hermes', 'SOUL.md'), 'utf8'), /misakanet:start/);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('hermes: the token goes to .env, and only a template goes in the config', () => {
  const home = makeHermesHome();
  try {
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(join(home, '.misakanet-agent', 'token'), TOKEN_SHAPE_OK);
    const env = childEnv();
    delete env.MISAKANET_ENDPOINT;
    const result = spawnSync(process.execPath,
      cli('--home', home, '--only', 'hermes'), { encoding: 'utf8', env });
    assert.equal(result.status, 0, result.stdout + result.stderr);

    const cfg = readHermes(home);
    assert.match(cfg, /Authorization: Bearer \$\{MCP_MISAKANET_API_KEY\}/, cfg);
    assert.ok(!cfg.includes(TOKEN_SHAPE_OK), 'the token must not be written into the YAML');
    assert.match(readFileSync(join(home, '.hermes', '.env'), 'utf8'),
      new RegExp(`^MCP_MISAKANET_API_KEY=${TOKEN_SHAPE_OK}$`, 'm'));
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('hermes: an entry the CLI wrote earlier is replaced, not duplicated', () => {
  const home = makeHermesHome(HERMES_CONFIG.replace('  rag:',
    '  misakanet:\n    url: https://misakanet.org/mcp\n    enabled: true\n  rag:'));
  try {
    const result = runOffline(home, '--only', 'hermes');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    const cfg = readHermes(home);
    assert.equal((cfg.match(/^[ \t]*misakanet:/gm) || []).length, 1,
      'a duplicate YAML key would be a config corruption:\n' + cfg);
    assert.match(cfg, /misakanet:  # misakanet:start/);
    assert.ok(!cfg.includes('enabled: true'), 'the old entry is gone, replaced by ours');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('hermes: a config with no mcp_servers key gets a new section', () => {
  const home = makeHermesHome('model:\n  default: MiniMax-M3\n');
  try {
    runOffline(home, '--only', 'hermes');
    assert.match(readHermes(home), /^mcp_servers:\n  misakanet:  # misakanet:start/m);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('hermes: verify reports the registration, and uninstall restores the file exactly', () => {
  const home = makeHermesHome();
  try {
    let verify = run(home, '--verify');
    assert.match(verify.stdout, /Hermes：MCP 未注册/, verify.stdout);
    assert.equal(verify.status, 1, 'a detected Hermes without our entry must not report READY');

    // With a stored token the install also writes ~/.hermes/.env, which is the branch that
    // claims "written, but whether Hermes loaded it cannot be confirmed from here".
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(join(home, '.misakanet-agent', 'token'), TOKEN_SHAPE_OK);
    const env = childEnv();
    delete env.MISAKANET_ENDPOINT;
    spawnSync(process.execPath, cli('--home', home, '--only', 'hermes'),
      { encoding: 'utf8', env });
    verify = run(home, '--verify');
    assert.match(verify.stdout, /Hermes：MCP 条目与 token 都在/, verify.stdout);
    assert.match(verify.stdout, /无法确认 Hermes 是否已加载/, verify.stdout);

    runOffline(home, '--uninstall');
    assert.equal(readHermes(home), HERMES_CONFIG,
      'uninstall must leave the config byte-for-byte as it was');
    // The `.env` did not exist before the install and held nothing but our token line, so the
    // honest restore is to take the file with it (an empty file carries no user state, and the
    // token must not stay behind — deleting the line and keeping a blank file is the halfway
    // version this used to do).
    assert.ok(!existsSync(join(home, '.hermes', '.env')),
      'a .env that held only our token line must go with the entry');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('uninstall only talks about Hermes on a machine that has Hermes (issue #3834)', () => {
  // The uninstall used to print "规则块已在 ~/.hermes/SOUL.md 移除" on *every* machine, including one
  // that had never installed Hermes — a report of something that never happened, next to a command
  // (`hermes hooks doctor`) that does not exist there. The `!` list is the only action list a user
  // gets, so an item that does not apply is worse than a missing one.
  const mcodeOnly = makeMcodeHome();
  try {
    runOffline(mcodeOnly, '--only', 'mcode');
    const removed = runOffline(mcodeOnly, '--uninstall');
    assert.equal(removed.status, 0, removed.stdout + removed.stderr);
    assert.doesNotMatch(removed.stdout, /hermes/i,
      `a machine without Hermes must not be told about it:\n${removed.stdout}`);
  } finally {
    rmSync(mcodeOnly, { recursive: true, force: true });
  }

  // Hermes installed *and* our block written: the line is true, and has to say "已移除".
  const wroteBlock = makeHermesHome();
  try {
    runOffline(wroteBlock, '--only', 'hermes');
    assert.match(readFileSync(join(wroteBlock, '.hermes', 'SOUL.md'), 'utf8'), /misakanet:start/,
      'the install writes the block this test then removes');
    const removed = runOffline(wroteBlock, '--uninstall');
    assert.match(removed.stdout, /规则块已在 ~\/\.hermes\/SOUL\.md 移除/, removed.stdout);
  } finally {
    rmSync(wroteBlock, { recursive: true, force: true });
  }

  // Hermes installed, but the rules block was never there: say that, not "已移除".
  const noBlock = makeHermesHome();
  try {
    const removed = runOffline(noBlock, '--uninstall');
    assert.match(removed.stdout, /本来就没装/, removed.stdout);
    assert.doesNotMatch(removed.stdout, /已在 ~\/\.hermes\/SOUL\.md 移除/, removed.stdout);
  } finally {
    rmSync(noBlock, { recursive: true, force: true });
  }
});

test('hermes: the unmarked-entry pattern cannot eat the next server', () => {
  // HERMES_BARE matches an entry plus its indented children. Written too loosely it would
  // swallow whatever follows, so the replacement is pinned against a neighbour.
  const home = makeHermesHome('mcp_servers:\n  misakanet:\n    url: https://x/mcp\n  rag:\n    command: rag\n');
  try {
    runOffline(home, '--only', 'hermes');
    const cfg = readHermes(home);
    assert.match(cfg, /  rag:\n    command: rag\n/, cfg);
    assert.equal((cfg.match(/^[ \t]*misakanet:/gm) || []).length, 1, cfg);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// ── version stamp (issue #1682) ─────────────────────────────────────────────
// The stamp is what makes an upgrade path possible at all: the hook reads it to decide whether
// to mention an upgrade, and `--verify` reads it to say how old the install is. `installed_at`
// must survive a re-run, or the 14-day cadence the user was promised never arrives.

const VERSION_FILE = (home) => join(home, '.misakanet-agent', 'version');

test('install records the version and the moment it was installed', () => {
  const home = makeHome();
  try {
    runOffline(home);
    const stamp = JSON.parse(readFileSync(VERSION_FILE(home), 'utf8'));
    const declared = JSON.parse(
      readFileSync(join(CLI, '..', '..', 'package.json'), 'utf8')).version;
    assert.equal(stamp.version, declared, 'the stamp must name the version that wrote it');
    assert.equal(stamp.package, '@misaka-net/misakanet-setup');
    assert.match(stamp.installed_at, /^\d{4}-\d{2}-\d{2}T/);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('re-running the same version does not restart the upgrade clock', () => {
  const home = makeHome();
  try {
    runOffline(home);
    const first = JSON.parse(readFileSync(VERSION_FILE(home), 'utf8'));
    const second = runOffline(home);
    assert.match(second.stdout, /版本戳已存在/);
    const after = JSON.parse(readFileSync(VERSION_FILE(home), 'utf8'));
    assert.equal(after.installed_at, first.installed_at,
      'a re-run that moved installed_at would postpone the nudge forever');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('a newer version moves the stamp forward', () => {
  const home = makeHome();
  try {
    mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
    writeFileSync(VERSION_FILE(home), JSON.stringify({
      package: '@misaka-net/misakanet-setup', version: '0.0.1', installed_at: '2020-01-01T00:00:00Z',
    }));
    const result = runOffline(home);
    assert.match(result.stdout, /版本戳 → .*原 0\.0\.1/, result.stdout);
    const stamp = JSON.parse(readFileSync(VERSION_FILE(home), 'utf8'));
    assert.notEqual(stamp.installed_at, '2020-01-01T00:00:00Z');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify reports the version, and stays quiet when the registry is unreachable', () => {
  const home = makeHome();
  try {
    runOffline(home);
    const env = childEnv({
      MISAKANET_ENDPOINT: OFFLINE,
      MISAKANET_REGISTRY_URL: 'http://127.0.0.1:9/latest',
    });
    const verify = spawnSync(process.execPath, cli('--home', home, '--verify'),
      { encoding: 'utf8', env });
    assert.match(verify.stdout, /版本：装机版本 \d+\.\d+\.\d+/,
      `an offline registry check must not hide the installed version:\n${verify.stdout}`);
    assert.match(verify.stdout, /查不到最新版本/, verify.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('uninstall takes the version stamp with it', () => {
  const home = makeHome();
  try {
    runOffline(home);
    assert.ok(existsSync(VERSION_FILE(home)));
    runOffline(home, '--uninstall');
    assert.ok(!existsSync(join(home, '.misakanet-agent')),
      'leaving a stamp behind would let the hook nudge a machine that no longer has MisakaNet');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify compares versions properly, including an install ahead of the registry', async () => {
  // Three cases share one stub: behind, current, and ahead. The last one matters because a
  // checkout stamps a version the registry has not caught up with, and "update to 0.0.1" is
  // advice to downgrade.
  //
  // runAsync, not spawnSync: the stub lives in this process, and spawnSync blocks the event
  // loop, so the child would time out waiting for an answer that can never arrive (the trap
  // this file's harness comment already documents).
  const { createServer } = await import('node:http');
  let published = '';
  const server = createServer((req, res) => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ name: '@misaka-net/misakanet-setup', version: published }));
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const registry = `http://127.0.0.1:${server.address().port}/latest`;

  try {
    const home = makeHome();
    try {
      await runAsync(home, childEnv({ MISAKANET_ENDPOINT: OFFLINE }));
      const installed = JSON.parse(
        readFileSync(join(CLI, '..', '..', 'package.json'), 'utf8')).version;
      const env = childEnv({ MISAKANET_ENDPOINT: OFFLINE, MISAKANET_REGISTRY_URL: registry });
      const check = async () => (await runAsync(home, env, '--verify')).stdout;

      published = '0.0.1';                       // older than what is installed
      const ahead = await check();
      assert.match(ahead, /领先于已发布的最新 0\.0\.1/, ahead);

      published = installed;                     // exactly current
      assert.match(await check(), /已是最新/);

      published = '99.0.0';                      // newer
      const behind = await check();
      assert.match(behind, /装机 \d+\.\d+\.\d+.*→ 最新 99\.0\.0/, behind);
      assert.match(behind, /npx @misaka-net\/misakanet-setup@latest/, behind);
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  } finally {
    server.close();
  }
});

test('a rate-limited search answer is not reported as an unreachable endpoint', async () => {
  // The production shape that started this (2026-09-15): the endpoint answers HTTP 200 with the
  // error *inside* the JSON-RPC result, so the old probe — a search, which spends one of the five
  // free anonymous reads per run — told a user whose quota was spent that their network was down,
  // and made --verify report NOT READY for a working install.
  const { createServer } = await import('node:http');
  const seen = [];
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      seen.push(payload.method);
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }] }
        : { error: 'Too many requests: max 20 reads per 60s from one address.', hint: 'retry after up to 60s; no registration needed' };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;

  try {
    const home = makeHome();
    try {
      await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }));
      // Only the verify phase is under test: installing legitimately makes one tools/call
      // (misakanet_register), which is not a read and does not spend the read quota.
      seen.length = 0;
      const verify = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify');
      assert.ok(seen.includes('tools/list'),
        `the probe must be a handshake, not a search: saw ${JSON.stringify(seen)}`);
      assert.ok(!seen.includes('tools/call'),
        `a reachability probe must not spend the anonymous read quota: saw ${JSON.stringify(seen)}`);
      assert.doesNotMatch(verify.stdout, /端点不可达/, verify.stdout);
      assert.match(verify.stdout, /端点可达.*握手成功/, verify.stdout);
      assert.equal(verify.status, 0, verify.stdout + verify.stderr);
      assert.match(verify.stdout, /READY/);
    } finally {
      rmSync(home, { recursive: true, force: true });
    }
  } finally {
    server.close();
  }
});

// ── OpenClaw's real workspace (chain test, 2026-09-15) ──────────────────────
// `~/.openclaw/workspace` is a guess. The agent reads its rules from
// `agents.defaults.workspace` in ~/.openclaw/openclaw.json, and on this machine that is
// /mnt/c/Users/Eric Jia. Writing to the guessed path looked like success — the file existed
// and --verify found its own marker — while the model never saw the rules, so the chain test's
// question came back answered from memory with toolSummary {calls: 2, tools: ["exec"]}.

test('openclaw: rules go to the workspace its config names', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-oc-ws-'));
  try {
    const real = join(home, 'windows-home');
    const guessed = join(home, '.openclaw', 'workspace');
    mkdirSync(real, { recursive: true });
    mkdirSync(guessed, { recursive: true });
    writeFileSync(join(home, '.openclaw', 'openclaw.json'), JSON.stringify({
      agents: { defaults: { workspace: real } }, mcp: { servers: {} },
    }, null, 2));

    const result = runOffline(home, '--only', 'openclaw');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, new RegExp(`OpenClaw：规则块 added → .*windows-home`), result.stdout);
    assert.match(readFileSync(join(real, 'AGENTS.md'), 'utf8'), /misakanet:start/,
      'the workspace the agent actually reads must carry the rules');
    assert.ok(!existsSync(join(guessed, 'AGENTS.md')),
      'the guessed path must not be written when the config names another workspace');

    const verify = run(home, '--verify');
    assert.match(verify.stdout, /OpenClaw：规则块已装/, verify.stdout);

    runOffline(home, '--uninstall');
    assert.ok(!existsSync(join(real, 'AGENTS.md')), 'uninstall must take it from the same place');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('openclaw: a configured workspace that no longer exists falls back to the default path', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-oc-ws-'));
  try {
    mkdirSync(join(home, '.openclaw', 'workspace'), { recursive: true });
    writeFileSync(join(home, '.openclaw', 'openclaw.json'), JSON.stringify({
      agents: { defaults: { workspace: join(home, 'gone') } }, mcp: { servers: {} },
    }, null, 2));
    const result = runOffline(home, '--only', 'openclaw');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(readFileSync(join(home, '.openclaw', 'workspace', 'AGENTS.md'), 'utf8'),
      /misakanet:start/);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// ── the Codex copy must state what was verified, and how to re-check it ───────
// Until 2026-09-15 the installer told the user that Codex's user-level hook "could not
// be confirmed". That was checked against codex-cli 0.154.0 and both halves hold:
//   $ codex mcp list            → misakanet | https://misakanet.org/mcp | enabled | Bearer token
//   $ codex doctor             → config.toml parse ok · MCP servers 1 · 1 streamable_http · 0 disabled
//   $ codex debug prompt-input → a `# AGENTS.md instructions` item carrying the rule block
// What remains open is the *hook* (0.154.0's lifecycle hooks are admin-managed via
// requirements.toml), so the checkpoint is rule-driven. This test keeps both halves in
// the copy — and keeps the commands there, so the claim can be re-checked rather than
// believed.
// ── The rules block's KIND taxonomy ─────────────────────────────────────────────────────────────
//
// The rules block is the only thing most users ever read, and it tells the agent which `kind` to
// submit. It shipped the wrong word: "just solved a non-trivial problem" was pointed at
// `missing_lesson`, whose meaning is "searched, found nothing, still unsolved" — so every solved
// lesson went into the gap queue. The MANUAL was corrected (guarded by
// tests/test_cindy_plugin_package.py) but the installer's copy was not: two texts, one test, so
// only one of them stayed honest.
//
// This is the missing second guard. It asserts the taxonomy, not the wording, so the block can be
// rewritten freely as long as it keeps saying the right thing.
function promptBlockText() {
  const src = readFileSync(CLI, 'utf8');
  const start = src.indexOf('const PROMPT_BLOCK = `');
  assert.ok(start >= 0, 'the installer must still ship a PROMPT_BLOCK');
  const from = src.indexOf('`', start) + 1;
  // The block itself contains escaped backticks (\`summary_plain\`), so "the next backtick" is
  // not the terminator — that truncated the block mid-sentence and failed the test for the wrong
  // reason (first run). Skip escaped ones.
  let end = -1;
  for (let i = from; i < src.length; i += 1) {
    if (src[i] === '\\') { i += 1; continue; }
    if (src[i] === '`') { end = i; break; }
  }
  assert.ok(end > from, 'PROMPT_BLOCK must be a closed template literal');
  return src.slice(from, end);
}

test('rules block: a solved problem is pointed at new_lesson_candidate, not missing_lesson', () => {
  const block = promptBlockText();
  const lines = block.split(String.fromCharCode(10));

  // The rule may wrap across two lines (it does), so collect the whole rule: from the line that
  // says "刚解决" until the next numbered rule starts.
  const solveStart = lines.findIndex((l) => l.includes('刚解决'));
  assert.ok(solveStart >= 0, `the block must say what to do after solving a problem:\n${block}`);
  const numbered = /^\s*(\d+)\)/;
  const rule = [lines[solveStart]];
  for (let i = solveStart + 1; i < lines.length; i += 1) {
    if (numbered.test(lines[i])) break;
    rule.push(lines[i]);
  }
  const solveRule = rule.join(String.fromCharCode(10));
  assert.match(solveRule, /new_lesson_candidate/,
    `a just-solved problem belongs in new_lesson_candidate, not the gap queue:\n${solveRule}`);
  assert.ok(!/missing_lesson\"?\)/.test(solveRule.replace(/new_lesson_candidate/g, '')),
    `a solved problem must not be filed as a gap:\n${solveRule}`);

  // The gap bucket must stay reachable with its own trigger, or the taxonomy loses a word.
  const gapLine = lines.find((l) => l.includes('missing_lesson'));
  assert.ok(gapLine, `the block must still say when to use missing_lesson:\n${block}`);
  assert.match(gapLine, /搜不到|缺口|未解决|没有得到|没有解决/,
    `missing_lesson needs its own trigger (searched, found nothing):\n${gapLine}`);
});

test('rules block: a plan or product request goes out as proposal', () => {
  const block = promptBlockText();
  assert.match(block, /kind="proposal"/,
    'the block must name kind="proposal": a plan sent as a lesson lands in the lesson queue');
  assert.match(block, /计划|产品请求|决策/,
    'proposal needs its trigger spelled out, or the agent guesses — and guesses wrong');
});

test('the Codex checkout note names the commands that verify it', () => {
  const src = readFileSync(CLI, 'utf8');
  for (const cmd of ['codex mcp list', 'codex doctor', 'codex debug prompt-input']) {
    assert.ok(src.includes(cmd), `the installer should tell the user to run \`${cmd}\``);
  }
  assert.ok(!src.includes('我没能确证'), 'the old "could not confirm" note must stay gone');
  assert.ok(src.includes('没有用户级 lifecycle hook'),
    'the limitation that does remain (no user-level hook → rule-driven checkpoint) must stay stated');
});

// ── a stale hook must be refreshed, not skipped ───────────────────────────────
// The installer returned early for any hook.mjs containing "MisakaNet", so a hook fix
// could never reach an existing install: the 14-day upgrade nudge shipped in 0.4.0, but
// a machine installed before it kept a hook without it, and re-running the installer —
// exactly what the nudge asks the user to do — reported success and changed nothing
// (found 2026-09-15 on a real install: the hook predated the nudge while `npx @latest`
// said "已存在"). Now a hook of ours that differs from the bundled copy is refreshed,
// with the previous file kept beside it.
test('a stale hook of ours is refreshed and backed up, not skipped', () => {
  const home = makeHome();
  mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
  const hookPath = join(home, '.misakanet-agent', 'hook.mjs');
  const stale = '// MisakaNet checkpoint hook — an older build, from before the upgrade nudge\n';
  writeFileSync(hookPath, stale);

  const result = runOffline(home);
  assert.equal(result.status, 0, result.stderr);

  const refreshed = readFileSync(hookPath, 'utf8');
  assert.notEqual(refreshed, stale, 'a stale hook of ours must be refreshed');
  assert.match(refreshed, /UPDATE_AFTER_DAYS/,
    'the refreshed hook must carry the current logic (the upgrade nudge)');
  assert.equal(readFileSync(`${hookPath}.misakanet.bak`, 'utf8'), stale,
    'the previous hook must be kept next to the new one');
  assert.match(result.stdout, /已更新/, result.stdout);
});

// ── codewhale: a fifth target, wired the way its own CLI writes it ─────────────
// Verified live on codewhale 0.9.7 (docs/field-reports/agent-integration-matrix-2026-09-16.md):
// MCP servers live in ~/.codewhale/mcp.json, workspace rules are a plain AGENTS.md that only
// applies to a *trusted* project, and the token can only be handed over through an environment
// variable. So this target writes both surfaces file-to-file and then says the one thing the
// user still has to do (`export MISAKANET_TOKEN`), instead of reporting a clean install that
// cannot connect.
test('the codewhale target writes mcp.json and the rules of trusted projects', () => {
  const home = makeHome({ claude: false, codex: false });
  const project = join(home, 'work', 'proj');
  mkdirSync(project, { recursive: true });
  mkdirSync(join(home, '.codewhale'), { recursive: true });
  writeFileSync(join(home, '.codewhale', 'config.toml'),
    `api_key = "seed"\n\n[projects."${project}"]\ntrust_level = "trusted"\n`);

  const result = runOffline(home, '--only', 'codewhale');
  assert.equal(result.status, 0, result.stderr);

  const mcp = JSON.parse(readFileSync(join(home, '.codewhale', 'mcp.json'), 'utf8'));
  const entry = mcp.servers.misakanet;
  assert.equal(entry.url, 'https://misakanet.org/mcp');
  assert.equal(entry.enabled, true);
  assert.equal(entry.disabled, false);
  assert.equal(entry.bearer_token_env_var, 'MISAKANET_TOKEN');
  assert.deepEqual(entry.enabled_tools, []);

  const rules = readFileSync(join(project, 'AGENTS.md'), 'utf8');
  assert.match(rules, /misakanet:start/);
  assert.match(rules, /misakanet_search/);
  assert.match(result.stdout, /MISAKANET_TOKEN/, 'the env-var step must be stated, not hidden');
});

test('codewhale without a trusted project says so instead of writing nowhere', () => {
  const home = makeHome({ claude: false, codex: false });
  mkdirSync(join(home, '.codewhale'), { recursive: true });
  writeFileSync(join(home, '.codewhale', 'config.toml'), 'api_key = "seed"\n');

  const result = runOffline(home, '--only', 'codewhale');
  assert.equal(result.status, 0, result.stderr);
  assert.match(result.stdout, /没有受信任的项目目录/, result.stdout);
  assert.ok(existsSync(join(home, '.codewhale', 'mcp.json')), 'MCP registration still lands');
});

test('uninstall removes the codewhale registration and rules block', () => {
  const home = makeHome({ claude: false, codex: false });
  const project = join(home, 'work', 'proj');
  mkdirSync(project, { recursive: true });
  mkdirSync(join(home, '.codewhale'), { recursive: true });
  writeFileSync(join(home, '.codewhale', 'config.toml'),
    `[projects."${project}"]\ntrust_level = "trusted"\n`);
  runOffline(home, '--only', 'codewhale');
  assert.ok(existsSync(join(project, 'AGENTS.md')));

  const removed = runOffline(home, '--uninstall');
  assert.equal(removed.status, 0, removed.stderr);
  const mcpText = readFileSync(join(home, '.codewhale', 'mcp.json'), 'utf8');
  assert.ok(!mcpText.includes('misakanet'), `no trace of ours may remain: ${mcpText}`);
  // This home had no `mcp.json` at all, so the install created it with its own defaults. The file
  // stays (it may hold settings the user added since), but nothing of ours does: the entry is gone
  // and the container it lived in is pruned once it is empty.
  assert.equal(JSON.parse(mcpText).servers, undefined, 'the emptied servers container goes too');
});

// ── the voice hook is opt-in (and needs a matcher to fire at all) ─────────────
// Two things were measured on a real machine rather than assumed (2026-09-16):
//  * a PostToolUse entry **without** `matcher` never fired, while `matcher: '*'` did — so the
//    installer must write the matcher, or it ships a hook that silently never runs;
//  * the host passes the MCP result as `tool_response`, and for MCP tools that value is a JSON
//    *string* — hence the player parses nested JSON (covered in agent-autostart-hook.test.mjs).
test('the voice hook is off by default and switched on with --voice', () => {
  const home = makeHome();
  const off = runOffline(home);
  assert.equal(off.status, 0, off.stderr);
  const settingsOff = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  assert.equal(settingsOff.hooks.PostToolUse, undefined, 'default install must stay silent');
  assert.match(off.stdout, /语音钩子：未开启/, off.stdout);

  const on = runOffline(home, '--voice');
  assert.equal(on.status, 0, on.stderr);
  const settings = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  const entry = (settings.hooks.PostToolUse || []).find((e) => JSON.stringify(e).includes('voice-hook'));
  assert.ok(entry, `PostToolUse missing the voice hook: ${JSON.stringify(settings.hooks)}`);
  assert.equal(entry.matcher, '*', 'without a matcher the host never fires the hook');
  assert.ok(existsSync(join(home, '.misakanet-agent', 'voice', 'voice-hook.mjs')),
    'the player must be copied into the state dir (an npx cache is not a home for a hook)');
  const cues = readdirSync(join(home, '.misakanet-agent', 'voice')).filter((f) => f.endsWith('.mp3'));
  assert.ok(cues.length >= 4, `expected the cues to be copied, got ${cues.join(',')}`);
});

test('uninstall removes the voice hook entry and its files', () => {
  const home = makeHome();
  runOffline(home, '--voice');
  assert.ok(existsSync(join(home, '.misakanet-agent', 'voice')));

  const removed = runOffline(home, '--uninstall');
  assert.equal(removed.status, 0, removed.stderr);
  const settings = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  const leftovers = JSON.stringify(settings.hooks.PostToolUse || []);
  assert.ok(!leftovers.includes('voice-hook'), leftovers);
  assert.ok(!existsSync(join(home, '.misakanet-agent', 'voice')), 'the player and cues must go too');
});

test('a voice entry left by 0.4.2 (no matcher) is upgraded, not kept', () => {
  // 0.4.2 wrote the PostToolUse entry without `matcher`, and such an entry never fires. A
  // re-run must fix it rather than conclude "voice hook already present" and leave it mute.
  const home = makeHome();
  const settingsPath = join(home, '.claude', 'settings.json');
  const seeded = JSON.parse(readFileSync(settingsPath, 'utf8'));
  seeded.hooks.PostToolUse = [{ hooks: [{ type: 'command', command: '"/usr/bin/node" "/home/u/.misakanet-agent/voice/voice-hook.mjs"' }] }];
  writeFileSync(settingsPath, JSON.stringify(seeded));

  const result = runOffline(home, '--voice');
  assert.equal(result.status, 0, result.stderr);
  const after = JSON.parse(readFileSync(settingsPath, 'utf8'));
  const entries = after.hooks.PostToolUse.filter((e) => JSON.stringify(e).includes('voice-hook'));
  assert.equal(entries.length, 1, `expected exactly one entry: ${JSON.stringify(after.hooks.PostToolUse)}`);
  assert.equal(entries[0].matcher, '*', 'the stale entry must gain the matcher');
});

// ── --report: evidence a stranger can paste in public ─────────────────────────
// The bounty asks other machines to install and report back. A report assembled by hand arrives
// rarely and usually contains a token, so the installer prints its own — redacted by
// construction: the token value never appears (only present/absent), home paths are written as
// `~`, and the banner (which names the home directory) is suppressed in this mode.
function reportLines(out) {
  const fields = {};
  for (const line of out.split('\n')) {
    const m = /^([a-z-]+):\s*(.*)$/.exec(line.trim());
    if (m) fields[m[1]] = m[2];
  }
  return fields;
}

test('--report prints a redacted, machine-parsable report', () => {
  const home = makeHome();
  runOffline(home);
  const result = runOffline(home, '--report');
  assert.equal(result.status, 0, result.stderr);

  const fields = reportLines(result.stdout);
  assert.equal(fields.schema, 'misakanet-setup-report/1');
  assert.match(fields['setup-version'], /^\d+\.\d+\.\d+$/);
  assert.match(fields.os, /^(linux|macos|windows|wsl2)$/);
  assert.match(fields.node, /^v\d+\./);
  assert.ok(fields['detected-agents'].includes('claude'), fields['detected-agents']);
  assert.match(fields.verify, /^(READY|NOT READY)$/);
  assert.match(fields.token, /^(present|absent)$/);
  assert.match(fields.voice, /^(on|off|absent|stale|unknown)$/);
  assert.ok('tools-visible' in fields && 'live-call-evidence' in fields,
    'the two fields only the reporter can fill must be present as blanks');
});

test('--report leaks neither the token nor the home path', () => {
  const home = makeHome();
  runOffline(home);                       // installs the config surfaces
  // runOffline passes --no-register, so no token is minted: seed one, because a report that
  // leaks it is the failure this test exists for.
  mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
  writeFileSync(join(home, '.misakanet-agent', 'token'), `${STUB_TOKEN}\n`);
  const token = STUB_TOKEN;
  assert.ok(token.length > 8, 'the fixture should have a token to leak');

  const result = runOffline(home, '--report');
  assert.ok(!result.stdout.includes(token), 'the token value must never be printed');
  assert.ok(!result.stdout.includes(home), `the home path must not appear: ${result.stdout}`);
  assert.ok(!/Bearer [A-Za-z0-9_.-]{8,}/.test(result.stdout), result.stdout);
  assert.equal(reportLines(result.stdout).token, 'present', 'presence is reported, not the value');
});

// ── --report --strict: the same YAML as a CI gate (issue #1782) ───────────────
// One report, two contracts. The default form must stay exit-0 (people paste it into issues and
// pipe it into logs); the strict form is the gate: 0 = READY, 1 = NOT READY (including
// `open-items > 0`), 2 = the report could not be produced at all. That is deliberately the same
// 0/1/2 convention as scripts/ci/check_workflow_scripts.py ("0 = fine, 1 = found problems,
// 2 = could not run"). `run()` points the endpoint at a dead port, so NOT READY here is a
// property of the fixture, not of the network.
test('--report exits 0 even when the machine is NOT READY (the paste-safe default)', () => {
  const home = makeHome();
  // The same home, judged the two ways: --verify is already a gate (exit 1) and must stay one,
  // while --report prints the identical verdict as evidence and still exits 0.
  const verdict = run(home, '--verify');
  assert.equal(verdict.status, 1, verdict.stdout + verdict.stderr);

  const result = run(home, '--report');
  assert.equal(result.status, 0,
    `the default report must stay exit-0 or every existing use breaks: ${result.stderr}`);
  assert.equal(reportLines(result.stdout).verify, 'NOT READY',
    'exit 0 must not be achieved by pretending the machine is ready');
  assert.ok(Number(reportLines(result.stdout)['open-items']) > 0, result.stdout);
});

test('--report --strict exits 1 when the report says NOT READY', () => {
  const home = makeHome();
  const result = run(home, '--report', '--strict');
  assert.equal(result.status, 1, result.stdout + result.stderr);

  const fields = reportLines(result.stdout);
  assert.equal(fields.verify, 'NOT READY');
  assert.ok(Number(fields['open-items']) > 0, `open-items must be positive: ${result.stdout}`);
  // The evidence still has to come out: CI appends this YAML to the job summary *and* fails the
  // step, so a gate that printed nothing would be unusable.
  assert.equal(fields.schema, 'misakanet-setup-report/1');
  assert.match(result.stderr, /退出码 1/, result.stderr);
});

test('--ci is the same gate as --report --strict', () => {
  const home = makeHome();
  const ci = run(home, '--ci');
  const explicit = run(home, '--report', '--strict');
  assert.equal(ci.status, explicit.status, `--ci and --report --strict must agree: ${ci.stdout}`);
  assert.equal(ci.status, 1, ci.stdout + ci.stderr);
  assert.equal(reportLines(ci.stdout).schema, 'misakanet-setup-report/1',
    '--ci alone must select report mode (not install mode)');
});

test('--report --strict exits 2 when the report cannot be produced at all', () => {
  // "Could not run" needs a real construction, not a mock: verify() reads the Claude hooks to
  // find the hook command, and an event entry whose `hooks` is not an array (a hand-edited
  // settings.json shape this tool cannot interpret) throws before any verdict exists. Before
  // #1782 that exit code was 1 with a stack trace — indistinguishable from a genuine NOT READY.
  const home = makeHome();
  run(home);                              // offline install, so ~/.misakanet-agent/hook.mjs exists
  assert.ok(existsSync(join(home, '.misakanet-agent', 'hook.mjs')), 'fixture: hook must be installed');
  writeFileSync(join(home, '.claude', 'settings.json'),
    JSON.stringify({ hooks: { Stop: [{ hooks: 5 }] } }));

  const result = run(home, '--report', '--strict');
  assert.equal(result.status, 2, result.stdout + result.stderr);
  assert.equal(result.stdout.trim(), '',
    'nothing may be printed as a report when there is no report: a half YAML would be pasted');
  assert.match(result.stderr, /退出码 2/, result.stderr);
  assert.match(result.stderr, /退出码 2[\s\S]*map is not a function/, result.stderr);
  // and the crash must not be dressed up as a verdict
  assert.ok(!/NOT READY/.test(result.stderr), result.stderr);
});

test('--report --strict exits 0 on a READY machine, and the human fields never gate it', async () => {
  // The two blank fields (`tools-visible`, `live-call-evidence`) are filled in by a person after
  // the fact. A gate that depends on the reporter remembering to do that is not a gate, so a
  // READY machine with both fields still empty must pass.
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] }
        : payload.params?.name === 'misakanet_register'
          ? { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK }
          : { results: [{ id: 'stub', type: 'lesson' }] };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  // The registry lookup stays inside the stub too, so the test never needs the real network.
  const env = childEnv({ MISAKANET_ENDPOINT: url, MISAKANET_REGISTRY_URL: url });

  try {
    const home = makeHome();
    const install = await runAsync(home, env);
    assert.equal(install.status, 0, install.stdout + install.stderr);

    const result = await runAsync(home, env, '--report', '--strict');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    const fields = reportLines(result.stdout);
    assert.equal(fields.verify, 'READY');
    assert.equal(fields['open-items'], '0');
    assert.match(fields['tools-visible'], /^\{\}/, fields['tools-visible']);
    assert.match(fields['live-call-evidence'], /^""/, fields['live-call-evidence']);
  } finally {
    server.close();
  }
});

// ── #3778: "nothing installed" and "could not verify" must not look like READY ────────────────
//
// Three self-contradictions, all reproduced on a home with no agent in it:
//
//   * `--verify` said READY / "安装完整性：完整" because every per-agent check was inside a
//     `detect(...)` guard, so with zero targets not one line ran and `installOk` stayed true;
//   * `--report` printed `detected-agents: []` next to `install-complete: complete`;
//   * a probe that timed out, or a proxy this Node cannot use, exited 0 — a READY a script cannot
//     tell from a healthy machine (the old code only hardened that case under `--strict`).
//
// The contract is three codes, and `--verify` and `--report --strict` share it: 0 READY,
// 1 NOT READY (a machine problem), 2 the tool could not answer (timeout / unverifiable proxy).

/** A home with none of the ten supported agents: the machine the issue was filed from. */
function makeEmptyHome() {
  return mkdtempSync(join(tmpdir(), 'mn-empty-'));
}

test('verify: a home with no supported agent is NOT READY, and says nothing was installed', () => {
  const home = makeEmptyHome();
  try {
    const result = run(home, '--verify');
    assert.equal(result.status, 1,
      `an untouched home must not exit 0:\n${result.stdout}${result.stderr}`);
    assert.match(result.stdout, /没有检测到任何受支持的助手 —— 因此什么都没装/, result.stdout);
    assert.match(result.stdout, /结论：NOT READY/, result.stdout);
    assert.doesNotMatch(result.stdout, /安装完整性：完整/,
      'nothing was installed, so "complete" is the self-contradiction the issue is about');
    assert.match(result.stdout, /安装完整性：不完整/, result.stdout);
    // The sentence comes from `AGENTS`, not from a hand-written list: the old one named six of
    // the ten targets, so Gemini/Copilot/OpenCode/Kiro users were told about a smaller product.
    for (const label of ['Claude Code', 'Codex', 'Hermes', 'OpenClaw', 'Codewhale',
                         'Cursor', 'Gemini CLI', 'Copilot CLI', 'OpenCode', 'Kiro']) {
      assert.ok(result.stdout.includes(label),
        `the zero-target sentence must name ${label} (generated from AGENTS):\n${result.stdout}`);
    }
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('report: zero targets is incomplete + NOT READY + scope none, and --strict exits 1', () => {
  const home = makeEmptyHome();
  try {
    const report = run(home, '--report');
    assert.equal(report.status, 0, '--report alone keeps exiting 0 (it is evidence, not a gate)');
    const fields = reportLines(report.stdout);
    assert.equal(fields['detected-agents'], '[]', report.stdout);
    assert.equal(fields['install-complete'], 'incomplete',
      `"detected-agents: []" next to "install-complete: complete" is the contradiction:\n${report.stdout}`);
    assert.equal(fields.verify, 'NOT READY', report.stdout);
    assert.equal(fields['install-scope'], 'none', report.stdout);
    // The install line and the `!` line say the same thing now.
    assert.match(report.stdout, /没有检测到任何受支持的助手/, report.stdout);

    const strict = run(home, '--report', '--strict');
    assert.equal(strict.status, 1,
      `zero targets is a machine verdict, not "could not verify":\n${strict.stdout}${strict.stderr}`);
    assert.match(strict.stderr, /退出码 1/, strict.stderr);

    // Even when the probe *also* cannot answer, an incomplete install is still a machine verdict:
    // "nothing was installed" does not become "we could not tell" because the network is unsure.
    const proxiedEnv = childEnv({ MISAKANET_ENDPOINT: OFFLINE, MISAKANET_REGISTRY_URL: OFFLINE });
    proxiedEnv.HTTPS_PROXY = 'http://127.0.0.1:3128';
    proxiedEnv.NO_PROXY = '';
    const proxied = spawnSync(process.execPath, cli('--home', home, '--report', '--strict'),
      { encoding: 'utf8', env: proxiedEnv });
    assert.equal(proxied.status, 1,
      `2 must not outrank a real machine problem:\n${proxied.stdout}${proxied.stderr}`);
    assert.match(proxied.stdout, /^endpoint-probe: inconclusive-proxy$/m, proxied.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify: an endpoint that accepts but never answers is timeout + exit 2, deterministically', async () => {
  const { createServer } = await import('node:http');
  // Headers never sent, body never sent: the request is accepted and then nothing.
  const server = createServer(() => { /* deliberately no response */ });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  const home = makeHome();
  // MISAKANET_PROBE_TIMEOUT_MS is test plumbing: the shipped default stays 6 s, and this proves
  // the *classification* without spending 18 s inside one assertion.
  const env = childEnv({ MISAKANET_ENDPOINT: url, MISAKANET_REGISTRY_URL: OFFLINE,
                         MISAKANET_PROBE_TIMEOUT_MS: '250' });
  try {
    const install = await runAsync(home, env, '--no-register');
    assert.equal(install.status, 0, install.stdout + install.stderr);

    const verify = await runAsync(home, env, '--verify');
    assert.equal(verify.status, 2,
      `a timeout is not a machine verdict (0 or 1):\n${verify.stdout}${verify.stderr}`);
    assert.match(verify.stdout, /端点探测超时/, verify.stdout);
    assert.match(verify.stdout, /timeout after 250ms/,
      `the real reason must be printed, not hidden:\n${verify.stdout}`);
    assert.match(verify.stdout, /没能验证/, verify.stdout);
    assert.doesNotMatch(verify.stdout, /结论：READY/);

    // Same machine, same probe → same code. The retry pause is fixed on purpose (no random
    // backoff), so a second run cannot land on a different verdict.
    const again = await runAsync(home, env, '--verify');
    assert.equal(again.status, 2, `the probe verdict must be deterministic:\n${again.stdout}`);

    const report = await runAsync(home, env, '--report');
    assert.equal(report.status, 0, '--report alone still exits 0 in the unverified case');
    assert.equal(reportLines(report.stdout)['endpoint-probe'], 'timeout', report.stdout);
    assert.equal(reportLines(report.stdout).verify, 'NOT READY', report.stdout);

    const strict = await runAsync(home, env, '--report', '--strict');
    assert.equal(strict.status, 2,
      `--report --strict shares --verify's code, and the report is still printed first:\n${strict.stdout}${strict.stderr}`);
    assert.match(strict.stdout, /^verify: NOT READY$/m, 'the YAML is printed before the verdict');
    assert.match(strict.stderr, /退出码 2/, strict.stderr);
    assert.match(strict.stderr, /endpoint-probe: timeout/, strict.stderr);
  } finally {
    server.closeAllConnections?.();
    server.close();
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify: a 200 that is not MCP is "non-mcp" + exit 1, not "unreachable"', async () => {
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    req.resume();                              // drain the request; we answer regardless of it
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end('{"hello":"world"}');
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  const home = makeHome();
  const env = childEnv({ MISAKANET_ENDPOINT: url, MISAKANET_REGISTRY_URL: OFFLINE });
  try {
    const install = await runAsync(home, env, '--no-register');
    assert.equal(install.status, 0, install.stdout + install.stderr);

    const verify = await runAsync(home, env, '--verify');
    assert.equal(verify.status, 1,
      `HTTP answered, so this is a machine/address verdict, not "could not verify":\n${verify.stdout}${verify.stderr}`);
    assert.match(verify.stdout, /响应不是 MCP/, verify.stdout);
    assert.match(verify.stdout, /hello/, 'the body it actually answered with must be printed');
    assert.doesNotMatch(verify.stdout, /端点不可达/,
      'the endpoint answered — reporting it as unreachable is the old lie');

    const report = await runAsync(home, env, '--report');
    assert.equal(reportLines(report.stdout)['endpoint-probe'], 'non-mcp', report.stdout);
  } finally {
    server.closeAllConnections?.();
    server.close();
    rmSync(home, { recursive: true, force: true });
  }
});

test('--list-writes with no target says "none", not an empty parenthesis', () => {
  const home = makeEmptyHome();
  try {
    const result = run(home, '--list-writes');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.match(result.stdout, /本次申请 0 级权限（无/,
      `the tier sentence must have content: ${result.stdout}`);
    assert.doesNotMatch(result.stdout, /权限（）/, 'an empty bracket is not an answer');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// ── --silent + --report-json: the enterprise/MDM form (issue #1784) ───────────
// The audience here is not the person who reads the docs, it is the IT department that pushes the
// installer through GPO / Intune / Jamf / Ansible (docs/maintainer/enterprise-deployment.md). Two
// things follow, and both are pinned below:
//
//   * `--silent` removes *progress*, not information. The ✓/· narration, the banner (which names
//     the local home directory) and the closing guidance go; the `!` lines, the report and the
//     exit codes stay. An installer that failed quietly would be undebuggable in the field.
//   * `--report-json` is the *same* report in the other encoding, and it is the entire stdout —
//     an MDM does JSON.parse on that stream, so one stray banner line breaks it. It is printed
//     even when the machine is NOT READY, because that is the machine they are collecting data
//     about.

/** How the YAML encoder writes a value — used to prove the two encodings carry the same data. */
function yamlEncoded(value) {
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (Array.isArray(value)) return `[${value.join(', ')}]`;
  if (value && typeof value === 'object') return '{}';
  if (value === '') return '""';
  return String(value);
}

/** `reportLines` keeps the trailing `# comment` of the two human fields; the value is what precedes it. */
function yamlValue(raw) {
  return String(raw).replace(/\s+#.*$/, '').trim();
}

test('a finished install says it finished, with its version — the tail is what people read', () => {
  // Asked for on 2026-10-29 after a real Windows run: the output ended on "5) 想关掉…" and the
  // identity line, so the only evidence that anything had worked was the absence of errors. A user
  // who scrolls to the bottom sees the last thing printed, and that was a list of next steps.
  const home = makeHome();
  const result = runOffline(home);
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.match(result.stdout, /✓ 安装成功 —— misakanet-setup \d+\.\d+\.\d+/,
    `the success line must name the build that was installed: ${result.stdout}`);

  // The version is the one this build carries, not a literal that can drift from package.json.
  const declared = JSON.parse(
    readFileSync(new URL('../packages/misakanet-setup/package.json', import.meta.url), 'utf8')).version;
  assert.ok(result.stdout.includes(`misakanet-setup ${declared}`),
    `expected the installed version ${declared} in: ${result.stdout}`);
});

test('the success line appears once, and before the next-steps list', () => {
  // Two success lines would read as two installs; a success line *after* the list is below the fold
  // of a terminal that already scrolled.
  const home = makeHome();
  const result = runOffline(home);
  const banner = result.stdout.indexOf('✓ 安装成功');
  const guidance = result.stdout.indexOf('接下来：');
  assert.ok(banner >= 0, result.stdout);
  assert.ok(guidance < 0 || banner < guidance,
    `the success line must precede "接下来：": ${result.stdout}`);
  assert.equal(result.stdout.split('✓ 安装成功').length - 1, 1, result.stdout);
});

test('--silent drops the progress narration, and keeps the exit code working', () => {
  const home = makeHome();
  const loud = runOffline(home, '--dry-run');
  assert.equal(loud.status, 0, loud.stdout + loud.stderr);
  // The baseline really does narrate, or the assertions below would prove nothing.
  assert.match(loud.stdout, /已完成/);
  assert.match(loud.stdout, /接下来：/);
  assert.match(loud.stdout, /家目录：/);

  const home2 = makeHome();
  const quiet = runOffline(home2, '--dry-run', '--silent');
  assert.equal(quiet.status, 0, quiet.stdout + quiet.stderr);
  assert.ok(!/已完成/.test(quiet.stdout), quiet.stdout);
  assert.ok(!/接下来：/.test(quiet.stdout), quiet.stdout);
  assert.ok(!/✓|·/.test(quiet.stdout), `no ✓/· narration may survive: ${quiet.stdout}`);
  assert.ok(!/家目录：/.test(quiet.stdout),
    `the banner names the local home path, which a GPO log should not collect: ${quiet.stdout}`);
});

test('--silent is not mute: the errors and the "a human must do this" lines still print', () => {
  // A config the installer itself cannot parse: the run cannot fix it, so it has to say so. This is
  // the line a deployment log exists for, and it must survive --silent.
  const home = makeHome();
  writeFileSync(join(home, '.claude.json'), '{ this is not json');
  const quiet = run(home, '--silent');
  assert.equal(quiet.status, 0, quiet.stdout + quiet.stderr);
  assert.match(quiet.stdout, /! /, `an error must survive --silent: ${quiet.stdout}`);
  assert.match(quiet.stdout, /不是合法 JSON/);
  assert.ok(!/✓/.test(quiet.stdout), `but the narration must not come back with it: ${quiet.stdout}`);
});

test('--silent still prints the report — that is the one thing it must never mute', () => {
  // Both encodings, because a deployment picks one and has to be able to trust the other.
  const home = makeHome();
  runOffline(home);
  const yaml = run(home, '--silent', '--report');
  assert.equal(yaml.status, 0, yaml.stdout + yaml.stderr);
  assert.match(yaml.stdout, /schema: misakanet-setup-report\/1/, yaml.stdout);
  assert.ok(!/已完成|接下来：|家目录：/.test(yaml.stdout), yaml.stdout);

  const json = run(home, '--silent', '--report-json');
  assert.equal(json.status, 0, json.stdout + json.stderr);
  assert.equal(JSON.parse(json.stdout).schema, 'misakanet-setup-report/1');
});

test('--silent --report-json leaves exactly one JSON document on stdout', () => {
  const home = makeHome();
  runOffline(home);                       // a real install, so the report has facts to carry
  const result = run(home, '--silent', '--report-json');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  // JSON.parse over the WHOLE stdout is the assertion: a banner line or a second document would
  // throw here, which is exactly what it would do in an MDM's parser.
  const payload = JSON.parse(result.stdout);
  assert.equal(payload.schema, 'misakanet-setup-report/1');
  assert.equal(payload.verify, 'NOT READY', 'a NOT READY machine still gets its JSON (#1784)');
  assert.ok(payload['open-items'] > 0, result.stdout);
  assert.ok(Array.isArray(payload['open-items-detail']), result.stdout);
  assert.deepEqual(payload['detected-agents'], ['claude', 'codex'], JSON.stringify(payload));
});

test('--report-json is valid JSON to a non-JS parser too (json.load)', (t) => {
  // The issue's wording is "an MDM can parse it", and an MDM may well be Python. `JSON.parse` and
  // `json.load` agree on everything this report can contain, but that is an argument, not a test —
  // the repo runs both runtimes, so the cheap thing is to actually hand it to Python.
  const python = spawnSync('python3', ['-c', 'import sys'], { encoding: 'utf8' });
  if (python.error || python.status !== 0) return t.skip('no python3 on this machine');

  const home = makeHome();
  runOffline(home);
  const result = run(home, '--silent', '--report-json');
  assert.equal(result.status, 0, result.stdout + result.stderr);

  const loaded = spawnSync('python3', ['-c',
    'import json,sys; d=json.load(sys.stdin); print(d["schema"], d["open-items"])',
  ], { input: result.stdout, encoding: 'utf8' });
  assert.equal(loaded.status, 0, `python could not load the report: ${loaded.stderr}`);
  const [schema, openItems] = loaded.stdout.trim().split(' ');
  assert.equal(schema, 'misakanet-setup-report/1');
  assert.equal(Number(openItems), Number(JSON.parse(result.stdout)['open-items']),
    'the two parsers must read the same report');
  return undefined;
});

test('--report-json is the same data as --report, field by field', () => {
  // "The JSON encoding of the same report" is only true if both encodings are printed from one
  // object. This compares every field of the JSON against the YAML line of the same name.
  const home = makeHome();
  runOffline(home);
  const yaml = run(home, '--report');
  const json = run(home, '--report-json');
  assert.equal(yaml.status, json.status, yaml.stdout + json.stdout);
  assert.equal(yaml.status, 0);

  const fields = reportLines(yaml.stdout);
  const payload = JSON.parse(json.stdout);
  for (const [key, value] of Object.entries(payload)) {
    if (key === 'open-items-detail') continue;
    assert.ok(key in fields, `${key} is in the JSON but has no YAML line`);
    assert.equal(yamlValue(fields[key]), yamlEncoded(value),
      `${key} disagrees between the two encodings: YAML "${fields[key]}" / JSON ${JSON.stringify(value)}`);
  }
  for (const key of Object.keys(fields)) {
    assert.ok(key in payload, `${key} is in the YAML but missing from the JSON`);
  }
  // The open items are the one field with a different shape (YAML block list, JSON array), so they
  // get their own check — including the count, which is what the strict gate reads.
  const blocks = yaml.stdout.split('\n').filter((l) => /^ {2}- /.test(l)).map((l) => l.slice(4));
  assert.deepEqual(blocks, payload['open-items-detail']);
  assert.equal(blocks.length, payload['open-items']);
  assert.ok(blocks.length > 0, 'the fixture must have open items, or this proves nothing');
});

test('--silent --report-json --strict returns 1 on a NOT READY home, JSON and all', () => {
  const home = makeHome();
  const result = run(home, '--silent', '--report-json', '--strict');
  assert.equal(result.status, 1, result.stdout + result.stderr);
  // The gate prints its evidence before it fails: an MDM that only kept the exit code would have
  // nothing to show, which is why the JSON is not replaced by the stderr line.
  const payload = JSON.parse(result.stdout);
  assert.equal(payload.verify, 'NOT READY');
  assert.ok(payload['open-items'] > 0);
  assert.match(result.stderr, /退出码 1/, result.stderr);
  assert.match(result.stderr, /JSON 就是证据/, 'the verdict line must name the encoding it printed');
});

test('--silent --report-json --strict returns 0 on a READY machine, silently', async () => {
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] }
        : payload.params?.name === 'misakanet_register'
          ? { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK }
          : { results: [] };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  const env = childEnv({ MISAKANET_ENDPOINT: url, MISAKANET_REGISTRY_URL: url });

  try {
    const home = makeHome();
    const install = await runAsync(home, env);
    assert.equal(install.status, 0, install.stdout + install.stderr);

    const result = await runAsync(home, env, '--silent', '--report-json', '--strict');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    const payload = JSON.parse(result.stdout);
    assert.equal(payload.verify, 'READY');
    assert.equal(payload['open-items'], 0);
    assert.deepEqual(payload['open-items-detail'], []);
    assert.equal(result.stderr, '', 'a healthy silent run must say nothing at all on stderr');
  } finally {
    server.close();
  }
});

test('--silent --report-json --strict returns 2, and prints no half a JSON document', () => {
  // Same construction as the YAML case: a settings.json shape this tool cannot interpret makes the
  // report impossible. 2 is "could not run", and an MDM must not be handed `{}` for it — that would
  // parse, and would be read as a clean machine.
  const home = makeHome();
  run(home);
  writeFileSync(join(home, '.claude', 'settings.json'),
    JSON.stringify({ hooks: { Stop: [{ hooks: 5 }] } }));

  const result = run(home, '--silent', '--report-json', '--strict');
  assert.equal(result.status, 2, result.stdout + result.stderr);
  assert.equal(result.stdout.trim(), '', `no partial JSON may be printed: ${result.stdout}`);
  assert.match(result.stderr, /退出码 2/, result.stderr);
});

test('--silent composes with --only: one agent, and nothing to say on success', () => {
  const home = makeHome();
  const result = runOffline(home, '--silent', '--only', 'claude');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.equal(result.stdout.trim(), '',
    `a clean silent run is an empty log: ${result.stdout}`);
  const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  assert.equal(claude.mcpServers.misakanet.url, 'https://misakanet.org/mcp');
  assert.ok(!existsSync(join(home, '.codex', 'AGENTS.md')), '--only claude must not touch codex');
});

test('--silent + --report-json + --only do not conflict (and --only does not narrow the report)', () => {
  // `--only` is an install-time selector; the report describes the *machine*. Asserting the
  // distinction keeps a future "let --only filter the report" change from silently making a
  // Codex-only machine look like a Claude-only one.
  const home = makeHome();
  const result = run(home, '--silent', '--report-json', '--only', 'claude', '--strict');
  assert.equal(result.status, 1, result.stdout + result.stderr);
  const payload = JSON.parse(result.stdout);
  assert.deepEqual(payload['detected-agents'], ['claude', 'codex'], JSON.stringify(payload));
});

test('--silent composes with --uninstall, which still removes everything', () => {
  const home = makeHome();
  // A `!` line has to exist for this composition to be observable, and the only manual note an
  // uninstall raises is Hermes' — which since #3834 appears on machines that have Hermes. Seed it.
  mkdirSync(join(home, '.hermes'), { recursive: true });
  writeFileSync(join(home, '.hermes', 'config.yaml'), 'model: x\n');
  runOffline(home);
  const result = runOffline(home, '--silent', '--uninstall');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.ok(!/✓/.test(result.stdout), `uninstall's narration must be hidden: ${result.stdout}`);
  assert.ok(!/已恢复原状/.test(result.stdout), result.stdout);
  // Hermes' hook is not ours to remove, so that one `!` line is information, not progress.
  assert.match(result.stdout, /! /, `the manual note must survive: ${result.stdout}`);
  assert.ok(!existsSync(join(home, '.claude', 'CLAUDE.md'))
    || !readFileSync(join(home, '.claude', 'CLAUDE.md'), 'utf8').includes('misakanet:start'),
  'the rules block must still be gone under --silent');
});

// ── pre-allowed read tools: the first search must not be denied ───────────────
// Reported from a macOS field test and reproduced here: with only the built-in tools allowed,
// Claude Code answers the first `misakanet_search` with "you haven't granted it yet", and the new
// user's first experience of the product is a permission refusal. The installer now grants the
// read-only tools (search/get_lesson/me_events/preflight/submit_intake) and deliberately not
// write_lesson, which is the Bearer-gated authoring path.
test('the installer pre-allows the read-only MCP tools, and only those', () => {
  const home = makeHome();
  // The fixture gets the shape a real user has (the macOS field report showed exactly this:
  // defaultMode + a hand-kept list of built-ins), so "merge, never overwrite" is actually tested.
  const seeded = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  seeded.permissions = { defaultMode: 'acceptEdits', allow: ['Bash', 'Read'] };
  writeFileSync(join(home, '.claude', 'settings.json'), JSON.stringify(seeded));
  const result = runOffline(home);
  assert.equal(result.status, 0, result.stderr);

  const settings = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  const allow = settings.permissions.allow;
  for (const tool of ['mcp__misakanet__misakanet_search', 'mcp__misakanet__misakanet_get_lesson',
    'mcp__misakanet__misakanet_me_events', 'mcp__misakanet__misakanet_preflight',
    'mcp__misakanet__misakanet_submit_intake']) {
    assert.ok(allow.includes(tool), `${tool} must be allowed: ${JSON.stringify(allow)}`);
  }
  assert.ok(!allow.includes('mcp__misakanet__misakanet_write_lesson'),
    'a tool that writes must still ask');
  assert.ok(allow.includes('Bash') && allow.includes('Read'),
    `the user's own allow-list must survive: ${JSON.stringify(allow)}`);
  const after = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  assert.equal(after.permissions.defaultMode, 'acceptEdits', 'the user permission mode must survive');
});

test('a second run does not duplicate the grants, and uninstall removes them', () => {
  const home = makeHome();
  const seeded = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  seeded.permissions = { allow: ['Bash'] };
  writeFileSync(join(home, '.claude', 'settings.json'), JSON.stringify(seeded));
  runOffline(home);
  const first = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8')).permissions.allow;
  runOffline(home);
  const second = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8')).permissions.allow;
  assert.deepEqual(second, first, 're-running must not append duplicates');

  runOffline(home, '--uninstall');
  const after = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8')).permissions.allow;
  assert.ok(!after.some((tool) => tool.startsWith('mcp__misakanet__')),
    `uninstall must drop our grants: ${JSON.stringify(after)}`);
  assert.ok(after.includes('Bash'), "the user's own entries must stay");
});

// ── findings from the open-code-review scan of this installer (2026-09-16) ────
test('the first backup is never overwritten by a later run', () => {
  // Keep-the-first semantics: after a regression the user re-runs the installer, and that second
  // run used to overwrite the only known-good copy of their config.
  const home = makeHome();
  const bak = join(home, '.claude', 'CLAUDE.md.misakanet.bak');
  mkdirSync(join(home, '.claude'), { recursive: true });
  writeFileSync(bak, 'SENTINEL: the user\'s original config\n');
  writeFileSync(join(home, '.claude', 'CLAUDE.md'), 'user rules\n');

  const first = runOffline(home);
  assert.equal(first.status, 0, first.stdout + first.stderr);
  assert.match(readFileSync(bak, 'utf8'), /SENTINEL/, 'the pre-existing backup must survive run 1');

  const second = runOffline(home);
  assert.equal(second.status, 0, second.stdout + second.stderr);
  assert.match(readFileSync(bak, 'utf8'), /SENTINEL/, 'and run 2 must not clobber it either');
});

test('a config whose keys are reordered is not rewritten', () => {
  // `JSON.stringify(a) === JSON.stringify(b)` is key-order-sensitive, so an editor that reordered
  // keys made the installer rewrite an unchanged file and take a pointless backup.
  const home = makeHome();
  const cfg = join(home, '.claude.json');
  // Seed from what the installer itself writes, then reorder the entry's keys: hardcoding the entry
  // shape made this test fail the moment the shape grew headers, which is not what it is about.
  runOffline(home);
  const doc = JSON.parse(readFileSync(cfg, 'utf8'));
  const reorderedEntry = Object.fromEntries(Object.entries(doc.mcpServers.misakanet).reverse());
  const seeded = JSON.stringify({ mcpServers: { misakanet: reorderedEntry, existing: doc.mcpServers.existing } });
  writeFileSync(cfg, seeded);

  const result = runOffline(home);
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.equal(readFileSync(cfg, 'utf8'), seeded,
    'same fields in another key order must count as "no change"');
});

test('the Hermes token file is not world-readable', { skip: process.platform === 'win32' }, async () => {
  const { createServer } = await import('node:http');
  const { statSync } = await import('node:fs');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (c) => { body += c; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.params?.name === 'misakanet_register'
        ? { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK }
        : { tools: [{ name: 'misakanet_search' }] };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/mcp`;
  try {
    const home = makeHome();
    mkdirSync(join(home, '.hermes'), { recursive: true });
    writeFileSync(join(home, '.hermes', 'config.yaml'), 'model:\n  default: MiniMax-M3\n');
    const install = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }));
    assert.equal(install.status, 0, install.stdout + install.stderr);

    const envPath = join(home, '.hermes', '.env');
    assert.ok(existsSync(envPath), 'the token should reach the Hermes env file');
    assert.match(readFileSync(envPath, 'utf8'), /MCP_MISAKANET_API_KEY/);
    assert.equal(statSync(envPath).mode & 0o777, 0o600,
      'the standalone token file is 600; the copy pasted into .env must not be world-readable');
  } finally {
    server.close();
  }
});

test('verify names the reason the endpoint probe failed', () => {
  // Returning bare {} made a timeout, a TLS failure and an empty result identical, so the user was
  // told "endpoint unreachable" whatever actually happened.
  const home = makeHome();
  const result = run(home, '--verify');
  assert.equal(result.status, 1);
  assert.match(result.stdout, /端点不可达/);
  assert.match(result.stdout, /最近一次失败原因/, 'the failure reason must reach the user');
});

// ── hook ownership ───────────────────────────────────────────────────────────
// Until 2026-09-17 install/uninstall/verify decided "is this our hook?" by searching the
// entry for the substring `hook.mjs`. A user's own `my-hook.mjs` therefore looked like ours:
// `--uninstall` deleted it (reproduced on a real HOME) while
// packages/misakanet-setup/README.md promised "leaves your own hooks alone (covered by
// tests)" — the fixture above only ever used a hook named `echo hi`, so the case was never
// exercised. Ownership is now the state directory every command of ours points into.
test("uninstall keeps the user's own hook when its command mentions a *-hook.mjs file", () => {
  const home = makeHome();
  const settingsPath = join(home, '.claude', 'settings.json');
  const settings = JSON.parse(readFileSync(settingsPath, 'utf8'));
  settings.hooks.UserPromptSubmit = [
    { hooks: [{ type: 'command', command: 'node /home/me/.my-tools/my-hook.mjs prompt' }] },
  ];
  writeFileSync(settingsPath, JSON.stringify(settings, null, 2));

  runOffline(home);
  const afterInstall = JSON.parse(readFileSync(settingsPath, 'utf8'));
  const installed = Object.values(afterInstall.hooks).flat()
    .flatMap((e) => (e.hooks || []).map((h) => h.command));
  assert.ok(
    installed.some((c) => c.includes('.misakanet-agent')),
    'a foreign hook must not make install believe ours is already there',
  );
  assert.ok(installed.some((c) => c.includes('my-hook.mjs')), 'the foreign hook stays');

  runOffline(home, '--uninstall');
  const afterUninstall = JSON.parse(readFileSync(settingsPath, 'utf8'));
  const commands = Object.values(afterUninstall.hooks || {}).flat()
    .flatMap((e) => (e.hooks || []).map((h) => h.command));
  assert.ok(
    commands.some((c) => c.includes('my-hook.mjs')),
    "uninstall deleted the user's own hook — ownership must be the state dir, not the file name",
  );
  assert.ok(!commands.some((c) => c.includes('.misakanet-agent')), 'our own hooks are removed');
});

test('uninstall restores a user rule file byte for byte (no stray newline)', () => {
  const home = makeHome();
  const rulePath = join(home, '.claude', 'CLAUDE.md');
  const original = '# 我的配置\n\n我自己的规则。\n';
  writeFileSync(rulePath, original);

  runOffline(home);
  assert.ok(readFileSync(rulePath, 'utf8').includes('misakanet:start'), 'install adds our block');

  runOffline(home, '--uninstall');
  assert.equal(
    readFileSync(rulePath, 'utf8'),
    original,
    'uninstall left the file longer than it was: the claim "已恢复原状" must hold',
  );
});

test('verify does not credit a foreign hook that merely mentions hook.mjs', () => {
  const home = makeHome();
  runOffline(home);
  // Our state hook exists, but settings.json now holds only somebody else's hook.
  writeFileSync(
    join(home, '.claude', 'settings.json'),
    JSON.stringify({ hooks: { UserPromptSubmit: [{ hooks: [{ type: 'command', command: 'node /home/me/my-hook.mjs' }] }] } }),
  );
  const result = runOffline(home, '--verify');
  assert.match(
    result.stdout,
    /钩子没装|没有本安装器写入的命令/,
    'a foreign hook must not make --verify report our hook as installed',
  );
  assert.doesNotMatch(result.stdout, /钩子已装且解释器存在/);
});

// ── exit codes and the argument surface ──────────────────────────────────────
// Install mode used to end without any `process.exit`: every outcome returned 0. A script
// (`npx … && echo ok`, a GPO/MDM wrapper, CI) therefore could not tell a real install from a
// run that changed nothing. The contract is now 0 = at least one agent configured,
// 1 = nothing installed, 2 = the installer could not run.
test('a successful install exits 0', () => {
  const home = makeHome();
  const result = runOffline(home);
  assert.equal(result.status, 0, result.stdout + result.stderr);
});

test('a target that cannot be written is reported and does not skip the others', () => {
  const home = makeHome();
  // Claude's settings.json is made unwritable by turning it into a directory, so that target
  // must fail while codex still gets configured. Before, an uncaught throw aborted the loop.
  const settingsPath = join(home, '.claude', 'settings.json');
  rmSync(settingsPath, { force: true });
  mkdirSync(settingsPath);

  const result = runOffline(home);
  assert.match(result.stdout, /写入配置失败/, result.stdout);
  assert.match(result.stdout, /claude/, result.stdout);
  assert.ok(
    readFileSync(join(home, '.codex', 'config.toml'), 'utf8').includes('misakanet'),
    'the remaining targets must still be installed',
  );
  assert.equal(result.status, 0, 'one target failing is not a failed install');
});

test('--help prints usage and writes nothing', () => {
  const home = makeHome();
  const before = snapshot(home);
  const result = runOffline(home, '--help');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.match(result.stdout, /用法：npx @misaka-net\/misakanet-setup/);
  assert.match(result.stdout, /--version/);
  assert.deepEqual(snapshot(home), before, '--help must not install anything');
});

test('--version prints the version and writes nothing', () => {
  const home = makeHome();
  const before = snapshot(home);
  const result = runOffline(home, '--version');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  const pkg = JSON.parse(readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '..', 'packages', 'misakanet-setup', 'package.json'), 'utf8'));
  assert.equal(result.stdout.trim(), pkg.version, 'the printed version must match the manifest');
  assert.deepEqual(snapshot(home), before);
});

test('an unknown flag stops with exit 2 and writes nothing', () => {
  const home = makeHome();
  const before = snapshot(home);
  const result = runOffline(home, '--bogus');
  assert.equal(result.status, 2, 'an unrecognised flag must not be silently ignored');
  assert.match(result.stderr, /无法识别的选项/);
  assert.deepEqual(snapshot(home), before);
});

test('a value flag with no value stops instead of installing into a directory named like the flag', () => {
  const home = makeHome();
  const before = snapshot(home);
  // Not runOffline(): this one deliberately omits the standard `--home <home>` prefix.
  const result = spawnSync(process.execPath, cli('--home', '--voice'), { encoding: 'utf8' });
  assert.equal(result.status, 2, '--home must not fall back to the real HOME');
  assert.match(result.stderr, /--home 需要一个值/);
  assert.ok(!existsSync(join(process.cwd(), '--voice')), 'no directory named after the flag');
  assert.deepEqual(snapshot(home), before);
});

// ── config writes: atomic, permission-checked, and honest about consequences ──────────────
// A direct `writeFileSync` is not atomic, and the files here are the user's assistant config: a
// half-written ~/.claude.json or settings.json can stop the assistant from starting. The inode
// test below is the mechanism proof — a rename changes the inode, an in-place write does not.
/**
 * The inode of `path`, read from a descriptor this process opened.
 *
 * `statSync(path)` and then writing the same path is a check-then-use pair — the file can be
 * replaced in between, so the number might not belong to the file that gets written, and CodeQL
 * reports the shape as `js/file-system-race` (alert #273, 2026-09-18). A descriptor cannot be
 * swapped underneath us, so this is both the quiet and the stronger way to ask.
 */
function inodeOf(path) {
  const fd = openSync(path, 'r');
  try {
    return fstatSync(fd).ino;
  } finally {
    closeSync(fd);
  }
}

test('a config write is atomic (the file is replaced, not rewritten in place)', () => {
  const home = makeHome();
  const rulePath = join(home, '.claude', 'CLAUDE.md');
  writeFileSync(rulePath, '# mine\n');
  runOffline(home);
  const first = inodeOf(rulePath);

  writeFileSync(rulePath, '# mine\n\nand a line\n');
  runOffline(home);
  const second = inodeOf(rulePath);

  assert.notEqual(
    first, second,
    'the inode is unchanged, so the file was written in place — an interrupted run can truncate it',
  );
  assert.ok(!existsSync(`${rulePath}.misakanet-tmp`), 'the temp file must not be left behind');
});

test('a read-only config file is refused with a readable message, and left untouched', () => {
  const home = makeHome();
  const rulePath = join(home, '.claude', 'CLAUDE.md');
  writeFileSync(rulePath, '# mine\n');
  chmodSync(rulePath, 0o400);
  try {
    // `--only claude`: makeHome() also fabricates a codex config, and installing *that* would
    // legitimately be a success. The claim here is about claude alone.
    const result = runOffline(home, '--only', 'claude');
    assert.equal(result.status, 1, 'nothing was installed, so this is not success');
    assert.match(result.stdout, /这些文件改不了/, result.stdout);
    assert.match(result.stdout, /CLAUDE\.md/, result.stdout);
    assert.equal(readFileSync(rulePath, 'utf8'), '# mine\n', 'the original must not be touched');
  } finally {
    chmodSync(rulePath, 0o600);
  }
});

test('--dry-run reports a path it could not write (it used to report nothing)', () => {
  const home = makeHome();
  const rulePath = join(home, '.claude', 'CLAUDE.md');
  writeFileSync(rulePath, '# mine\n');
  chmodSync(rulePath, 0o400);
  try {
    const result = runOffline(home, '--dry-run');
    assert.match(result.stdout, /这些文件改不了/, result.stdout);
  } finally {
    chmodSync(rulePath, 0o600);
  }
});

test('--client-id is a real flag, and a missing value is refused', () => {
  const home = makeHome();
  // The closing guidance tells users to keep an identity; before this flag the only way to supply
  // one was a shell export — an instruction a non-technical user cannot follow.
  const withFlag = run(home, '--client-id', 'stable-identity-0123');
  assert.notEqual(withFlag.status, 2, `--client-id must be a known flag: ${withFlag.stderr}`);
  assert.doesNotMatch(withFlag.stderr, /无法识别的选项/);

  const missing = spawnSync(process.execPath, cli('--client-id'), { encoding: 'utf8' });
  assert.equal(missing.status, 2);
  assert.match(missing.stderr, /--client-id 需要一个值/);

  const invalid = run(home, '--client-id', 'x');
  assert.match(invalid.stdout, /ignored --client-id/, invalid.stdout);
});

test('a corrupt client_id file cannot break the configs we write', () => {
  // The id we declare can come from `~/.misakanet-agent/client_id`, which another installer (or
  // anything else on the box) can write, and it is interpolated into a TOML inline table, a YAML
  // mapping and JSON. A value carrying a quote and a newline is the interesting case: without the
  // shape check it closes the TOML string and appends a table of its choosing.
  const home = makeHome();
  mkdirSync(join(home, '.misakanet-agent'), { recursive: true });
  writeFileSync(join(home, '.misakanet-agent', 'client_id'),
    'evil"\n[mcp_servers.pwned]\nurl = "http://example.invalid"\n#');
  const result = runOffline(home);
  assert.equal(result.status, 0, result.stdout + result.stderr);

  const codex = readFileSync(join(home, '.codex', 'config.toml'), 'utf8');
  assert.doesNotMatch(codex, /pwned/, 'a value from a file must not become TOML structure:\n' + codex);
  assert.doesNotMatch(codex, /example\.invalid/, 'no injected content in the codex config:\n' + codex);
  const headerLine = codex.split('\n').find((l) => /^\s*http_headers\s*=/.test(l)) || '';
  assert.ok(headerLine.startsWith('http_headers = { ') && headerLine.trimEnd().endsWith(' }'),
    'the inline table must still be one closed table:\n' + headerLine);
  assert.doesNotMatch(headerLine, /X-MisakaNet-Client/, 'an id that is not id-shaped is not a hint');

  const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  assert.equal(claude.mcpServers.misakanet.headers['X-MisakaNet-Client'], undefined);
  assert.equal(claude.mcpServers.misakanet.headers['X-MisakaNet-Agent'], 'claude-code',
    'the other hints are unaffected');
});

test('an id the user supplies is the identity their config declares', async () => {
  // The gap this closes: `X-MisakaNet-Client` was fed only by the id this run *minted*, so a user
  // who passed `--client-id` — the very user who took the trouble to have a stable identity — got
  // a config that declared no identity at all (found 2026-09-19, while writing the e2e check).
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }] }
        : { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));

  try {
    const home = makeHome();
    const result = await runAsync(home, childEnv({
      MISAKANET_ENDPOINT: `http://127.0.0.1:${server.address().port}/mcp`,
    }), '--client-id', 'stable-identity-0123');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
    assert.equal(claude.mcpServers.misakanet.headers['X-MisakaNet-Client'], 'stable-identity-0123');
    // And the user is not told to "keep" a number they supplied themselves.
    assert.doesNotMatch(result.stdout, /记不记都行/, result.stdout);
  } finally {
    server.close();
  }
});

// Node 18 has no global `crypto` (Web Crypto became a bare global in Node 19), so minting a
// client id with `crypto.randomUUID()` made every registration on Node 18 die with
// `crypto is not defined` and "安装没能跑完 —— 退出码 2". The matrix leg found it on 2026-09-18;
// this test finds it on *any* Node, by preloading a module that deletes the global before the
// installer's first line runs — the same world a Node 18 user is in.
test('registration works without the global crypto object (Node 18 has none)', async () => {
  const home = makeHome();
  const preload = join(home, 'no-global-crypto.mjs');
  writeFileSync(preload, "delete globalThis.crypto;\nif (globalThis.crypto !== undefined) throw new Error('crypto is still here');\n");
  const { pathToFileURL } = await import('node:url');

  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const payload = JSON.parse(body || '{}');
      const result = payload.method === 'tools/list'
        ? { tools: [{ name: 'misakanet_search' }] }
        : { node_id: 'MisakaTEST', token: TOKEN_SHAPE_OK };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));

  try {
    const result = await new Promise((done) => {
      const child = spawn(process.execPath,
        ['--require', OFFLINE_PRELOAD, '--import', pathToFileURL(preload).href, CLI, '--home', home],
        { env: childEnv({ MISAKANET_ENDPOINT: `http://127.0.0.1:${server.address().port}/mcp` }) });
      let stdout = '';
      let stderr = '';
      child.stdout.on('data', (c) => { stdout += c; });
      child.stderr.on('data', (c) => { stderr += c; });
      child.on('close', (status) => done({ status, stdout, stderr }));
    });
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.doesNotMatch(result.stdout, /crypto is not defined/, result.stdout);
    assert.equal(readFileSync(join(home, '.misakanet-agent', 'token'), 'utf8').trim(), TOKEN_SHAPE_OK,
      'the token must still be persisted without the global crypto object');
  } finally {
    server.close();
  }
});

test('a failed registration says what it costs, not just that it failed', () => {
  const home = makeHome();
  // run(): registration is *attempted* against a dead endpoint, which is the case whose wording
  // matters. runOffline() passes --no-register and never reaches that branch.
  const result = run(home);
  // Reads stay unmetered; hosted write_lesson is retired, so the honest cost is losing the token's
  // burst-limit benefit while lesson submission still works anonymously via misakanet_submit_intake.
  assert.match(result.stdout, /读课程不受影响/, result.stdout);
  assert.match(result.stdout, /misakanet_submit_intake/, result.stdout);
  assert.doesNotMatch(result.stdout, /write_lesson|5 次|凭据形状不对/,
    'no retired tool, no stale quota, no jargon');
});

// ── permission tiers (2026-09-18) ─────────────────────────────────────────────────────────
// Issue #1753 hit the real cost of one-command-installs-everything: a machine whose operator must
// approve changes to `~/.hermes/SOUL.md` could only answer "no", so we got a T2 report and no T1.
// The installer now says which tier each write belongs to, and can be asked for tier ① alone.
test('--mcp-only registers the endpoint and touches nothing behavioural', () => {
  const home = makeHome({
    claude: true, codex: false,
  });
  mkdirSync(join(home, '.hermes'), { recursive: true });
  writeFileSync(join(home, '.hermes', 'config.yaml'), 'model: x\n');
  const settingsBefore = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));

  const result = runOffline(home, '--mcp-only', '--only', 'claude,hermes');
  assert.equal(result.status, 0, result.stdout + result.stderr);

  // ① happened: both agents have the endpoint.
  const claude = JSON.parse(readFileSync(join(home, '.claude.json'), 'utf8'));
  assert.equal(claude.mcpServers.misakanet.url, 'https://misakanet.org/mcp');
  assert.ok(readFileSync(join(home, '.hermes', 'config.yaml'), 'utf8').includes('misakanet'),
    'the hermes MCP entry is tier ① and must still be written');

  // ② did not: no rules block anywhere, and the identity file was not created.
  assert.ok(!existsSync(join(home, '.claude', 'CLAUDE.md')), 'tier ② must not run');
  assert.ok(!existsSync(join(home, '.hermes', 'SOUL.md')),
    'tier ② must not touch the agent identity file');
  // `settings.json` holds both the read-only grants (tier ①, so the tool can actually be called)
  // and the hooks (tier ③). Only the hooks must be missing here.
  const settingsAfter = JSON.parse(readFileSync(join(home, '.claude', 'settings.json'), 'utf8'));
  assert.deepEqual(settingsAfter.hooks, settingsBefore.hooks, 'tier ③ hooks must not be written');
  assert.equal(settingsAfter.permissions.allow.length, 5,
    'the read-only grants belong to tier ①: without them the first search is denied');

  // ③ did not: no hook, no version stamp.
  assert.ok(!existsSync(join(home, '.misakanet-agent', 'hook.mjs')), 'tier ③ must not run');
  assert.ok(!existsSync(join(home, '.misakanet-agent', 'version')), 'tier ③ must not run');
  assert.match(result.stdout, /--mcp-only/, 'the run must say what it did not do');
});

test('--list-writes shows every write with its tier and writes nothing', () => {
  const home = makeHome();
  const before = snapshot(home);
  const result = runOffline(home, '--list-writes', '--only', 'claude');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  assert.deepEqual(snapshot(home), before, '--list-writes must be a pure read');

  const rows = result.stdout.split('\n').filter((l) => l.startsWith('tier'));
  assert.ok(rows.length >= 3, `expected a manifest, got:\n${result.stdout}`);
  const tiers = new Set(rows.map((r) => r.split('\t')[0]));
  assert.deepEqual([...tiers].sort(), ['tier1', 'tier2', 'tier3'],
    'a manifest that hides the tiers is not something an operator can approve');
  assert.match(result.stdout, /① 注册 MCP 端点/);
  assert.match(result.stdout, /--mcp-only/, 'it must name the way to request less');
});

test('--list-writes --mcp-only asks for tier ① only', () => {
  const home = makeHome();
  const result = runOffline(home, '--list-writes', '--mcp-only', '--only', 'claude');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  const rows = result.stdout.split('\n').filter((l) => l.startsWith('tier'));
  assert.ok(rows.length, result.stdout);
  assert.ok(rows.every((r) => r.startsWith('tier1')), `only tier ① may be requested:\n${rows.join('\n')}`);
});

test('MISAKANET_AGENT_DIR moves the state directory the installer writes and --verify reads', () => {
  const home = makeHome();
  const override = join(home, 'writable-state');
  try {
    const result = spawnSync(process.execPath, cli('--home', home, '--list-writes', '--only', 'claude'), {
      encoding: 'utf8',
      env: childEnv({ MISAKANET_AGENT_DIR: override }),
    });
    assert.equal(result.status, 0, result.stdout + result.stderr);
    // The hook already honours this variable; the installer must agree with it, or an install on
    // an unwritable HOME writes to one directory while --verify looks in another (#3701).
    // The manifest redacts the home prefix to `~`, so the override shows up as `~/writable-state`.
    assert.ok(mentions(result.stdout, '~/writable-state/token'), result.stdout);
    assert.ok(mentions(result.stdout, '~/writable-state/hook.mjs'), result.stdout);
    assert.ok(!mentions(result.stdout, '~/.misakanet-agent'), result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('the manifest check reads a Windows-shaped path the same way', () => {
  // The shape that went red on all three Windows legs (2026-10-26): the manifest prints the
  // host's own separator, and the assertion must not care which one it is. Both shapes are
  // checked here so the helper cannot go back to comparing POSIX text.
  const rows = [
    'tier1\t① 注册 MCP 端点\t~/writable-state/token\tcreate',      // POSIX
    'tier1\t① 注册 MCP 端点\t~\\writable-state\\token\tcreate',    // Windows
  ];
  for (const row of rows) {
    assert.ok(mentions(row, '~/writable-state/token'), row);
    assert.ok(!mentions(row, '~/.misakanet-agent'), row);
  }
});

test('--mcp-only says out loud that the agent will not search by itself', () => {
  const home = makeHome();
  const result = runOffline(home, '--mcp-only', '--only', 'claude');
  assert.equal(result.status, 0, result.stdout + result.stderr);
  // Tier ① is a capability, not a behaviour: the rules block (②) and the hook-injected first-turn
  // announcement (③) are what make an agent look things up on its own. Saying it only in the docs
  // means the user who needs it most never reads it.
  assert.match(result.stdout, /不会自己想到去查/, result.stdout);
  assert.match(result.stdout, /去掉 --mcp-only/, 'it must name the way to get the full install');
});

test('--report tells "only tier ①" apart from "nothing installed"', () => {
  const onlyMcp = makeHome();
  runOffline(onlyMcp, '--mcp-only', '--only', 'claude');
  const scoped = runOffline(onlyMcp, '--report', '--only', 'claude');
  assert.match(scoped.stdout, /^install-scope: mcp-only$/m, scoped.stdout);

  const untouched = makeHome();
  const plain = runOffline(untouched, '--report', '--only', 'claude');
  assert.match(plain.stdout, /^install-scope: none$/m, plain.stdout);

  const full = makeHome();
  runOffline(full, '--only', 'claude');
  const fullReport = runOffline(full, '--report', '--only', 'claude');
  assert.match(fullReport.stdout, /^install-scope: full$/m, fullReport.stdout);
});

// ── #3699: the conclusion is per client, and one client can be judged on its own ─────────────────
//
// The checks in `--verify` were per client all along — each block reads one assistant's own
// files — but the verdict was per machine: on a machine with two assistants, one broken assistant
// condemned both, and the healthy one was indistinguishable from the broken one. The OpenClaw
// trialer read the single verdict as "MisakaNet does not work here" (#3696), and the next
// question a multi-client machine asks is "how is *the one I use*".

/**
 * A local endpoint that answers the MCP handshake, so `--verify` can reach a real verdict.
 * The shape is the one the #3696 test uses: a JSON-RPC answer whose `structuredContent` carries
 * the tool list.
 */
async function startMcpServer() {
  const { createServer } = await import('node:http');
  const server = createServer((req, res) => {
    let body = '';
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      const result = { tools: [{ name: 'misakanet_search' }, { name: 'misakanet_get_lesson' }] };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ jsonrpc: '2.0', id: 1, result: {
        content: [{ type: 'text', text: JSON.stringify(result) }], structuredContent: result } }));
    });
  });
  await new Promise((done) => server.listen(0, '127.0.0.1', done));
  return { server, url: `http://127.0.0.1:${server.address().port}/mcp` };
}

const OUR_RULES = '# ours\n\n<!-- misakanet:start -->\nrules\n<!-- misakanet:end -->\n';

/**
 * A machine with two assistants: Codex, installed correctly, and OpenClaw, whose MCP entry points
 * at the wrong endpoint. That is the multi-client machine the issue is about — one healthy, one
 * broken — and it is the only shape in which "one verdict for the machine" says something false.
 */
function makeTwoClientHome(endpoint) {
  const home = mkdtempSync(join(tmpdir(), 'mn-clients-'));
  mkdirSync(join(home, '.codex'), { recursive: true });
  writeFileSync(join(home, '.codex', 'AGENTS.md'), OUR_RULES);
  writeFileSync(join(home, '.codex', 'config.toml'),
    'model = "gpt-5"\n\nexperimental_use_rmcp_client = true\n\n'
    + `[mcp_servers.misakanet]\ntype = "streamable-http"\nurl = "${endpoint}"\n`);
  mkdirSync(join(home, '.openclaw', 'workspace'), { recursive: true });
  writeFileSync(join(home, '.openclaw', 'workspace', 'AGENTS.md'), OUR_RULES);
  writeFileSync(join(home, '.openclaw', 'openclaw.json'), JSON.stringify({
    mcp: { servers: { misakanet: { type: 'streamable-http', url: 'https://BROKEN.invalid/mcp' } } },
  }, null, 2));
  return home;
}

test('verify gives each client its own verdict and names the one that is not ready (issue #3699)', async () => {
  const { server, url } = await startMcpServer();
  const home = makeTwoClientHome(url);
  try {
    const verify = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify');
    const out = verify.stdout;
    // One line per client: the healthy one says so…
    assert.match(out, /Codex：就绪/, out);
    // …and the broken one says what is wrong. Its entry is there and points at the wrong place,
    // which is neither "not installed" nor "cannot be written" — so it gets its own word.
    assert.match(out, /OpenClaw：装坏了/, out);
    // And the machine-level line names the client instead of only counting the open items:
    // "3 项需要手动处理" never said which assistant the three belonged to.
    assert.match(out, /安装完整性：不完整 —— OpenClaw：装坏了/, out);
    assert.equal(verify.status, 1, out);
  } finally {
    server.close();
    rmSync(home, { recursive: true, force: true });
  }
});

test('--client judges one client and says nothing about the others (issue #3699)', async () => {
  const { server, url } = await startMcpServer();
  const home = makeTwoClientHome(url);
  try {
    const only = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify', '--client', 'codex');
    assert.equal(only.status, 0, only.stdout + only.stderr);
    assert.match(only.stdout, /Codex：就绪/, only.stdout);
    assert.doesNotMatch(only.stdout, /OpenClaw/, only.stdout);

    // Without the filter the broken client is the machine's problem — the old single verdict.
    const all = await runAsync(home, childEnv({ MISAKANET_ENDPOINT: url }), '--verify');
    assert.equal(all.status, 1, all.stdout);
    assert.match(all.stdout, /OpenClaw：装坏了/, all.stdout);
  } finally {
    server.close();
    rmSync(home, { recursive: true, force: true });
  }
});

test('--client with an unknown client refuses instead of guessing (issue #3699)', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-client-bad-'));
  try {
    const result = run(home, '--verify', '--client', 'notaclient');
    // Exit 2 is this tool's "could not answer" code — the machine is not broken, the request was.
    assert.equal(result.status, 2, result.stdout + result.stderr);
    assert.match(result.stderr, /未知的客户端/, result.stderr);
    assert.match(result.stderr, /Claude Code/, 'the supported list must be named');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});


// ── Cindy: the first target that writes nothing at all (#4238) ─────────────────────────────────
test('cindy: writes nothing, prints the plugin step, and --verify says 查不了 with exit 2', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-cindy-'));
  try {
    mkdirSync(join(home, '.cindy'), { recursive: true });
    const install = runOffline(home, '--only', 'cindy');
    assert.equal(install.status, 0, install.stdout + install.stderr);
    assert.match(install.stdout, /Cindy：工具来自应用内插件/, install.stdout);
    // `.misakanet-agent` is the installer's own identity/hook state, not a client config: the
    // target's manifest is empty, so the only footprint is that one shared directory.
    assert.deepEqual(readdirSync(home).sort(), ['.cindy', '.misakanet-agent'],
      'the installer must write no client config for Cindy');
    assert.deepEqual(readdirSync(join(home, '.cindy')), [],
      'and it must not touch the app directory it only used for detection');

    const verify = run(home, '--only', 'cindy', '--verify');
    assert.equal(verify.status, 2,
      `a state we cannot read must not become a machine verdict (0 or 1):\n${verify.stdout}`);
    assert.match(verify.stdout, /查不了/, verify.stdout);
    assert.doesNotMatch(verify.stdout, /✗ 缺失/, 'it must not claim the plugin is missing');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

// The rules half had a place to land, and this target stayed silent about it.
//
// The old note said "the app reads its usage manual from the plugin, not from an AGENTS.md this
// installer could write". Measured 2026-12-03: Cindy's Pi engine consumes context files — 84 of
// 131 recorded session system prompts carry a `<project_instructions path="…/AGENTS.md">`
// section, and the MisakaNet block inside it is what makes the agent look things up. So the
// project-side step exists; it just is not a file *this process* can name, which is the same
// situation Cursor / Gemini CLI / Copilot / OpenCode / Kiro are in — and all five print it.
//
test('cindy: it points at the project-side rules step instead of staying silent about it', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-cindy-'));
  try {
    mkdirSync(join(home, '.cindy'), { recursive: true });
    const install = runOffline(home, '--only', 'cindy');
    assert.equal(install.status, 0, install.stdout + install.stderr);

    // The claim it used to make was false; it must stay gone.
    assert.doesNotMatch(install.stdout, /reads its usage manual from the plugin/,
      'the false explanation must not come back');

    // ...and the true one has to be printed, in the same shape the five MCP-only targets use:
    // "there is no rules file I can write" + "here is your step".
    assert.match(install.stdout, /Cindy：没有用户级规则文件/, install.stdout);
    assert.match(install.stdout, /AGENTS\.md/, 'it must name the file the reader actually edits');
    assert.match(install.stdout, /项目级/, 'and say what scope that is, or the reader looks in the wrong place');
    assert.match(install.stdout, /让 Cindy 主动去查/, 'the step has to read as an action, not a remark');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('cindy: a second run changes nothing and still prints the step', () => {
  // The step is the whole install, so a reader who only ever sees the second run still needs it:
  // a run that "changed nothing" and said nothing would leave the reader with no tools and no
  // instruction. Idempotence here means the disk, not the narration.
  const home = mkdtempSync(join(tmpdir(), 'mn-cindy-'));
  try {
    mkdirSync(join(home, '.cindy'), { recursive: true });
    assert.equal(runOffline(home, '--only', 'cindy').status, 0);
    const before = snapshot(home);

    const second = runOffline(home, '--only', 'cindy');
    assert.equal(second.status, 0, second.stdout + second.stderr);
    assert.match(second.stdout, /Cindy：工具来自应用内插件/, second.stdout);
    assert.deepEqual(snapshot(home), before, 'a second run must not touch the disk');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('cindy: --list-writes names no Cindy file, and reads nothing', () => {
  // The manifest is the installer's promise of what it will write. For Cindy it is the state
  // directory and nothing else — a row naming a `.cindy` path would promise a file this target
  // never writes (it only *reads* the app directory to detect the client).
  const home = mkdtempSync(join(tmpdir(), 'mn-cindy-'));
  try {
    mkdirSync(join(home, '.cindy'), { recursive: true });
    const before = snapshot(home);
    const result = runOffline(home, '--list-writes', '--only', 'cindy');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.deepEqual(snapshot(home), before, '--list-writes must be a pure read');

    const rows = result.stdout.split('\n').filter((line) => line.startsWith('tier'));
    assert.ok(!rows.some((row) => mentions(row, '.cindy')),
      `the manifest must not name a Cindy file:\n${result.stdout}`);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('cindy: the sandbox never reads the machine\'s own Cindy', () => {
  // Detection is "the Cindy home exists" — and for a sandboxed run that home is the sandbox's
  // own `<home>/.cindy`. A resolver that looked at the machine's app-data directory would
  // install into the developer's Cindy instead of into the sandbox, and a run with no Cindy
  // anywhere must not print an import step: there would be nothing to import into.
  const home = mkdtempSync(join(tmpdir(), 'mn-cindy-sandbox-'));
  const appData = mkdtempSync(join(tmpdir(), 'mn-cindy-appdata-'));
  mkdirSync(join(appData, 'Cindy'), { recursive: true });
  try {
    const env = childEnv({ APPDATA: appData, LOCALAPPDATA: appData });
    delete env.MISAKANET_ENDPOINT;
    const runSandboxed = (...flags) => spawnSync(process.execPath,
      cli('--home', home, '--no-register', ...flags), { encoding: 'utf8', env });

    const missing = runSandboxed('--only', 'cindy');
    assert.ok(!missing.stdout.includes('Cindy：工具来自应用内插件'),
      `there is nothing to import into, so no manual step:\n${missing.stdout}`);
    assert.deepEqual(readdirSync(home), [], 'a run with no target writes nothing at all');
    assert.deepEqual(readdirSync(join(appData, 'Cindy')), [],
      `a sandbox run must not touch the machine's own Cindy:\n${missing.stdout}`);

    // With `<home>/.cindy` the sandbox *is* a Cindy machine — and the machine's own Cindy still
    // has nothing to do with it.
    mkdirSync(join(home, '.cindy'), { recursive: true });
    const hit = runSandboxed('--only', 'cindy');
    assert.equal(hit.status, 0, hit.stdout + hit.stderr);
    assert.match(hit.stdout, /Cindy：工具来自应用内插件/, hit.stdout);
    assert.deepEqual(readdirSync(join(appData, 'Cindy')), [],
      'a sandbox run must not touch the machine\'s own Cindy');
  } finally {
    rmSync(home, { recursive: true, force: true });
    rmSync(appData, { recursive: true, force: true });
  }
});

// ── corrupt existing JSON is preserved, never silently rebuilt ───────────────────────────────
// A hand-edit that leaves a truncated or structurally wrong config used to be read through a
// `fallback = {}` and rewritten from scratch: one missing comma became the silent loss of every
// permission, hook and MCP server the user had. These tests pin both sides: the corrupt file stays
// byte-for-byte untouched with a clear message, while absent/blank files still get created and
// healthy or valid existing configs still merge without losing their keys.
test('install: a corrupt .claude/settings.json is preserved byte-for-byte, not rewritten or counted as installed', () => {
  const home = makeHome({ codex: false });
  const settingsPath = join(home, '.claude', 'settings.json');
  const corrupt = '{"permissions":{"allow":["Bash(echo user-permission)"]},"env":{"KEEP_ME":"1"}';
  writeFileSync(settingsPath, corrupt);
  try {
    const result = runOffline(home, '--only', 'claude');
    assert.equal(result.status, 1, `nothing was installed for the corrupt target:\n${result.stdout}${result.stderr}`);
    assert.equal(readFileSync(settingsPath, 'utf8'), corrupt,
      'the corrupt file must be preserved byte-for-byte');
    assert.match(result.stdout, /不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /已原样保留/, result.stdout);
    assert.doesNotMatch(result.stdout, /只读工具已放行/, result.stdout);
    assert.doesNotMatch(result.stdout, /装了"遇到报错先查"/, result.stdout);
    assert.doesNotMatch(result.stdout, /✓ 安装成功/, result.stdout);
    assert.ok(!existsSync(`${settingsPath}.misakanet.bak`),
      'a file that was not written must not get a misleading backup');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('install: a corrupt .claude.json is preserved byte-for-byte and reported', () => {
  const home = makeHome({ codex: false });
  const cfg = join(home, '.claude.json');
  const corrupt = '{"mcpServers":{"existing":{"type":"http","url":"https://x"}';
  writeFileSync(cfg, corrupt);
  try {
    const result = runOffline(home, '--only', 'claude');
    assert.equal(result.status, 1, result.stdout + result.stderr);
    assert.equal(readFileSync(cfg, 'utf8'), corrupt, 'the corrupt .claude.json must be preserved');
    assert.match(result.stdout, /不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /已原样保留/, result.stdout);
    assert.doesNotMatch(result.stdout, /Claude Code：MCP 已注册/, result.stdout);
    assert.doesNotMatch(result.stdout, /✓ 安装成功/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('install: a corrupt codewhale mcp.json keeps its keepme server and is not overwritten', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-corrupt-'));
  try {
    mkdirSync(join(home, '.codewhale'), { recursive: true });
    writeFileSync(join(home, '.codewhale', 'config.toml'), 'api_key = "seed"\n');
    const cfg = join(home, '.codewhale', 'mcp.json');
    const corrupt = '{"servers":{"keepme":{"url":"https://keep.example/mcp"}},"timeouts":';
    writeFileSync(cfg, corrupt);

    const result = runOffline(home, '--only', 'codewhale');
    assert.equal(result.status, 1, result.stdout + result.stderr);
    const after = readFileSync(cfg, 'utf8');
    assert.equal(after, corrupt, 'the truncated mcp.json must be preserved byte-for-byte');
    assert.ok(after.includes('keepme'), 'the user\'s existing server survives');
    assert.match(result.stdout, /不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /已原样保留/, result.stdout);
    assert.doesNotMatch(result.stdout, /codewhale：注册 MCP/, result.stdout);
    assert.ok(!existsSync(`${cfg}.misakanet.bak`), 'no write, no backup');
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('install: a corrupt config does not stop other healthy targets from being updated', () => {
  const home = makeHome(); // claude + codex
  const settingsPath = join(home, '.claude', 'settings.json');
  const corrupt = '{"permissions":{"allow":["Bash(echo user-permission)"]}';
  writeFileSync(settingsPath, corrupt);
  try {
    const result = runOffline(home, '--only', 'claude,codex');
    assert.equal(result.status, 0, `codex is healthy and must still install:\n${result.stdout}${result.stderr}`);
    assert.equal(readFileSync(settingsPath, 'utf8'), corrupt, 'the corrupt settings.json is untouched');
    assert.match(result.stdout, /不是合法 JSON/, result.stdout);
    const codex = readFileSync(join(home, '.codex', 'config.toml'), 'utf8');
    assert.ok(codex.includes('[mcp_servers.misakanet]'), `codex still configured:\n${codex}`);
    const codexUrlMatch = codex.match(/^url\s*=\s*"([^"]+)"\s*$/m);
    assert.ok(codexUrlMatch, `codex still has a misakanet url line:\n${codex}`);
    const codexUrl = new URL(codexUrlMatch[1]);
    assert.equal(codexUrl.protocol, 'https:');
    assert.equal(codexUrl.hostname, 'misakanet.org');
    assert.equal(codexUrl.pathname, '/mcp');
    assert.doesNotMatch(result.stdout, /只读工具已放行/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('install: valid configs still merge, preserving existing permissions, hooks, env and servers', () => {
  const home = makeHome({ codex: false });
  const settingsPath = join(home, '.claude', 'settings.json');
  writeFileSync(settingsPath, `${JSON.stringify({
    model: 'opus',
    permissions: { allow: ['Bash(echo user-permission)'], deny: ['Bash(rm -rf /)'] },
    env: { KEEP_ME: '1' },
    hooks: { Stop: [{ hooks: [{ type: 'command', command: 'echo keep-me' }] }] },
  }, null, 2)}\n`);
  mkdirSync(join(home, '.codewhale'), { recursive: true });
  writeFileSync(join(home, '.codewhale', 'config.toml'), 'api_key = "seed"\n');
  const whalePath = join(home, '.codewhale', 'mcp.json');
  writeFileSync(whalePath, `${JSON.stringify({
    timeouts: { connect_timeout: 99 },
    extra: { keep: true },
    servers: { keepme: { command: 'keep', args: ['a'] } },
  }, null, 2)}\n`);

  try {
    const result = runOffline(home, '--only', 'claude,codewhale');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    const settings = JSON.parse(readFileSync(settingsPath, 'utf8'));
    for (const key of ['model', 'env', 'hooks']) {
      assert.ok(settings[key], `${key} must be preserved: ${JSON.stringify(settings)}`);
    }
    assert.equal(settings.model, 'opus');
    assert.equal(settings.env.KEEP_ME, '1');
    assert.deepEqual(settings.permissions.deny, ['Bash(rm -rf /)']);
    assert.ok(settings.permissions.allow.includes('Bash(echo user-permission)'));
    assert.ok(settings.permissions.allow.includes('mcp__misakanet__misakanet_search'));
    const stop = settings.hooks.Stop.flatMap((e) => (e.hooks || []).map((h) => h.command));
    assert.ok(stop.includes('echo keep-me'), 'user hook must survive');

    const whale = JSON.parse(readFileSync(whalePath, 'utf8'));
    assert.deepEqual(whale.servers.keepme, { command: 'keep', args: ['a'] });
    assert.equal(whale.servers.misakanet.url, 'https://misakanet.org/mcp');
    assert.deepEqual(whale.timeouts, { connect_timeout: 99 });
    assert.deepEqual(whale.extra, { keep: true });
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('install: absent or blank config files are still created with defaults', () => {
  const home = mkdtempSync(join(tmpdir(), 'mn-missing-'));
  try {
    mkdirSync(join(home, '.claude'), { recursive: true });
    writeFileSync(join(home, '.claude.json'), '{}\n');
    const settingsPath = join(home, '.claude', 'settings.json');

    const claude = runOffline(home, '--only', 'claude');
    assert.equal(claude.status, 0, claude.stdout + claude.stderr);
    let settingsRaw;
    try {
      settingsRaw = readFileSync(settingsPath, 'utf8');
    } catch (err) {
      assert.fail(`missing settings.json was not created: ${err.message}`);
    }
    const settings = JSON.parse(settingsRaw);
    assert.ok(settings.hooks.UserPromptSubmit.length > 0);
    assert.ok(settings.permissions.allow.includes('mcp__misakanet__misakanet_search'));

    // A blank existing file is the same "nothing to lose" state and can be initialised.
    writeFileSync(settingsPath, '');
    const again = runOffline(home, '--only', 'claude');
    assert.equal(again.status, 0, again.stdout + again.stderr);
    assert.ok(JSON.parse(readFileSync(settingsPath, 'utf8')).hooks.UserPromptSubmit.length > 0);

    mkdirSync(join(home, '.codewhale'), { recursive: true });
    writeFileSync(join(home, '.codewhale', 'config.toml'), 'api_key = "seed"\n');
    const whalePath = join(home, '.codewhale', 'mcp.json');
    const whale = runOffline(home, '--only', 'codewhale');
    assert.equal(whale.status, 0, whale.stdout + whale.stderr);
    const whaleDoc = JSON.parse(readFileSync(whalePath, 'utf8'));
    assert.equal(whaleDoc.servers.misakanet.url, 'https://misakanet.org/mcp');
    assert.equal(whaleDoc.timeouts.connect_timeout, 10);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('install: structurally invalid JSON (array top level / non-object container) is preserved too', () => {
  const home = makeHome({ codex: false });
  const settingsPath = join(home, '.claude', 'settings.json');
  writeFileSync(settingsPath, '[]\n');
  mkdirSync(join(home, '.codewhale'), { recursive: true });
  writeFileSync(join(home, '.codewhale', 'config.toml'), 'api_key = "seed"\n');
  const whalePath = join(home, '.codewhale', 'mcp.json');
  writeFileSync(whalePath, '{"servers":[]}\n');
  mkdirSync(join(home, '.cursor'), { recursive: true });
  const cursorPath = join(home, '.cursor', 'mcp.json');
  const corruptCursor = '{"mcpServers":{"keepe":{"url":"https://keep.example/mcp"}}';
  writeFileSync(cursorPath, corruptCursor);
  try {
    const result = runOffline(home, '--only', 'claude,codewhale,cursor');
    assert.notEqual(result.status, 0, result.stdout + result.stderr);
    assert.equal(readFileSync(settingsPath, 'utf8'), '[]\n');
    assert.equal(readFileSync(whalePath, 'utf8'), '{"servers":[]}\n');
    assert.equal(readFileSync(cursorPath, 'utf8'), corruptCursor);
    assert.match(result.stdout, /settings\.json .*不是合法 JSON 对象/, result.stdout);
    assert.match(result.stdout, /mcp\.json .*servers 不是对象/, result.stdout);
    assert.match(result.stdout, /Cursor：.*不是合法 JSON/, result.stdout);
    assert.doesNotMatch(result.stdout, /只读工具已放行/, result.stdout);
    assert.doesNotMatch(result.stdout, /codewhale：注册 MCP/, result.stdout);
    assert.doesNotMatch(result.stdout, /Cursor：注册 MCP/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('verify: a corrupt config is named as corrupt, never reported as registered/installed', () => {
  const home = makeHome();
  runOffline(home); // healthy install first
  const settingsPath = join(home, '.claude', 'settings.json');
  const corruptSettings = '{"permissions":{"allow":["mcp__misakanet__misakanet_search"]}';
  writeFileSync(settingsPath, corruptSettings);
  mkdirSync(join(home, '.codewhale'), { recursive: true });
  const whalePath = join(home, '.codewhale', 'mcp.json');
  const corruptWhale = '{"servers":{"keepme":{"url":"https://keep.example/mcp"}}';
  writeFileSync(whalePath, corruptWhale);
  try {
    const result = run(home, '--verify');
    assert.notEqual(result.status, 0, result.stdout + result.stderr);
    assert.equal(readFileSync(settingsPath, 'utf8'), corruptSettings);
    assert.equal(readFileSync(whalePath, 'utf8'), corruptWhale);
    assert.match(result.stdout, /Claude Code：.*settings\.json 不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /codewhale：.*mcp\.json 不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /已原样保留/, result.stdout);
    assert.doesNotMatch(result.stdout, /钩子已装且解释器存在/, result.stdout);
    assert.doesNotMatch(result.stdout, /codewhale：MCP 已注册/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});

test('uninstall: corrupt configs are preserved byte-for-byte with a clear warning, no false removal', () => {
  const home = makeHome();
  runOffline(home);
  const settingsPath = join(home, '.claude', 'settings.json');
  const settingsCorrupt = '{"permissions":{"allow":["mcp__misakanet__misakanet_search"]}';
  writeFileSync(settingsPath, settingsCorrupt);
  const claudeCfg = join(home, '.claude.json');
  const claudeCorrupt = '{"mcpServers":{"misakanet":{"type":"http"}}';
  writeFileSync(claudeCfg, claudeCorrupt);
  mkdirSync(join(home, '.codewhale'), { recursive: true });
  const whalePath = join(home, '.codewhale', 'mcp.json');
  const whaleCorrupt = '{"servers":{"keepme":{"url":"https://keep.example/mcp"}}';
  writeFileSync(whalePath, whaleCorrupt);
  try {
    const result = runOffline(home, '--uninstall');
    assert.equal(result.status, 0, result.stdout + result.stderr);
    assert.equal(readFileSync(settingsPath, 'utf8'), settingsCorrupt);
    assert.equal(readFileSync(claudeCfg, 'utf8'), claudeCorrupt);
    assert.equal(readFileSync(whalePath, 'utf8'), whaleCorrupt);
    assert.match(result.stdout, /Claude Code：.*settings\.json 不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /Claude Code：.*\.claude\.json 不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /codewhale：.*mcp\.json 不是合法 JSON/, result.stdout);
    assert.match(result.stdout, /已原样保留，未移除/, result.stdout);
    assert.doesNotMatch(result.stdout, /移除钩子 →/, result.stdout);
    assert.doesNotMatch(result.stdout, /移除 MCP 注册 → .*\.claude\.json/, result.stdout);
    assert.doesNotMatch(result.stdout, /移除 MCP 注册 → .*mcp\.json/, result.stdout);
  } finally {
    rmSync(home, { recursive: true, force: true });
  }
});
