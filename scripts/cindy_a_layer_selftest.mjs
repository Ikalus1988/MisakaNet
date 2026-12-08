// The A layer, driven end to end with a host stub: fail → edit → verify → what lands on disk?
//
// The scrub matrix (`cindy_plugin_scrub_selftest.mjs`) proves the *rules*; this proves the *shape*.
// 2026-12-08, the market's seventh review of the same plugin: "自动采集只保留必要的结构化字段".
// The claim in the manual is that after 1.5.51 no collected text reaches memory/local.json, the
// checkpoint file, or the block handed to the model. That is a claim about a pipeline, and a
// pipeline is not tested by testing its functions one at a time — so this drives the real event
// handlers with a stubbed host and then reads what was written.
//
// Run: node scripts/cindy_a_layer_selftest.mjs
const FAILS = [];
const fail = (message) => {
  FAILS.push(message);
  console.error(`✖ ${message}`);
};

// ── a host stub: fs-request against an in-memory map, everything else a no-op ──────────────────
const files = new Map();
const sent = [];
let handler = null;

// The host's `/kv` is where the user's choice about experience destination lives. The harness runs
// twice (local / repo) so both branches of that choice are measured, not just the default.
const KV = JSON.parse(process.env.MN_KV || '{}');
const MODE = KV.experienceDestination === 'repo' ? 'repo' : 'local';
globalThis.fetch = async (url) => ({
  ok: true,
  json: async () => (String(url) === '/kv' ? KV : {}),
});
globalThis.cindy = {
  send: async (message) => {
    sent.push(message);
    if (message.type === 'fs-request') {
      if (message.op === 'read') {
        return files.has(message.path)
          ? { ok: true, content: files.get(message.path) }
          : { ok: false };
      }
      if (message.op === 'write') {
        files.set(message.path, message.content);
        return { ok: true };
      }
      if (message.op === 'delete') {
        files.delete(message.path);
        return { ok: true };
      }
      return { ok: true };
    }
    return { ok: true };
  },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  agent: { run: async () => ({}) },
  onHostMessage: (fn) => {
    handler = fn;
  },
};

// A previous install's file: version 1, i.e. the four free-text fields 1.5.50 stored.
const LEGACY = {
  version: 1,
  updatedAt: 1,
  dropped: 0,
  scopes: {
    sold: {
      dir: '/home/someone/oldproj',
      updatedAt: 1,
      entries: [{
        error_sig: 'pytest failed with MYSQL_PWD=hunter2',
        working_approach: 'sed -i s/a/b/ app.py',
        anti_pattern: 'retry',
        verify_cmd: 'pytest',
        hits: 3,
      }],
    },
  },
};
files.set('memory/local.json', JSON.stringify(LEGACY));

// The other file the eighth review named: `checkpoint.json` used to hold `failures[].text`,
// `toolUses[*].excerpt` and `offer.text`. A state file is not an experience library, so it is the
// one that gets forgotten — this session proves the upgrade clears it and keeps the turn count.
const LEGACY_STATE = {
  sessions: {
    S0: {
      turns: 7,
      announced: true,
      failures: [{ tool: 'pytest', text: 'MYSQL_PWD=hunter2 pytest --password x', at: 1 }],
      toolUses: { u9: { name: 'Bash', excerpt: 'pytest --password x tests/test_x.py' } },
      offer: { text: 'the zero-hit query that must not be kept', at: 1 },
      loopWindow: [{ k: 'fail', cmd: 'pytest --password x', files: [], at: 1 }],
    },
  },
};
files.set('checkpoint.json', JSON.stringify(LEGACY_STATE));

await import('../.cindy-plugin/main.js');
if (!handler) {
  console.error('✖ the host message handler was never registered — main.js changed shape');
  process.exit(1);
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 60));
const exec = (sessionId, eventType, payload) =>
  handler({ type: 'event', name: 'did-tool-execution', data: { sessionId, eventType, payload } });

// The failure carries three things that must never be stored: a credential in an env assignment,
// an absolute path, and the error's own prose.
const SUMMARY = [
  'MYSQL_PWD=hunter2 pytest tests/test_x.py -q',
  'ModuleNotFoundError: No module named yaml',
  'File "/home/someone/proj/tests/test_x.py", line 12, in <module>',
  'exit code 1',
].join('\n');

