// Weekly question digest (#6390, stage 2): a `kind="question"` intake is filed as ONE COMMENT on
// that ISO week's `Questions — YYYY-Www` issue instead of opening an issue of its own.
//
// Run: node --test workers/intake-digest.test.mjs
//
// What these tests are for. The contract has two halves that pull in opposite directions:
//   * the question must stop consuming an issue slot (gate 1 — measured 2026-12-05, one-issue-per-
//     question was 46% of all new issues), and
//   * the question must never be *lost* to a digest outage (gate 3 — the per-issue path is still
//     there, and the response has to say which path filed it rather than hand back an id shape it
//     did not use).
// A test that only covered the happy path would let the fallback rot; a test that only covered the
// fallback would let the digest silently never be used. Both are below.
import assert from 'node:assert/strict';
import test, { beforeEach } from 'node:test';
import worker, { resetFaqMemo, hashString, isoWeekLabel } from './register-proxy-sw.js';

// The FAQ memo is module scope, so one test's answered rows would otherwise answer the next test's
// search. Same reason as workers/intake-kind.test.mjs.
beforeEach(() => { resetFaqMemo(); });
import { testToken } from './_test-token.mjs';

const TOKEN = testToken('intake-digest');
const WEEK = isoWeekLabel();
const DIGEST_TITLE = `Questions — ${WEEK}`;

function createEnv() {
  const store = new Map();
  return {
    MCP_TOKEN: TOKEN,
    MCP_VERSION: 'intake-digest-test',
    REGISTER_TOKEN: TOKEN,
    MISAKANET_KV: {
      async get(key, type) {
        if (!store.has(key)) return null;
        const raw = store.get(key);
        return type === 'json' ? JSON.parse(raw) : raw;
      },
      async put(key, value) { store.set(key, value); },
      async delete(key) { store.delete(key); },
      _store: store,
    },
  };
}

// ── D1 stub: `questions` (per-issue rows) + `digest_questions` (the sibling table) ──────────────
//
// Deliberately explicit per table: the permissive "answer every SELECT with the rows I was seeded
// with" shape that `createQuestionD1` in intake-kind.test.mjs uses is right for a one-table test and
// wrong here — this file's whole point is that the *second* table is read, and a fallthrough would
// answer a digest_questions query out of the questions rows and keep passing after the reader broke.
function createDigestD1({ questions = [], digestQuestions = [] } = {}) {
  const qrows = questions.map((r) => ({ ...r }));
  const drows = digestQuestions.map((r) => ({ ...r }));
  const makeStatement = (sql, bound) => ({
    async run() {
      const text = String(sql).trim();
      if (text.startsWith('INSERT INTO digest_questions')) {
        drows.push({
          dedup_hash: bound[0], digest_issue: bound[1], comment_id: bound[2],
          problem: bound[3], source: bound[4], status: 'pending', issue_url: bound[5],
        });
        return { meta: { changes: 1 } };
      }
      if (text.startsWith('INSERT INTO questions')) {
        qrows.push({
          issue_number: bound[0], dedup_hash: bound[1], problem: bound[2],
          source: bound[3], status: 'pending', issue_url: bound[4],
        });
        return { meta: { changes: 1 } };
      }
      return { meta: { changes: 1 } };
    },
    async all() {
      const text = String(sql);
      if (text.includes('FROM digest_questions')) {
        if (text.includes('WHERE dedup_hash = ?1')) {
          return { results: drows.filter((r) => r.dedup_hash === bound[0]) };
        }
        if (text.includes("status = 'answered'")) {
          return { results: drows.filter((r) => r.status === 'answered') };
        }
        return { results: drows };
      }
      if (text.includes('FROM questions')) {
        if (text.includes('WHERE dedup_hash = ?1')) {
          return { results: qrows.filter((r) => r.dedup_hash === bound[0]) };
        }
        if (text.includes('WHERE issue_number = ?1')) {
          return { results: qrows.filter((r) => r.issue_number === bound[0]) };
        }
        if (text.includes("status = 'answered'")) {
          return { results: qrows.filter((r) => r.status === 'answered') };
        }
        return { results: qrows };
      }
      // Everything else (the dedup/answer KV mirror, counters) is storage we are not testing here.
      return { results: [] };
    },
  });
  return {
    _questions: qrows,
    _digestQuestions: drows,
    prepare(sql) {
      return {
        bind: (...bound) => makeStatement(sql, bound),
        all: () => makeStatement(sql, []).all(),
        run: () => makeStatement(sql, []).run(),
      };
    },
  };
}

