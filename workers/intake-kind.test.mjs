// submit_intake kind tests: kind whitelist + question routing (labels/title).
// Run: node --test workers/intake-kind.test.mjs
import assert from 'node:assert/strict';
import test, { beforeEach } from 'node:test';
import worker, { resetFaqMemo, hashString } from './register-proxy-sw.js';

// The FAQ memo is module scope, so one test's answered questions would otherwise answer the
// next test's search. Reset it per test — the same reason `resetReadBurstMemo` exists.
beforeEach(() => { resetFaqMemo(); });
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('intake-kind');

function createEnv() {
  const store = new Map();
  return {
    MCP_TOKEN: TOKEN,
    MCP_VERSION: 'intake-kind-test',
    REGISTER_TOKEN: TOKEN,
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) {
        store.set(key, value);
      },
      _store: store,
    },
  };
}

// Intercept the worker's global fetch for the GitHub issue POST and capture
// the request payload, then return a fake issue response. Every other URL is
// refused: these tests never need the real network (the lesson snapshot
// fallback is allowed to fail, exactly as it does in an offline runner).
function captureGitHubFetch(env, onIssue) {
  const orig = globalThis.fetch;
  globalThis.fetch = async (url, opts) => {
    if (typeof url === 'string' && url.includes('/issues')) {
      const payload = JSON.parse(opts.body);
      onIssue(payload);
      return new Response(JSON.stringify({ number: 42, html_url: 'https://github.com/x/issues/42' }), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    throw new Error(`offline test: unexpected outbound fetch to ${url}`);
  };
  return () => { globalThis.fetch = orig; };
}

function submitIntake(args, env) {
  return worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'CF-Connecting-IP': '203.0.113.55',
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_submit_intake', arguments: args },
    }),
  }), env);
}

test('submit_intake question kind creates issue with needs-answer label', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const resp = await submitIntake({ kind: 'question', problem: 'How do I set up the MCP server on Windows?' }, env);
    assert.equal(resp.status, 200);
    const body = await resp.json();
    const result = JSON.parse(body.result.content[0].text);
    assert.equal(result.submitted, true);
    assert.equal(result.intake_id, 'issue-42');
    assert.ok(captured);
    assert.ok(captured.labels.includes('needs-answer'));
    assert.ok(captured.labels.includes('intake'));
    // Not the corpus queue: `pending-review` means "waiting to be reviewed as a lesson", and until
    // 2026-11-03 every question carried it (#4238/#4239 sat in the lesson queue for three days).
    assert.ok(!captured.labels.includes('pending-review'),
      `a question must not enter the lesson queue: ${JSON.stringify(captured.labels)}`);
    assert.match(captured.title, /^\[Question\]/);
    assert.match(captured.body, /\*\*Kind:\*\* question/);
  } finally {
    restore();
  }
});

test('a proposal that names no repo surface lands in needs-info, not the decision queue', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const resp = await submitIntake({
      kind: 'proposal',
      problem: 'A three-month plan for the listing: declare the integration and annotate the tools.',
    }, env);
    assert.equal(resp.status, 200);
    const body = await resp.json();
    const result = JSON.parse(body.result.content[0].text);
    assert.equal(result.submitted, true, 'it is still filed — the text is not thrown away');
    assert.ok(captured);
    // Measured 2026-12-12: 20 of 30 open `decision` issues were exactly this shape, and every one was
    // declined. The inlet now asks for the missing line instead of queueing a non-decision.
    assert.ok(!captured.labels.includes('decision'),
      `a proposal with no repo surface must not enter the decision queue: ${JSON.stringify(captured.labels)}`);
    assert.ok(captured.labels.includes('needs-info'),
      `it waits for the path it would change: ${JSON.stringify(captured.labels)}`);
    assert.ok(captured.labels.includes('needs-human-review'));
    assert.ok(!captured.labels.includes('pending-review'));
    assert.match(captured.body, /names no file, workflow or gate/);
    assert.match(result.proposal_note, /needs-info/);
  } finally {
    restore();
  }
});

