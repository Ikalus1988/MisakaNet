// The heading the converter cannot proceed without (2026-12-05).
//
// Measured that day over 400 open `mcp-intake` issues:
//
//   [Question] 307   — questions have no cause by design, and are answered rather than converted
//   [Intake]    93   — of which **49 carry no `## Root Cause` section at all**
//   bodies with fewer than two headings: 205 of 400
//
// Every one of those 49 is a queue entry that can never become a lesson: `intake_lesson_to_file
// .convert()` needs a cause, `split_intake_problem()` refuses to invent one, and the batch therefore
// reports `missing Root Cause` and moves on. The tool description had asked for the section since
// 2026-11-28 — in a paragraph that competes with a dozen other instructions — and the queue kept
// growing by ~35 a day.
//
// So the requirement moved to the response: a submission with neither the section nor an explicit
// "I have not diagnosed it" is **not filed**, and is told why. Nothing is stored, so a corrected
// retry is not a duplicate.
//
// The section is still not *required to contain a cause*: "reproduced, not diagnosed" is a real
// state, the converter reads a hedge and keeps it (`_HEDGE_RE`), and a submission that says so is
// accepted. What is refused is silence.
//
// Run: node --test workers/intake-cause-section.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';
import worker from './register-proxy-sw.js';
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('intake-cause');

function createEnv() {
  const store = new Map();
  return {
    MCP_TOKEN: TOKEN,
    MCP_VERSION: 'intake-cause-test',
    REGISTER_TOKEN: TOKEN,
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      _store: store,
    },
  };
}

function captureGitHubFetch(onIssue) {
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, opts) => {
    if (typeof url === 'string' && url.includes('/issues')) {
      onIssue(JSON.parse(opts.body));
      return new Response(JSON.stringify({ number: 88, html_url: 'https://github.com/x/issues/88' }), {
        status: 201, headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response('{}', { status: 200, headers: { 'Content-Type': 'application/json' } });
  };
  return () => { globalThis.fetch = orig; };
}

let ipCounter = 0;
async function call(args, env) {
  ipCounter += 1;
  const response = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      // One IP per call: the intake budget is 10/hour per address, and a refusal would look like
      // this gate firing.
      'CF-Connecting-IP': `203.0.113.${ipCounter % 250}`,
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_submit_intake', arguments: args },
    }),
  }), env);
  const body = await response.json();
  return JSON.parse(body.result.content[0].text);
}

const SYMPTOM_ONLY = 'The M9 daemon exits 0 but writes nothing to the log after a config reload.';

async function submitAndCapture(args) {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch((payload) => { captured = payload; });
  try {
    const result = await call(args, env);
    return { result, captured };
  } finally {
    restore();
  }
}

test('a report with no cause heading and no admission is not filed', async () => {
  const { result, captured } = await submitAndCapture({
    kind: 'missing_lesson', problem: SYMPTOM_ONLY, source: 'codex',
  });
  assert.equal(result.submitted, false, JSON.stringify(result));
  assert.deepEqual(result.missing, ['root_cause']);
  assert.equal(captured, null, 'nothing may be filed: a queue entry with no cause is what this stops');
  assert.match(String(result.why || ''), /cannot become a lesson/);
  assert.match(String(result.hint || ''), /## Root Cause/);
});

test('the refusal stores no dedup entry, so a corrected retry is not a duplicate', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch((payload) => { captured = payload; });
  try {
    const refused = await call({ kind: 'missing_lesson', problem: SYMPTOM_ONLY, source: 'codex' }, env);
    assert.equal(refused.submitted, false);

    const accepted = await call({
      kind: 'missing_lesson',
      problem: `${SYMPTOM_ONLY}\n## Root Cause\nThe reload path replaces the writer before draining the old one.`,
      trigger: 'M9 daemon exits 0 no log after config reload',
      verification: 'reload the config and read the log: the line appears',
      source: 'codex',
    }, env);
    assert.equal(accepted.submitted, true, JSON.stringify(accepted));
    assert.ok(captured, 'the corrected submission must reach GitHub');
  } finally {
    restore();
  }
});