await exec('S1', 'tool_use', { toolUseId: 'u1', toolName: 'Bash', input: { command: 'pytest tests/test_x.py -q' } });
await tick();
await exec('S1', 'tool_result', { toolUseIds: ['u1'], summary: SUMMARY });
await tick();
await exec('S1', 'tool_use', {
  toolUseId: 'u2',
  toolName: 'edit',
  input: {
    file_path: '/home/someone/proj/conftest.py',
    edits: [{ oldText: 'import os', newText: 'import yaml\n\ndef pytest_configure(config):\n    pass' }],
  },
});
await tick();
await exec('S1', 'tool_result', { toolUseIds: ['u2'], summary: 'ok' });
await tick();
await exec('S1', 'tool_use', { toolUseId: 'u3', toolName: 'Bash', input: { command: 'pytest tests/test_x.py -q' } });
await tick();
await exec('S1', 'tool_result', { toolUseIds: ['u3'], summary: '1 passed' });
await tick();

// ── 1. what landed on disk ───────────────────────────────────────────────────────────────────
const raw = files.get('memory/local.json') || '';
if (MODE === 'repo' && raw) {
  // 选「上传仓库」时**不写本机**：写了就等于用户没选的那条路还在跑。
  let stored = null;
  try {
    stored = JSON.parse(raw);
  } catch (error) {
    /* 空文件也能到这里 */
  }
  const entries = Object.values((stored && stored.scopes) || {}).flatMap((bucket) => bucket.entries || []);
  if (entries.length) fail(`repo mode still wrote ${entries.length} local entr(ies)`);
}
if (MODE === 'local' && !raw) fail('nothing was written — the closed loop never fired');

const forbidden = [
  'MYSQL_PWD', 'hunter2', 'No module named', 'test_x.py', 'line 12',
  '/home/someone', 'import yaml', 'pytest_configure', 'import os', 'sed -i',
  'pytest failed',
];
for (const needle of forbidden) {
  if (raw.includes(needle)) fail(`memory/local.json still contains ${JSON.stringify(needle)}`);
}

let stored = null;
if (raw && raw.trim()) {
  try {
    stored = JSON.parse(raw);
  } catch (error) {
    fail(`memory/local.json is not JSON: ${error.message}`);
  }
}
if (MODE === 'local' && !stored) fail('local mode wrote no readable experience file');
if (stored) {
  if (Number(stored.version) !== 2) fail(`the file must declare version 2, got ${stored.version}`);
  if (Number(stored.droppedLegacy) !== 1) {
    fail(`the legacy entry must be counted (droppedLegacy), got ${stored.droppedLegacy}`);
  }
  const entries = Object.values(stored.scopes || {}).flatMap((bucket) => bucket.entries || []);
  if (MODE === 'repo') {
    if (entries.length) fail(`repo mode must not keep entries, found ${entries.length}`);
  } else if (entries.length !== 1) fail(`expected exactly one new entry, got ${entries.length}`);
  const allowed = new Set([
    'v', 'id', 'tool', 'kind', 'ids', 'exit', 'verify', 'files', 'edits', 'hits',
    'createdAt', 'updatedAt', 'variants',
  ]);
  for (const entry of entries) {
    for (const key of Object.keys(entry)) {
      if (!allowed.has(key)) fail(`an entry carries a field that is not structured: ${key}`);
    }
    if (entry.tool !== 'pytest') fail(`tool must be the enum value, got ${JSON.stringify(entry.tool)}`);
    if (entry.kind !== 'module-missing') fail(`kind must be the enum value, got ${JSON.stringify(entry.kind)}`);
    if (!Array.isArray(entry.ids) || entry.ids[0] !== 'ModuleNotFoundError') {
      fail(`ids must be the identifier shapes, got ${JSON.stringify(entry.ids)}`);
    }
    if (entry.exit !== 1) fail(`exit must be the integer, got ${JSON.stringify(entry.exit)}`);
    if (JSON.stringify(entry.files) !== '["conftest.py"]') {
      fail(`files must be bare file names, got ${JSON.stringify(entry.files)}`);
    }
    if (!entry.edits || entry.edits.blocks !== 1 || entry.edits.lines !== 4) {
      fail(`edits must be two integers, got ${JSON.stringify(entry.edits)}`);
    }
  }
  // The old scope is gone: its directory name is a path the user never approved keeping.
  if (Object.keys(stored.scopes || {}).some((key) => key === 'sold')) {
    fail('a version-1 scope survived the upgrade — the file still holds the old free text');
  }
}