test('a proposal that names a file, workflow or gate enters the decision queue', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const resp = await submitIntake({
      kind: 'proposal',
      problem: 'Split the stale-intake sweep out of the daily job: move `scripts/close_settled_intakes.py` to its own workflow so a red sweep cannot fail the answer sync.',
    }, env);
    assert.equal(resp.status, 200);
    const body = await resp.json();
    const result = JSON.parse(body.result.content[0].text);
    assert.equal(result.submitted, true);
    assert.ok(captured);
    assert.ok(captured.labels.includes('decision'),
      `a proposal that names its landing file is a decision: ${JSON.stringify(captured.labels)}`);
    assert.ok(!captured.labels.includes('needs-info'));
    assert.ok(captured.labels.includes('needs-human-review'));
    assert.equal(result.proposal_note, undefined, 'nothing is missing, so there is no ask');
    // Not the corpus queue: the classifier took `pending-review` off a proposal seconds later, but
    // the issue's first label should not describe the one thing a proposal is not (#4251).
    assert.ok(!captured.labels.includes('pending-review'));
    assert.match(captured.title, /^\[Intake\]/);
    assert.match(captured.body, /\*\*Kind:\*\* proposal/);
  } finally {
    restore();
  }
});

test('submit_intake missing_lesson keeps standard labels and title', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const resp = await submitIntake({ kind: 'missing_lesson', root_cause_unknown: true, problem: 'pip times out on corporate proxy' }, env);
    assert.equal(resp.status, 200);
    const body = await resp.json();
    const result = JSON.parse(body.result.content[0].text);
    assert.equal(result.submitted, true);
    assert.ok(captured);
    assert.ok(captured.labels.includes('intake'));
    assert.ok(!captured.labels.includes('needs-answer'));
    assert.ok(captured.labels.includes('pending-review'),
      'a failure report is a lesson candidate and keeps the queue label');
    assert.match(captured.title, /^\[Intake\]/);
  } finally {
    restore();
  }
});

test('submit_intake writes the pipeline placeholder for a whitespace-only problem', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const resp = await submitIntake({ kind: 'missing_lesson', root_cause_unknown: true, problem: '   ' }, env);
    assert.equal(resp.status, 200);
    assert.ok(captured);
    // Same body both paths produce for a textless report — the scorer reads this heading (#4427).
    assert.match(captured.body, /## Problem\n+_no problem text_/, captured.body);
  } finally {
    restore();
  }
});

test('submit_intake rejects unknown kind', async () => {
  const env = createEnv();
  const resp = await submitIntake({ kind: 'totally-unknown', problem: 'x' }, env);
  assert.equal(resp.status, 200);
  const body = await resp.json();
  const result = JSON.parse(body.result.content[0].text);
  assert.match(result.error, /Invalid kind/);
});

test('submit_intake default kind is missing_lesson when omitted', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const resp = await submitIntake({ problem: 'plain failure', root_cause_unknown: true }, env);
    assert.equal(resp.status, 200);
    const body = await resp.json();
    const result = JSON.parse(body.result.content[0].text);
    assert.equal(result.submitted, true);
    assert.match(captured.body, /\*\*Kind:\*\* missing_lesson/);
    assert.ok(!captured.labels.includes('needs-answer'));
  } finally {
    restore();
  }
});

// ── Aider review follow-ups: content-based dedup + KV key sanitize ──