test('a recorded unknown satisfies the cause check and moves the reader to the next one', async () => {
  // The point of this test is *which* refusal comes back, not that there is none: a `## Root Cause`
  // heading makes the submission lesson-shaped, so `trigger`/`verification` are then required —
  // that is the pre-existing gate doing its job, and its error names those two, not the cause.
  const { result } = await submitAndCapture({
    kind: 'missing_lesson',
    problem: `${SYMPTOM_ONLY}\n## Root Cause\nReproduced, not diagnosed: the config reload path is involved.`,
    source: 'codex',
  });
  assert.equal(result.submitted, false);
  assert.deepEqual(result.missing, ['trigger', 'verification'],
    'the cause was accepted (with its hedge), so the next missing things are the two lesson fields');

  const complete = await submitAndCapture({
    kind: 'missing_lesson',
    problem: `${SYMPTOM_ONLY}\n## Root Cause\nReproduced, not diagnosed: the config reload path is involved.`,
    trigger: 'M9 daemon exits 0 no log after config reload',
    verification: 'reload the config and read the log: the line appears',
    source: 'codex',
  });
  assert.equal(complete.result.submitted, true, JSON.stringify(complete.result));
});

test('root_cause_unknown files a symptom-only report, and that is the intended shape', async () => {
  // The flag says "reproduced, not diagnosed". Such a report has no cause and no fix, so it is **not**
  // lesson-shaped, so `trigger`/`verification` are not demanded — the two gates ask for different
  // things and this submission answers the first honestly.
  //
  // Whether it can become a lesson is then the converter's question, and its answer for a
  // hedged-unknown cause is "yes, as a MECHANISM-UNKNOWN lesson": `_HEDGE_RE` keeps the qualifier
  // rather than dropping it. What the flag buys is that the report leaves this endpoint at all —
  // before this change it was refused nowhere and filed unusably.
  const withoutFlag = await submitAndCapture({
    kind: 'missing_lesson', problem: SYMPTOM_ONLY, source: 'codex',
  });
  assert.deepEqual(withoutFlag.result.missing, ['root_cause'],
    'silence about the cause is what gets refused');

  const withFlag = await submitAndCapture({
    kind: 'missing_lesson', problem: SYMPTOM_ONLY, root_cause_unknown: true, source: 'codex',
  });
  assert.equal(withFlag.result.submitted, true, JSON.stringify(withFlag.result));
  assert.ok(withFlag.captured, 'the admission is what lets an undiagnosed report leave');
});

test('root_cause_unknown with both lesson fields files the report', async () => {
  const { result, captured } = await submitAndCapture({
    kind: 'missing_lesson',
    problem: SYMPTOM_ONLY,
    root_cause_unknown: true,
    trigger: 'M9 daemon exits 0 no log after config reload',
    verification: 'reload the config and read the log: the line appears',
    source: 'codex',
  });
  assert.equal(result.submitted, true, JSON.stringify(result));
  assert.ok(captured, 'the report must reach GitHub once every field the gates want is present');
});

test('a question keeps its exemption — a cause is not what a question is missing', async () => {
  const { result } = await submitAndCapture({
    kind: 'question', problem: 'How do I pin the MCP protocol version in a client that sends none?',
    source: 'codex',
  });
  assert.equal(result.submitted, true, JSON.stringify(result));
});

test('a proposal keeps its exemption too', async () => {
  const { result } = await submitAndCapture({
    kind: 'proposal', problem: 'Consider documenting tiered verification for file migration.',
    source: 'codex',
  });
  assert.equal(result.submitted, true, JSON.stringify(result));
});

test('the cause check runs before the trigger check, so the reader is asked one thing at a time', async () => {
  // Both are missing here. The cause comes first because the trigger cannot be written until the
  // mechanism is known — asking for the error keywords first invites a guess at them.
  const { result } = await submitAndCapture({
    kind: 'missing_lesson', problem: SYMPTOM_ONLY, source: 'codex',
  });
  assert.equal(result.submitted, false);
  assert.deepEqual(result.missing, ['root_cause']);
});