// ── GitHub fake: a digest list, the digest create, and comment POSTs ──────────────────────────
//
// Every call is recorded with its method, so a test can assert *which* endpoint was used and not
// just what the response said. `digestState.open` is the open digests the search returns, which is
// how "the second question of the week reuses the first one's issue" is observed without trusting
// the response body.
function createGitHubFake({ open = [], failDigestCreate = false, failDigestSearch = false } = {}) {
  const calls = [];
  const state = { open: open.map((i) => ({ ...i })), createdIssues: [], commentBodies: [], closedIssues: [] };
  const fetchImpl = async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    const href = String(url);
    calls.push({ method, url: href });
    const json = (body, status = 200) => new Response(JSON.stringify(body), {
      status, headers: { 'Content-Type': 'application/json' },
    });
    // 1. find: open issues carrying the digest label
    if (method === 'GET' && href.includes('/issues?') && href.includes('labels=question-digest')) {
      if (failDigestSearch) return json({ message: 'search unavailable' }, 502);
      return json(state.open);
    }
    // 2. comment on a specific issue
    const comment = href.match(/\/issues\/(\d+)\/comments$/);
    if (method === 'POST' && comment) {
      const number = Number(comment[1]);
      const id = 9000 + calls.filter((c) => /\/comments$/.test(c.url) && c.method === 'POST').length;
      state.commentBodies.push(JSON.parse(init.body).body);
      return json({
        id,
        html_url: `https://github.com/Ikalus1988/MisakaNet/issues/${number}#issuecomment-${id}`,
      }, 201);
    }
    // 2b. close an earlier digest (the week rolled over)
    const patch = href.match(/\/issues\/(\d+)$/);
    if (method === 'PATCH' && patch) {
      const number = Number(patch[1]);
      state.closedIssues.push({ number, body: JSON.parse(init.body) });
      return json({ number, state: 'closed' }, 200);
    }
    // 3. create an issue (the digest container, or the fallback question)
    if (method === 'POST' && href.endsWith('/issues')) {
      const payload = JSON.parse(init.body);
      state.createdIssues.push(payload);
      if (String(payload.title || '').startsWith('Questions —')) {
        if (failDigestCreate) return json({ message: 'issues are read-only' }, 422);
        const number = 500 + state.open.length;
        const created = { number, html_url: `https://github.com/Ikalus1988/MisakaNet/issues/${number}`, title: payload.title };
        state.open.push(created);
        return json(created, 201);
      }
      return json({ number: 42, html_url: 'https://github.com/Ikalus1988/MisakaNet/issues/42' }, 201);
    }
    throw new Error(`unexpected GitHub call in intake-digest test: ${method} ${href}`);
  };
  return { calls, state, fetchImpl, issueCreates: () => calls.filter((c) => c.method === 'POST' && c.url.endsWith('/issues')), commentPosts: () => calls.filter((c) => c.method === 'POST' && /\/comments$/.test(c.url)) };
}

async function withGitHub(fake, fn) {
  const orig = globalThis.fetch;
  globalThis.fetch = fake.fetchImpl;
  try { return await fn(); } finally { globalThis.fetch = orig; }
}

function mcpCall(name, args, env, extraHeaders = {}) {
  return worker.fetch(new Request('https://misakanet.org/mcp', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'MCP-Protocol-Version': '2025-06-18',
      'CF-Connecting-IP': '203.0.113.99',
      ...extraHeaders,
    },
    body: JSON.stringify({
      jsonrpc: '2.0', id: 1, method: 'tools/call',
      params: { name, arguments: args },
    }),
  }), env);
}

async function submitIntake(args, env) {
  const resp = await mcpCall('misakanet_submit_intake', args, env);
  const body = await resp.json();
  return JSON.parse(body.result.content[0].text);
}

const dedup8 = (kind, problem) => hashString(`${kind}:${problem}:`);

// ── The ISO week a question lands in ─────────────────────────────────────────────────────────