test('submit_intake rejects duplicate submissions by content hash', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    // First submission creates the issue.
    const first = await submitIntake({ kind: 'missing_lesson', root_cause_unknown: true, problem: 'duplicate test problem' }, env);
    const firstResult = JSON.parse((await first.json()).result.content[0].text);
    assert.equal(firstResult.submitted, true);
    assert.equal(firstResult.dedup_key, contentHashOf('missing_lesson', 'duplicate test problem'));

    // Identical problem → dedup hit, no second issue.
    const dup = await submitIntake({ kind: 'missing_lesson', root_cause_unknown: true, problem: 'duplicate test problem' }, env);
    const dupBody = await dup.json();
    const dupResult = JSON.parse(dupBody.result.content[0].text);
    assert.equal(dupResult.submitted, false);
    assert.equal(dupResult.duplicate, true);
    assert.match(dupResult.error, /Duplicate intake/);
    // #1528: the duplicate branch also carries the key, and the issue number comes back out of the KV
    // value (the issue URL) even though this kind has no durable questions row.
    assert.equal(dupResult.dedup_key, contentHashOf('missing_lesson', 'duplicate test problem'));
    assert.equal(dupResult.intake_id, 'issue-42');
    assert.equal('converted' in dupResult, false);
  } finally {
    restore();
  }
});

test('same problem with a different error excerpt is still a duplicate', async () => {
  const env = createEnv();
  let calls = 0;
  const restore = captureGitHubFetch(env, () => { calls += 1; });
  try {
    const first = await submitIntake({
      kind: 'missing_lesson', root_cause_unknown: true, problem: 'same problem, different excerpt', error: 'first excerpt',
    }, env);
    const firstResult = JSON.parse((await first.json()).result.content[0].text);
    assert.equal(firstResult.submitted, true);

    const dup = await submitIntake({
      kind: 'missing_lesson', root_cause_unknown: true, problem: 'same problem, different excerpt', error: 'second excerpt',
    }, env);
    const dupResult = JSON.parse((await dup.json()).result.content[0].text);
    assert.equal(dupResult.submitted, false);
    assert.equal(dupResult.duplicate, true);
    assert.equal(calls, 1, 'the second submission must not open a second GitHub issue');
    assert.equal(dupResult.dedup_key, contentHashOf('missing_lesson', 'same problem, different excerpt'));
  } finally {
    restore();
  }
});

test('sanitizeReasonKey strips unsafe chars for KV keys', async () => {
  const { sanitizeReasonKey, hashString } = await import('./register-proxy-sw.js');
  // __proto__-style pollution attempt must not become a bare __-prefixed key.
  const safe = sanitizeReasonKey('__proto__::evil key!');
  assert.ok(!safe.startsWith('__'), `should not start with __: ${safe}`);
  assert.ok(!safe.includes('::'));
  assert.ok(!safe.includes('!'));
  assert.ok(safe.length <= 64);
  assert.ok(safe.length > 0);
  // Plain text passes through mostly intact.
  assert.ok(sanitizeReasonKey('pip timeout ssl').includes('pip timeout'));
  // hashString is deterministic and hex.
  assert.match(hashString('pip timeout'), /^[0-9a-f]{8}$/);
  assert.equal(hashString('pip timeout'), hashString('pip timeout'));
  assert.notEqual(hashString('pip timeout'), hashString('pip timeout x'));
});

// ── Kind auto-detection (#1396): how-to content must route to question ──

async function submitAndCapture(args, env) {
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const resp = await submitIntake(args, env);
    const result = JSON.parse((await resp.json()).result.content[0].text);
    return { result, captured };
  } finally {
    restore();
  }
}

test('omitted kind + EN question phrasing auto-routes to question', async () => {
  const env = createEnv();
  const { result, captured } = await submitAndCapture(
    { problem: 'How do I set up the MCP server on Windows?' }, env);
  assert.equal(result.submitted, true);
  assert.equal(result.routing.kind, 'question');
  assert.equal(result.routing.auto_detected, true);
  assert.ok(captured);
  assert.match(captured.title, /^\[Question\]/);
  assert.ok(captured.labels.includes('needs-answer'));
  assert.match(captured.body, /\*\*Kind:\*\* question/);
});