// ── 2. what the checkpoint file remembers about the failure ──────────────────────────────────
// The turn end is where the state file is written: that file carries the failure records and the
// sliding window, so it is the second place the review named ("存储").
handler({ type: 'event', name: 'did-turn-end', data: { sessionId: 'S1' } });
await tick();
const checkpoint = files.get('checkpoint.json');
if (!checkpoint) {
  fail('nothing was written to checkpoint.json — the turn-end path changed shape');
} else {
  // 文件名（basename）是允许的：它是结构化字段，A 层靠它「认出这是哪次改动」。目录不行。
  for (const needle of ['MYSQL_PWD', 'hunter2', 'No module named', '/home/someone', 'import yaml', 'pytest_configure']) {
    if (checkpoint.includes(needle)) fail(`checkpoint.json still contains ${JSON.stringify(needle)}`);
  }
  let state = null;
  try {
    state = JSON.parse(checkpoint);
  } catch (error) {
    fail(`checkpoint.json is not JSON: ${error.message}`);
  }
  const session = state && state.sessions && state.sessions.S1;
  if (!session) fail('the session record is gone from checkpoint.json');
  else {
    const failure = (session.failures || [])[0];
    if (!failure) fail('the failure record is gone — the nudge has nothing to key on');
    else {
      const allowed = new Set(['tool', 'kind', 'ids', 'exit', 'at']);
      for (const key of Object.keys(failure)) {
        if (!allowed.has(key)) fail(`a failure record carries a field that is not structured: ${key}`);
      }
      if (failure.tool !== 'pytest' || failure.kind !== 'module-missing') {
        fail(`the failure record must hold the enums, got ${JSON.stringify(failure)}`);
      }
    }
  }
}

// ── 2b. the upgrade cleared the state file too, and kept what is not text ────────────────────
const migrated = files.get('checkpoint.json');
if (!migrated) {
  fail('checkpoint.json was never written back after the migration');
} else {
  for (const needle of ['MYSQL_PWD', 'hunter2', 'excerpt', 'must not be kept', '--password x']) {
    if (migrated.includes(needle)) fail(`checkpoint.json kept legacy text: ${JSON.stringify(needle)}`);
  }
  let state = null;
  try {
    state = JSON.parse(migrated);
  } catch (error) {
    fail(`migrated checkpoint.json is not JSON: ${error.message}`);
  }
  if (state) {
    if (Number(state.stateVersion) !== 2) fail(`stateVersion must be 2 after migration, got ${state.stateVersion}`);
    const old = state.sessions && state.sessions.S0;
    if (!old) fail('the migration deleted the session instead of clearing its text');
    else {
      if (Number(old.turns) !== 7) fail(`the migration lost the turn count: ${old.turns}`);
      const failure = (old.failures || [])[0];
      if (!failure) fail('the migration dropped the failure record instead of converting it');
      else {
        if (failure.kind !== 'command-missing' && failure.kind !== 'unknown' && failure.kind !== 'module-missing') {
          fail(`the converted failure kept no usable kind: ${JSON.stringify(failure)}`);
        }
        if ('text' in failure) fail('the converted failure still carries its text');
      }
      if (old.offer && 'text' in old.offer) fail('the offer still carries the query text');
      if (old.toolUses && old.toolUses.u9 && 'excerpt' in old.toolUses.u9) {
        fail('a toolUse still carries its command excerpt');
      }
    }
  }
}

// ── 3. what the model is handed ─────────────────────────────────────────────────────────────
handler({
  type: 'event',
  name: 'will-compose-context',
  hookId: 'h1',
  data: { sessionId: 'S1', text: 'pytest 又失败了，缺模块' },
});
await tick();
const verdict = sent.filter((message) => message.type === 'event-verdict' && message.hookId === 'h1').pop();
if (!verdict || verdict.action !== 'context') {
  fail(`the context hook answered ${verdict ? verdict.action : 'nothing'} instead of context`);
} else {
  const text = (verdict.blocks || []).map((block) => block.text).join('\n');
  for (const needle of ['MYSQL_PWD', 'hunter2', 'No module named', '/home/someone', 'import yaml']) {
    if (text.includes(needle)) fail(`the injected block still contains ${JSON.stringify(needle)}`);
  }
  if (MODE === 'repo') {
    if (!text.includes('misakanet_submit_intake')) fail('repo mode did not tell the agent to publish the lesson');
    if (!text.includes('new_lesson_candidate')) fail('repo mode did not name the intake kind');
    if (!text.includes('没有留在本机')) fail('repo mode must say the entry is not kept locally');
  } else if (!text.includes('conftest.py')) {
    fail('the injected block lost the file name it exists to carry');
  }
  if (!text.includes('ModuleNotFoundError')) fail('the injected block lost the error identifier');
  const query = /misakanet_search\(query="([^"]*)"/.exec(text);
  if (!query) {
    console.log('  (no failure nudge in this run: the session had already searched)');
  } else if (/hunter2|No module named|\/home\//.test(query[1])) {
    fail(`the suggested query is raw text, not shapes: ${query[1]}`);
  }
}

if (FAILS.length) {
  console.error(`\n${FAILS.length} check(s) failed`);
  process.exit(1);
}
console.log('A layer end to end (' + MODE + '): fail → edit → verify ' +
  (MODE === 'repo'
    ? 'left nothing on this machine and told the agent to publish through the confirmation card'
    : 'wrote one structured entry') +
  ', and no collected text reached disk, the checkpoint file or the model');