test('isoWeekLabel is ISO 8601 on UTC, including the week that spans New Year', () => {
  // Expected values from Python's `date.isocalendar()` — an independent implementation, so this
  // test is not the worker's formula asserting against itself.
  assert.equal(isoWeekLabel(new Date('2026-12-12T12:00:00Z')), '2026-W50');
  // The last minute of a week is still that week: 23:59:59 UTC on Sunday.
  assert.equal(isoWeekLabel(new Date('2026-12-13T23:59:59Z')), '2026-W50');
  // One second later it is the next week's digest.
  assert.equal(isoWeekLabel(new Date('2026-12-14T00:00:00Z')), '2026-W51');
  // 2027-01-01 (Friday) belongs to ISO week 53 of 2026 — the year on the title is the ISO year, not
  // the calendar year, so week 53 and week 1 do not both exist on 2027-01-03.
  assert.equal(isoWeekLabel(new Date('2027-01-01T00:00:00Z')), '2026-W53');
  assert.equal(isoWeekLabel(new Date('2027-01-03T23:00:00Z')), '2026-W53');
  assert.equal(isoWeekLabel(new Date('2026-01-01T00:00:00Z')), '2026-W01');
});

// ── Gate 1: a question is a comment, not an issue ───────────────────────────────────────────

test('a question is filed as one comment on the week digest, not as its own issue', async () => {
  const problem = 'How do I rotate the MCP token without losing the node?';
  const env = createEnv();
  env.MISAKANET_D1 = createDigestD1();
  const fake = createGitHubFake({ open: [{ number: 500, title: DIGEST_TITLE, html_url: 'https://github.com/Ikalus1988/MisakaNet/issues/500' }] });
  const result = await withGitHub(fake, () => submitIntake({ kind: 'question', problem, source: 'claude-code' }, env));

  assert.equal(result.submitted, true);
  // The gate from the contract: no issue is created for this question.
  assert.deepEqual(fake.issueCreates(), [], 'a question must not POST /issues when its digest exists');
  // …and exactly one comment, on the digest issue.
  const comments = fake.commentPosts();
  assert.equal(comments.length, 1, JSON.stringify(fake.calls));
  assert.match(comments[0].url, /\/issues\/500\/comments$/);

  assert.equal(result.intake_id, `q-${dedup8('question', problem)}`);
  assert.equal(result.routing.digest, 'comment');
  assert.equal(result.routing.kind, 'question');
  assert.match(result.issue_url, /issues\/500#issuecomment-\d+$/, 'issue_url is the comment permalink');
  assert.equal(result.follow_up.intake_id, result.intake_id, 'follow_up names the same id');
  assert.match(result.receipt, /weekly question digest/);

  // The D1 row is what `me_inbox` will read, so the comment id and the digest number have to match
  // the ones GitHub just handed back rather than being recomputed here.
  const rows = env.MISAKANET_D1._digestQuestions;
  assert.equal(rows.length, 1);
  assert.equal(rows[0].dedup_hash, dedup8('question', problem));
  assert.equal(rows[0].digest_issue, 500);
  assert.equal(rows[0].status, 'pending');
  assert.equal(rows[0].issue_url, result.issue_url);
  // The per-issue table must stay empty: a digest question has no issue_number to key on.
  assert.deepEqual(env.MISAKANET_D1._questions, []);
});

test('the comment body opens with the dedup marker, then the same body the issue path builds', async () => {
  const problem = 'How do I configure MCP auth in production?';
  const env = createEnv();
  const fake = createGitHubFake({ open: [{ number: 500, title: DIGEST_TITLE }] });
  await withGitHub(fake, () => submitIntake({ kind: 'question', problem }, env));

  assert.equal(fake.state.commentBodies.length, 1, 'expected one comment');
  const commentBody = fake.state.commentBodies[0];
  const firstLine = commentBody.split('\n')[0];
  assert.equal(firstLine, `<!-- question:${dedup8('question', problem)} -->`,
    'the marker IS the id: question:<dedup8> here, q-<dedup8> back to the caller');
  assert.match(commentBody, /\*\*Kind:\*\* question/);
  assert.match(commentBody, /## Problem/);
  assert.match(commentBody, /_Submitted via remote MCP/);
});

// ── Gate 2: one digest per week ─────────────────────────────────────────────────────────────

test('the first question of a week creates the digest and the second reuses it', async () => {
  const env = createEnv();
  const fake = createGitHubFake({ open: [] });
  const first = await withGitHub(fake, () => submitIntake(
    { kind: 'question', problem: 'How do I pin the MCP version in a Cindy plugin?' }, env));
  const second = await withGitHub(fake, () => submitIntake(
    { kind: 'question', problem: 'Which id does me_inbox accept for a digest question?' }, env));

  const creates = fake.issueCreates();
  assert.equal(creates.length, 1, 'the second question must not open a second digest');
  const digestCreate = creates[0];
  assert.equal(digestCreate.url, 'https://api.github.com/repos/Ikalus1988/MisakaNet/issues');
  // Two comment POSTs, both against the digest the first call created.
  assert.equal(fake.commentPosts().length, 2);
  for (const c of fake.commentPosts()) assert.match(c.url, /\/issues\/500\/comments$/);
  assert.equal(first.routing.digest, 'comment');
  assert.equal(second.routing.digest, 'comment');
  assert.notEqual(first.intake_id, second.intake_id, 'different questions, different ids');
});

test('the digest issue carries the agreed title and labels, and only one of them is a queue', async () => {
  const env = createEnv();
  const fake = createGitHubFake({ open: [] });
  await withGitHub(fake, () => submitIntake({ kind: 'question', problem: 'How do I read the digest from a worker test?' }, env));

  const created = fake.state.createdIssues.find((p) => String(p.title || '').startsWith('Questions —'));
  assert.ok(created, 'the digest issue was created');
  assert.equal(created.title, DIGEST_TITLE);
  // No `intake`: that label is what makes intake-auto-review score a container as a lesson
  // submission, auto-reject it, and hand it to the 30-day salvage clock.
  assert.deepEqual(created.labels, ['question-digest', 'question']);
  assert.match(created.body, /one comment per question/i);
});

test('a new week closes the old digest and leaves the address for the next one', async () => {
  const env = createEnv();
  const fake = createGitHubFake({ open: [{ number: 401, title: 'Questions — 2020-W01' }] });
  await withGitHub(fake, () => submitIntake(
    { kind: 'question', problem: 'How do I know which digest to read next week?' }, env));

  assert.deepEqual(fake.state.closedIssues, [{ number: 401, body: { state: 'closed', state_reason: 'completed' } }],
    'last week is closed once this week exists');
  const pointer = fake.state.commentBodies.find((b) => b.includes('That week is over'));
  assert.ok(pointer, 'the old digest says where the new one is');
  assert.match(pointer, /Questions — \d{4}-W\d{2}/);
  // The new digest is not closed by its own creation.
  assert.ok(!fake.state.closedIssues.some((c) => c.number !== 401));
});

test('a stale digest from an earlier week is not reused for this week', async () => {
  // The title pins a container to a week. Taking "the first open issue carrying the label" would
  // file this week's questions into last week's thread whenever the close lagged.
  const env = createEnv();
  const fake = createGitHubFake({ open: [{ number: 401, title: 'Questions — 2020-W01' }] });
  const result = await withGitHub(fake, () => submitIntake(
    { kind: 'question', problem: 'How do I avoid filing into last week?' }, env));
  assert.equal(fake.issueCreates().length, 1, 'a new week gets a new digest');
  assert.equal(result.routing.digest, 'comment');
});

// ── Gate 3: the digest can fail, the question cannot be lost ────────────────────────────────

test('when the digest cannot be created the question falls back to its own issue, and says so', async () => {
  const problem = 'How do I confirm the fallback filed my question?';
  const env = createEnv();
  env.MISAKANET_D1 = createDigestD1();
  const fake = createGitHubFake({ open: [], failDigestCreate: true });
  const result = await withGitHub(fake, () => submitIntake({ kind: 'question', problem }, env));

  assert.equal(result.submitted, true, 'a digest outage is not the reporter\'s problem');
  assert.equal(result.routing.digest, 'issue-fallback');
  assert.match(result.routing.digest_note, /could not be found or created/);
  assert.equal(result.intake_id, 'issue-42', 'the id follows the path that actually filed it');
  assert.equal(result.follow_up.intake_id, 'issue-42');
  assert.equal(result.issue_url, 'https://github.com/Ikalus1988/MisakaNet/issues/42');
  // The digest create was attempted once, then the question went the old way.
  assert.equal(fake.issueCreates().length, 2);
  assert.equal(fake.commentPosts().length, 0);
  // …and it is persisted where the per-issue path persists it, not in the digest table.
  assert.equal(env.MISAKANET_D1._questions.length, 1);
  assert.equal(env.MISAKANET_D1._digestQuestions.length, 0);
});

test('when the digest search itself fails (non-2xx) the question falls back too', async () => {
  const env = createEnv();
  const fake = createGitHubFake({ open: [], failDigestSearch: true });
  const result = await withGitHub(fake, () => submitIntake(
    { kind: 'question', problem: 'How do I survive a search outage?' }, env));
  assert.equal(result.submitted, true);
  assert.equal(result.routing.digest, 'issue-fallback');
  assert.equal(result.intake_id, 'issue-42');
});

test('a network error on the digest path falls back instead of failing the submission', async () => {
  const env = createEnv();
  const orig = globalThis.fetch;
  let issuePosts = 0;
  globalThis.fetch = async (url, init = {}) => {
    const href = String(url);
    const method = (init.method || 'GET').toUpperCase();
    if (href.includes('labels=question-digest')) throw new TypeError('fetch failed');
    if (method === 'POST' && href.endsWith('/issues')) {
      issuePosts += 1;
      return new Response(JSON.stringify({ number: 42, html_url: 'https://github.com/x/issues/42' }), {
        status: 201, headers: { 'Content-Type': 'application/json' },
      });
    }
    throw new Error(`unexpected call ${method} ${href}`);
  };
  let result;
  try {
    result = await submitIntake({ kind: 'question', problem: 'How do I survive a network error?' }, env);
  } finally {
    globalThis.fetch = orig;
  }
  assert.equal(result.submitted, true);
  assert.equal(result.routing.digest, 'issue-fallback');
  assert.equal(issuePosts, 1, 'exactly the one per-issue POST, no retry loop');
});

test('a report is never routed to the digest', async () => {
  const env = createEnv();
  const fake = createGitHubFake({ open: [{ number: 500, title: DIGEST_TITLE }] });
  const result = await withGitHub(fake, () => submitIntake(
    { kind: 'missing_lesson', root_cause_unknown: true, problem: 'pip times out behind the proxy' }, env));
  assert.equal(result.routing.digest, undefined, 'only questions have a container choice');
  assert.equal(fake.commentPosts().length, 0);
  assert.match(result.intake_id, /^issue-/);
});

// ── The re-submit pull path reads the second table too ──────────────────────────────────────
//
// The stage-2 design comment lists `lookupQuestionByDedup` (re-submit) as a consumer that has to
// read both tables. Without it, re-submitting a question whose KV dedup entry has expired (7-day
// TTL) would publish a second comment for the same question — the dedup contract would hold for a
// week and then quietly stop.

test('re-submitting a pending digest question returns its q- id instead of a second comment', async () => {
  const problem = 'How do I read a digest question back by its id?';
  const env = createEnv();
  env.MISAKANET_D1 = createDigestD1({
    digestQuestions: [{
      digest_issue: 500, comment_id: 9001, dedup_hash: dedup8('question', problem), problem,
      status: 'pending', issue_url: 'https://github.com/x/issues/500#issuecomment-9001',
    }],
  });
  const fake = createGitHubFake({ open: [{ number: 500, title: DIGEST_TITLE }] });
  const result = await withGitHub(fake, () => submitIntake({ kind: 'question', problem }, env));

  assert.equal(result.submitted, false);
  assert.equal(result.duplicate, true);
  assert.equal(result.pending, true);
  assert.equal(result.intake_id, `q-${dedup8('question', problem)}`,
    'a comment permalink must not be parsed into an issue number');
  assert.equal(result.dedup_key, dedup8('question', problem));
  assert.match(result.previous_issue, /issuecomment-9001$/);
  assert.equal(fake.commentPosts().length, 0, 'no second comment for the same question');
  assert.equal(fake.issueCreates().length, 0);
});

test('re-submitting an answered digest question returns the answer', async () => {
  const problem = 'How do I pull an answered digest question?';
  const env = createEnv();
  env.MISAKANET_D1 = createDigestD1({
    digestQuestions: [{
      digest_issue: 500, comment_id: 9001, dedup_hash: dedup8('question', problem), problem,
      status: 'answered', answer: '## Answered\nCall me_inbox with q-<dedup8>.',
      answered_at: '2026-12-12 00:00:00',
      issue_url: 'https://github.com/x/issues/500#issuecomment-9001',
    }],
  });
  const fake = createGitHubFake({ open: [{ number: 500, title: DIGEST_TITLE }] });
  const result = await withGitHub(fake, () => submitIntake({ kind: 'question', problem }, env));
  assert.equal(result.answered, true);
  assert.match(result.answer, /Call me_inbox/);
  assert.equal(result.intake_id, `q-${dedup8('question', problem)}`);
  assert.equal(fake.commentPosts().length, 0);
});

// ── Gate 2 (design comment): `me_inbox` resolves `q-<dedup8>` ───────────────────────────────

const inbox = (args, env) => mcpCall('misakanet_me_inbox', args, env).then((r) => r.json()).then((b) => JSON.parse(b.result.content[0].text));

test('me_inbox resolves q-<dedup8> to the same row shape as issue-NNN', async () => {
  const pendingProblem = 'How do I ask a question on the digest?';
  const answeredProblem = 'How do I answer a digest question?';
  const key = (p) => hashString(`question:${p}:`);

  const perIssueEnv = createEnv();
  perIssueEnv.MISAKANET_D1 = createDigestD1({
    questions: [{
      issue_number: 1362, dedup_hash: key(pendingProblem), problem: pendingProblem,
      status: 'pending', issue_url: 'https://github.com/x/issues/1362',
    }],
  });
  const digestEnv = createEnv();
  digestEnv.MISAKANET_D1 = createDigestD1({
    digestQuestions: [{
      digest_issue: 500, comment_id: 9001, dedup_hash: key(pendingProblem), problem: pendingProblem,
      status: 'pending', issue_url: 'https://github.com/x/issues/500#issuecomment-9001',
    }],
  });

  const byIssue = await inbox({ intake_id: 'issue-1362' }, perIssueEnv);
  const byDigest = await inbox({ intake_id: `q-${key(pendingProblem)}` }, digestEnv);

  assert.deepEqual(Object.keys(byDigest).sort(), Object.keys(byIssue).sort(),
    'a caller that polls q-<dedup8> must not have to learn a second vocabulary');
  assert.equal(byIssue.status, 'pending');
  assert.equal(byDigest.status, 'pending');
  assert.equal(byDigest.intake_id, `q-${key(pendingProblem)}`);
  assert.equal(byDigest.issue_url, 'https://github.com/x/issues/500#issuecomment-9001',
    'issue_url is the comment permalink, so the reporter can open their own question');

  // Answered reads the same way; only the note says where it was answered.
  const answeredEnv = createEnv();
  answeredEnv.MISAKANET_D1 = createDigestD1({
    digestQuestions: [{
      digest_issue: 500, comment_id: 9001, dedup_hash: key(answeredProblem), problem: answeredProblem,
      status: 'answered', answer: '## Answered\nReply with the marker.', answered_at: '2026-12-12 00:00:00',
      issue_url: 'https://github.com/x/issues/500#issuecomment-9001',
    }],
  });
  const answered = await inbox({ intake_id: `q-${key(answeredProblem)}` }, answeredEnv);
  assert.equal(answered.status, 'answered');
  assert.match(answered.answer, /Reply with the marker/);
  assert.equal(answered.answered_at, '2026-12-12 00:00:00');

  // The documented dedup_key path reaches the same row — `me_inbox` says it works for any intake,
  // and a question filed as a comment has no `questions` row to find it in.
  const byKey = await inbox({ dedup_key: key(pendingProblem) }, digestEnv);
  assert.equal(byKey.status, 'pending');
  assert.equal(byKey.intake_id, `q-${key(pendingProblem)}`);
});

test('an unknown q- id stays unknown — not found is not the same claim as never happened', async () => {
  const env = createEnv();
  env.MISAKANET_D1 = createDigestD1();
  const result = await inbox({ intake_id: 'q-deadbeef' }, env);
  assert.equal(result.status, 'unknown');
  assert.equal(result.intake_id, 'q-deadbeef');
  assert.match(result.note, /cannot be determined/i);
});