test('omitted kind + PT-BR question phrasing auto-routes to question', async () => {
  const env = createEnv();
  const { result, captured } = await submitAndCapture(
    { problem: 'Como faço para guiar os personagens para fora de um loop narrativo?' }, env);
  assert.equal(result.routing.kind, 'question');
  assert.equal(result.routing.auto_detected, true);
  assert.match(captured.title, /^\[Question\]/);
});

test('omitted kind + ZH question phrasing auto-routes to question', async () => {
  const env = createEnv();
  const { result, captured } = await submitAndCapture(
    { problem: '怎么配置 MCP 服务器认证？' }, env);
  assert.equal(result.routing.kind, 'question');
  assert.equal(result.routing.auto_detected, true);
  assert.match(captured.title, /^\[Question\]/);
});

test('explicit missing_lesson with question content but no failure evidence is re-routed', async () => {
  const env = createEnv();
  const { result, captured } = await submitAndCapture(
    { kind: 'missing_lesson', root_cause_unknown: true, problem: 'How do I guide characters out of a narrative loop?' }, env);
  assert.equal(result.routing.kind, 'question');
  assert.equal(result.routing.auto_detected, true);
  assert.match(captured.title, /^\[Question\]/);
});

test('failure submissions are never re-routed to question', async () => {
  const env = createEnv();
  // Structured error field present → missing_lesson kept.
  let { result, captured } = await submitAndCapture(
    { kind: 'missing_lesson', root_cause_unknown: true, problem: 'How do I fix the timeout?', error: 'ReadTimeoutError' }, env);
  assert.equal(result.routing.kind, 'missing_lesson');
  assert.equal(result.routing.auto_detected, false);
  assert.match(captured.title, /^\[Intake\]/);

  // Failure keyword in problem text (no structured fields) → missing_lesson kept.
  ({ result, captured } = await submitAndCapture(
    { problem: 'pip install timed out on corporate proxy', root_cause_unknown: true }, env));
  assert.equal(result.routing.kind, 'missing_lesson');
  assert.equal(result.routing.auto_detected, false);
  assert.match(captured.title, /^\[Intake\]/);
  assert.ok(!captured.labels.includes('needs-answer'));
});

test('non-missing_lesson explicit kinds are never overridden', async () => {
  const env = createEnv();
  let { result, captured } = await submitAndCapture(
    { kind: 'stale_lesson', root_cause_unknown: true, problem: 'How do I update the outdated lesson?' }, env);
  assert.equal(result.routing.kind, 'stale_lesson');
  assert.equal(result.routing.auto_detected, false);
  assert.match(captured.title, /^\[Intake\]/);

  ({ result, captured } = await submitAndCapture(
    { kind: 'question', problem: 'anything at all' }, env));
  assert.equal(result.routing.kind, 'question');
  assert.equal(result.routing.auto_detected, false);
  assert.match(captured.title, /^\[Question\]/);
});

// ── PRD ⑤ §9: pull-based answer delivery (D1 questions store) ──

// Minimal D1 stub for the questions table: INSERT INTO questions (.run),
// SELECT ... WHERE dedup_hash = ?1 / status = 'answered' (.all).
//
// The `FROM lessons` branch is explicit: without it this stub's permissive fallthrough (below) answers
// *any* unrecognised SELECT with the question rows, and the conversion lookup added in #1528's worker
// half would be reading question rows rather than lessons. The honest answer for a questions-only
// corpus is "no lesson cites it".
function createQuestionD1(seedRows = []) {
  const rows = seedRows.map((r) => ({ ...r }));
  const selectAll = (sql, bound) => {
    if (sql.includes('FROM lessons')) {
      return { results: [] };
    }
    if (sql.includes("status = 'answered'")) {
      return { results: rows.filter((r) => r.status === 'answered') };
    }
    if (sql.includes('WHERE dedup_hash = ?1')) {
      return { results: rows.filter((r) => r.dedup_hash === bound[0]) };
    }
    return { results: rows };
  };
  const makeStatement = (sql, bound) => ({
    async run() {
      if (String(sql).trim().startsWith('INSERT INTO questions')) {
        rows.push({
          issue_number: bound[0], dedup_hash: bound[1], problem: bound[2],
          source: bound[3], status: 'pending', issue_url: bound[4],
        });
      }
      return { meta: { changes: 1 } };
    },
    async all() {
      return selectAll(sql, bound);
    },
  });
  return {
    _rows: rows,
    prepare(sql) {
      return {
        bind: (...bound) => makeStatement(sql, bound),
        all: () => makeStatement(sql, []).all(),   // real D1: prepare().all() works without bind
      };
    },
  };
}

function contentHashOf(kind, problem) {
  // Mirror the worker: hashString(`${kind}:${safeProblem}:`). The error excerpt is deliberately
  // excluded so the same failure submitted with a different excerpt is still a duplicate.
  return hashString(`${kind}:${problem}:`);
}

test('question submit records a pending row in D1 when bound', async () => {
  const env = createEnv();
  env.MISAKANET_D1 = createQuestionD1([]);
  const { result, captured } = await submitAndCapture(
    { kind: 'question', problem: 'How do I configure MCP auth in production?' }, env);
  assert.equal(result.submitted, true);
  assert.equal(result.routing.kind, 'question');
  assert.ok(result.follow_up, 'question submit should carry a follow_up contract');
  assert.match(result.follow_up.how, /pull the answer later/i);
  const rows = env.MISAKANET_D1._rows;
  assert.equal(rows.length, 1);
  assert.equal(rows[0].status, 'pending');
  assert.equal(rows[0].issue_number, 42);
  assert.equal(rows[0].dedup_hash, contentHashOf('question', 'How do I configure MCP auth in production?'));
  // #1528: the fresh response hands back the dedup key and the machine-readable poll contract.
  assert.equal(result.dedup_key, contentHashOf('question', 'How do I configure MCP auth in production?'));
  assert.equal(result.poll_hint.tool, 'misakanet_submit_intake');
  assert.equal(result.poll_hint.recheck_after_seconds, 21600);
});

test('re-submitting an answered question returns the answer (pull)', async () => {
  const problem = 'How do I configure MCP server authentication for production?';
  const env = createEnv();
  env.MISAKANET_D1 = createQuestionD1([{
    issue_number: 1364, dedup_hash: contentHashOf('question', problem),
    problem, status: 'answered', answer: '## Answered\nRegister once per node...',
    issue_url: 'https://github.com/x/issues/1364', answered_at: '2026-09-03 00:00:00',
  }]);
  const { result } = await submitAndCapture({ kind: 'question', problem }, env);
  assert.equal(result.submitted, false);
  assert.equal(result.duplicate, true);
  assert.equal(result.answered, true);
  assert.match(result.answer, /Register once per node/);
  assert.equal(result.intake_id, 'issue-1364');
  assert.equal(result.dedup_key, contentHashOf('question', problem));
});

test('re-submitting a pending question returns the pending pointer', async () => {
  const problem = 'How should agents handle rate limits?';
  const env = createEnv();
  env.MISAKANET_D1 = createQuestionD1([{
    issue_number: 1362, dedup_hash: contentHashOf('question', problem),
    problem, status: 'pending', issue_url: 'https://github.com/x/issues/1362',
  }]);
  const { result } = await submitAndCapture({ kind: 'question', problem }, env);
  assert.equal(result.submitted, false);
  assert.equal(result.duplicate, true);
  assert.equal(result.pending, true);
  assert.ok(result.answered !== true);
  assert.match(result.note, /pending a maintainer answer/i);
  assert.equal(result.dedup_key, contentHashOf('question', problem));
});

test('search surfaces answered questions as FAQ hits', async () => {
  const { hashString: hs } = await import('./register-proxy-sw.js');
  const problem = 'How should agents handle GitHub rate limits on shared runners?';
  const env = createEnv();
  // Seed KV lessons (empty corpus → search returns no lesson results) and one
  // answered FAQ row in D1.
  env.MISAKANET_KV.put('proxy:lessons', JSON.stringify({ ts: Date.now(), data: [] }));
  env.MISAKANET_D1 = createQuestionD1([{
    issue_number: 1362, dedup_hash: hs(`question:${problem}:`),
    problem, status: 'answered',
    answer: 'Authenticate every API call to get the 5000/hour budget; honor Retry-After on 403/429.',
    issue_url: 'https://github.com/x/issues/1362',
  }]);
  const resp = await worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      Authorization: `Bearer ${TOKEN}`,
      'CF-Connecting-IP': '203.0.113.77',
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name: 'misakanet_search', arguments: { query: 'how to handle GitHub rate limits on runners' } },
    }),
  }), env);
  assert.equal(resp.status, 200);
  const body = await resp.json();
  const text = JSON.parse(body.result.content[0].text);
  assert.equal(text.no_match, undefined, 'answered FAQ should suppress no_match');
  const faq = (text.results || []).find((r) => r.type === 'faq');
  assert.ok(faq, 'expected a faq result entry');
  assert.equal(faq.id, 'faq-issue-1362');
  assert.match(faq.answer, /5000\/hour/);
});

// ── Review fixes (2026-09-03 dual-axis): dedup trim parity + FAQ disclosure ──

test('padded problem text still dedups (per-field trim parity)', async () => {
  const env = createEnv();
  let captured = null;
  const restore = captureGitHubFetch(env, (p) => { captured = p; });
  try {
    const padded = '  How do I rotate an expired token?  ';
    const first = await submitIntake({ kind: 'question', problem: padded }, env);
    assert.equal(JSON.parse((await first.json()).result.content[0].text).submitted, true);
    // Same padded text again → KV dedup hit (trimmed content hash), no new issue.
    const second = await submitIntake({ kind: 'question', problem: padded }, env);
    const r2 = JSON.parse((await second.json()).result.content[0].text);
    assert.equal(r2.submitted, false);
    assert.equal(r2.duplicate, true);
  } finally {
    restore();
  }
});

test('FAQ search answer is capped unless detail=full', async () => {
  const { hashString: hs } = await import('./register-proxy-sw.js');
  const problem = 'A very long answered question about cap testing?';
  const longAnswer = 'start ' + 'x'.repeat(3000) + ' end';
  const env = createEnv();
  env.MISAKANET_KV.put('proxy:lessons', JSON.stringify({ ts: Date.now(), data: [] }));
  env.MISAKANET_D1 = createQuestionD1([{
    issue_number: 7777, dedup_hash: hs(`question:${problem}:`),
    problem, status: 'answered', answer: longAnswer, issue_url: 'https://github.com/x/issues/7777',
  }]);
  const search = async (detail) => {
    const resp = await worker.fetch(new Request('https://misakanet.org/mcp', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json', 'MCP-Protocol-Version': '2025-06-18',
        Authorization: `Bearer ${TOKEN}`, 'CF-Connecting-IP': '203.0.113.88',
      },
      body: JSON.stringify({ jsonrpc: '2.0', id: 1, method: 'tools/call',
        params: { name: 'misakanet_search', arguments: { query: 'long answered question cap testing', detail } } }),
    }), env);
    const body = await resp.json();
    return JSON.parse(body.result.content[0].text);
  };
  const compact = await search('compact');
  const faqC = (compact.results || []).find((r) => r.type === 'faq');
  assert.ok(faqC, 'expected faq hit in compact');
  assert.ok(faqC.answer.length <= 900, `compact answer should be capped, got ${faqC.answer.length}`);
  const full = await search('full');
  const faqF = (full.results || []).find((r) => r.type === 'faq');
  assert.ok(faqF, 'expected faq hit in full');
  assert.ok(faqF.answer.length > 3000, 'full answer should not be capped');
});
