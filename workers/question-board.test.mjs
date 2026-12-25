// Unit tests for the public unanswered-questions board (#6686, half A).
//
// Run: node --test workers/question-board.test.mjs
//
// What these tests are for. The endpoint's failure modes are not crashes; they are answers that read
// like good news:
//
//   * a board that publishes **fewer questions than the population it claims** — the counts identity
//     (`total_pending === displayed + hidden_merged + hidden_closed + withheld_redacted`) is asserted
//     every time, because a question that falls out of every bucket is invisible;
//   * a **failed read** rendered as an empty board — "nobody is waiting" and "cannot tell" must not
//     produce the same 200;
//   * a **D1 `problem` body** reaching an open public row — open issue rows carry the public
//     GitHub title; only bot/window-closed pending rows (with no excluded label) may carry the
//     cleaned first line of their submitted D1 problem, while manually closed / unverified rows,
//     duplicate entries and auto-attention-gate rows stay hidden;
//   * a **burst** of requests each paying five GitHub calls because the cache is only written after a
//     successful build.
//
// The board builder is pure and is driven with literals; the handler is driven through the real
// `storeGet`/`storePut`/`d1Binding` helpers with the repository's KV-in-D1 stub, so the cache tests
// exercise the same code the worker runs.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import worker, {
  buildQuestionBoard,
  cleanQuestionBoardText,
  handleQuestionBoard,
  parseBountyClusters,
  QUESTION_BOARD_ATTENTION_PAGES,
  QUESTION_BOARD_CACHE_KEY,
  QUESTION_BOARD_CLOSED_QUESTION_PAGES,
  QUESTION_BOARD_FAIL_KEY,
  QUESTION_BOARD_LAST_KEY,
  QUESTION_BOARD_PENDING_ISSUE_LIMIT,
  QUESTION_BOARD_PROBLEM_SUBSTR,
} from './register-proxy-sw.js';
import { withKvStore } from './_test-kv-store.mjs';

const NOW = new Date('2026-12-15T07:20:00Z');
const TOKEN = 'ghp_' + 'x'.repeat(36);
const COUNT_KEYS = [
  'total_pending', 'pending_issues', 'pending_digest', 'displayed', 'shown_hot', 'shown_tail',
  'hidden_merged', 'hidden_closed', 'withheld_redacted', 'clusters', 'degraded',
];
const ROW_KEYS = ['bounty', 'count', 'first_seen', 'id', 'kind', 'last_seen', 'title', 'url'];

// ── fixtures ──────────────────────────────────────────────────────────────────

function pendingRow(number, { created = '2026-11-01 00:00:00', updated = created } = {}) {
  return { issue_number: number, created, updated };
}

function digestRow(problem, { comment = 900, created = '2026-12-14 00:00:00' } = {}) {
  return {
    dedup_hash: 'deadbeef', digest_issue: 666, comment_id: comment, problem,
    source: 'codex', issue_url: `https://github.com/Ikalus1988/MisakaNet/issues/666#issuecomment-${comment}`,
    created, updated: created,
  };
}

function openIssue(number, title, { id = number, updated = '2026-11-05T00:00:00Z' } = {}) {
  return {
    number, title, state: 'open', id,
    html_url: `https://github.com/Ikalus1988/MisakaNet/issues/${number}`,
    created_at: '2026-11-01T00:00:00Z', updated_at: updated,
  };
}

function bountyIssue(number, anchor, members, { state = 'open' } = {}) {
  const body = [
    `<!-- misakanet-question-bounty:anchor-${anchor} -->`,
    '',
    '## Context',
    '',
    ...members.map((member) => `- #${member} — [Question] something about member ${member}`),
  ].join('\n');
  return {
    number, state, body, title: '[Bounty] `widget` — answer 2 linked question(s)',
    html_url: `https://github.com/Ikalus1988/MisakaNet/issues/${number}`,
  };
}

function board(overrides = {}) {
  return buildQuestionBoard({
    pendingIssues: [], digestRows: [], openIssues: [], bountyIssues: [],
    now: NOW, ...overrides,
  });
}

// `hidden_*` are issue-side only (a digest row is always displayable), so the identity is over the
// whole pending population: every row is either on the board or in one named bucket.
function identity(counts) {
  return counts.displayed + counts.hidden_merged + counts.hidden_closed + counts.withheld_redacted;
}

// A D1 stub that answers the two pending reads and **refuses** a `problem` column on `questions`,
// which is the privacy rule stated as a fact about the SQL rather than about the response.
function createBoardD1({ pending = [], digest = [], failOn = null } = {}) {
  const statements = [];
  return {
    statements,
    prepare(sql) {
      const text = String(sql);
      statements.push(text);
      const stmt = {
        bind() { return stmt; },
        async all() {
          if (failOn && failOn.test(text)) throw new Error('D1_ERROR: no such table: questions');
          const limitMatch = /\bLIMIT\s+(\d+)/i.exec(text);
          const cap = limitMatch ? Number(limitMatch[1]) : Number.POSITIVE_INFINITY;
          if (/FROM questions/i.test(text)) {
            return { results: pending.slice(0, cap) };
          }
          if (/FROM digest_questions/i.test(text)) return { results: digest.slice(0, cap) };
          return { results: [] };
        },
        async run() { return { success: true }; },
      };
      return stmt;
    },
  };
}

function createEnv({ pending = [], digest = [], kv = true, token = TOKEN, failOn = null } = {}) {
  const d1 = withKvStore(createBoardD1({ pending, digest, failOn }));
  const env = { MISAKANET_D1: d1, _d1: d1 };
  if (token) env.REGISTER_TOKEN = token;
  if (kv) env.MISAKANET_KV = null;
  return env;
}

/** A `fetch` stand-in that answers GitHub's open-issue lists and records every call. */
function stubGithub({
  questions = [], closedQuestions = [], bounties = [], duplicates = [], attention = [],
  status = 200, onCall = null,
} = {}) {
  const calls = [];
  const previous = globalThis.fetch;
  globalThis.fetch = async (input, init = {}) => {
    const url = String(input);
    const headers = init.headers || {};
    calls.push({ url, authorization: headers.Authorization || null, headers });
    if (onCall) {
      const answer = onCall({ url, authorization: headers.Authorization || null, calls });
      if (answer) return answer;
    }
    if (status !== 200) return new Response('{"message":"nope"}', { status });
    const state = /[?&]state=([a-z-]+)/i.exec(url)?.[1]?.toLowerCase() || 'open';
    const label = /labels=question/.test(url) ? 'question'
      : /labels=duplicate/.test(url) ? 'duplicate'
      : /labels=auto-attention-gate/.test(url) ? 'attention' : 'bounty';
    const rows = label === 'question' ? (state === 'closed' ? closedQuestions : questions)
      : label === 'duplicate' ? duplicates
      : label === 'attention' ? attention : bounties;
    const page = Number(/[&?]page=(\d+)/.exec(url)?.[1] || '1');
    const slice = rows.slice((page - 1) * 100, page * 100);
    return new Response(JSON.stringify(slice), { status: 200, headers: { 'content-type': 'application/json' } });
  };
  return {
    calls,
    restore() { globalThis.fetch = previous; },
  };
}

const boardRequest = (init = {}) =>
  new Request('https://misakanet.org/api/insights/question-board', { method: 'GET', ...init });

// `handleQuestionBoard` starts its GitHub reads in parallel with the D1 reads. When D1 fails it
// answers immediately, so the remaining GitHub reads are still in flight when the test restores
// `globalThis.fetch`. Yielding one macrotask turn lets that stub-only microtask chain settle before
// the stub is removed, so no straggler can reach the real network after the test.
const settleBoardReads = () => new Promise((resolve) => setImmediate(resolve));

// ── the counts identity, and the keys that must always be present ─────────────

test('every count key is present, including the zeros', () => {
  const counts = board().counts;
  for (const key of COUNT_KEYS) {
    assert.ok(Object.hasOwn(counts, key), `counts.${key} is missing — a zero must be explicit`);
    assert.equal(typeof counts[key], 'number');
  }
  assert.equal(counts.total_pending, 0);
  assert.equal(counts.degraded, 0);
});

test('the population identity holds: nothing falls out of every bucket', () => {
  const counts = board({
    pendingIssues: [pendingRow(1), pendingRow(2), pendingRow(3), pendingRow(4)],
    openIssues: [openIssue(1, '[Question] one'), openIssue(2, '[Question] two')],
    digestRows: [digestRow('a digest question')],
  }).counts;
  assert.equal(counts.pending_issues, 4);
  assert.equal(counts.pending_digest, 1);
  assert.equal(counts.total_pending, 5);
  assert.equal(counts.displayed, 3);              // 2 open issues + 1 digest row
  assert.equal(counts.hidden_closed, 2);          // 3 and 4 are pending but closed
  assert.equal(identity(counts), counts.total_pending);
});

test('a pending row whose issue is closed is counted, never rendered', () => {
  // The measured shape (#6686): a D1 row survives the issue. Without this, the board would publish a
  // link to a thread nobody can comment on.
  const result = board({
    pendingIssues: [pendingRow(6524)],
    openIssues: [],
  });
  assert.deepEqual(result.hot, []);
  assert.deepEqual(result.tail, []);
  assert.equal(result.counts.hidden_closed, 1);
  assert.equal(result.counts.displayed, 0);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('a closed pending row closed by an automated window still renders from D1 (#6784 preserved)', () => {
  const result = board({
    pendingIssues: [{
      issue_number: 88, problem: '## Problem\n\nHow do I reload MCP config after a restart?',
      issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/88',
      created: '2026-11-01 00:00:00', updated: '2026-11-02 00:00:00',
    }],
    openIssues: [],
    closedQuestionIssues: [{
      number: 88, state: 'closed', closed_by: { login: 'github-actions[bot]', type: 'Bot' },
      labels: [{ name: 'question' }, { name: 'needs-answer' }],
    }],
  });
  assert.equal(result.counts.pending_issues, 1);
  assert.equal(result.counts.displayed, 1);
  assert.equal(result.counts.hidden_closed, 0);
  assert.equal(result.tail.length, 1);
  assert.equal(result.tail[0].id, 'c-88');
  assert.equal(result.tail[0].title, 'How do I reload MCP config after a restart?');
  assert.equal(result.tail[0].url, 'https://github.com/Ikalus1988/MisakaNet/issues/88');
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('#6499-style manually closed withdrawal request is hidden from the public board', () => {
  const result = board({
    pendingIssues: [{
      issue_number: 6499,
      problem: '提交者请求撤回并删除 issue #6497，请维护者直接关闭或删除，勿转为 lesson。',
      issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/6499',
      created: '2026-12-08 09:42:39', updated: '2026-12-08 09:42:39',
    }],
    openIssues: [],
    closedQuestionIssues: [{
      number: 6499, state: 'closed', closed_by: { login: 'Ikalus1988', type: 'User' },
      labels: [{ name: 'question' }, { name: 'needs-answer' }],
    }],
  });
  assert.deepEqual(result.hot, []);
  assert.deepEqual(result.tail, []);
  assert.deepEqual(result.new_questions, []);
  assert.equal(result.counts.hidden_closed, 1);
  assert.equal(result.counts.displayed, 0);
  assert.equal(identity(result.counts), result.counts.total_pending);
  assert.equal(JSON.stringify(result).includes('撤回'), false, 'withdrawal text must not be published');
});

test('a closed pending row without verified closed_by metadata fails closed', () => {
  const result = board({
    pendingIssues: [pendingRow(6500)],
    openIssues: [],
    closedQuestionIssues: [
      { number: 6500, state: 'closed', labels: [{ name: 'question' }] },
      { number: 6501, state: 'closed', closed_by: { login: 'someone' }, labels: [{ name: 'question' }] },
    ],
  });
  assert.deepEqual(result.tail, []);
  assert.equal(result.counts.hidden_closed, 1);
  assert.equal(result.counts.displayed, 0);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('bot-closed rows carrying an excluded label stay hidden (answered/auto-rejected/not-a-lesson/...)', () => {
  const excluded = ['answered', 'auto-rejected', 'not-a-lesson', 'invalid', 'spam', 'wontfix'];
  for (const label of excluded) {
    const result = board({
      pendingIssues: [{
        issue_number: 700, problem: 'How do I stop widget A from crashing?',
        issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/700',
        created: '2026-11-01 00:00:00', updated: '2026-11-02 00:00:00',
      }],
      openIssues: [],
      closedQuestionIssues: [{
        number: 700, state: 'closed', closed_by: { login: 'github-actions[bot]', type: 'Bot' },
        labels: [{ name: 'question' }, { name: label }],
      }],
    });
    assert.deepEqual(result.tail, [], label);
    assert.equal(result.counts.hidden_closed, 1, label);
    assert.equal(result.counts.displayed, 0, label);
    assert.equal(identity(result.counts), result.counts.total_pending, label);
  }
});

test('closed-question lookup marked incomplete/degraded fails closed and marks degraded', () => {
  const result = board({
    pendingIssues: [pendingRow(701)],
    openIssues: [],
    closedQuestionIssues: [],
    closedQuestionsDegraded: true,
  });
  assert.deepEqual(result.tail, []);
  assert.equal(result.counts.hidden_closed, 1);
  assert.equal(result.counts.displayed, 0);
  assert.equal(result.degraded, true);
  assert.equal(result.counts.degraded, 1);
  assert.equal(result.meta.closed_questions, 'incomplete');
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('a duplicate label from the closed-question lookup classifies as merged', () => {
  const result = board({
    pendingIssues: [pendingRow(6510)],
    openIssues: [],
    closedQuestionIssues: [{
      number: 6510, state: 'closed', closed_by: { login: 'github-actions[bot]', type: 'Bot' },
      labels: [{ name: 'duplicate' }, { name: 'question' }],
    }],
  });
  assert.equal(result.counts.hidden_merged, 1);
  assert.equal(result.counts.hidden_closed, 0);
  assert.equal(result.counts.displayed, 0);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('a closed auto-attention-gate row stays hidden even when D1 has problem text', () => {
  const result = board({
    pendingIssues: [{
      issue_number: 3454, problem: 'how to crack a commercial software license',
      issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/3454',
      created: '2026-10-17 00:00:00', updated: '2026-10-17 00:00:00',
    }],
    attentionIssues: [{ number: 3454, state: 'closed', labels: [{ name: 'auto-attention-gate' }] }],
  });
  assert.deepEqual(result.tail, []);
  assert.equal(result.counts.hidden_closed, 1);
  assert.equal(result.counts.displayed, 0);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('a closed pending row carrying `duplicate` is classified as merged, not as closed by hand', () => {
  // The split #6686 measured is 35 merged / 29 closed. Only the `duplicate` label can answer "was this
  // merged?" for a row no open bounty body mentions any more, and the two buckets are not cosmetics:
  // `hidden_closed` is the answer "somebody closed this", `hidden_merged` is "this is one of three
  // askers of the question above".
  const result = board({
    pendingIssues: [pendingRow(1), pendingRow(2), pendingRow(3)],
    openIssues: [openIssue(1, '[Question] one')],
    closedDuplicateIssues: [{ number: 2, state: 'closed', labels: [{ name: 'duplicate' }] }],
  });
  assert.equal(result.counts.hidden_merged, 1);
  assert.equal(result.counts.hidden_closed, 1);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('a pending row whose issue is open but has no readable title is withheld, not rendered', () => {
  const result = board({
    pendingIssues: [pendingRow(7)],
    openIssues: [openIssue(7, '   ')],
  });
  assert.deepEqual(result.tail, []);
  assert.equal(result.counts.withheld_redacted, 1);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

// ── hot: bounty clusters ──────────────────────────────────────────────────────

test('a bounty cluster becomes one hot row with the occurrences the cluster has', () => {
  const result = board({
    pendingIssues: [pendingRow(11, { created: '2026-11-01 00:00:00' }),
      pendingRow(12, { created: '2026-11-03 00:00:00', updated: '2026-12-10 00:00:00' }),
      pendingRow(13, { created: '2026-11-05 00:00:00' })],
    openIssues: [openIssue(11, '[Question] sonarr rescan series id'),
      openIssue(12, '[Question] sonarr rescan series id')],
    bountyIssues: [bountyIssue(5011, 12, [11, 12, 13])],
  });
  assert.equal(result.hot.length, 1);
  const row = result.hot[0];
  assert.equal(row.id, 'c-12', 'the anchor is the member the bounty body names');
  assert.equal(row.count, 3);
  assert.equal(row.first_seen, '2026-11-01');
  assert.equal(row.last_seen, '2026-12-10');
  assert.deepEqual(row.bounty, {
    number: 5011, url: 'https://github.com/Ikalus1988/MisakaNet/issues/5011', state: 'open',
  });
  assert.equal(result.counts.hidden_merged, 0, 'a plain closed member is not a duplicate/merge');
  assert.equal(result.counts.hidden_closed, 1, '#13 has no D1 fallback text in this fixture');
  assert.deepEqual(result.tail, [], 'the cluster is one row, not one per member');
});

test('an anchor that is closed falls back to the oldest open member', () => {
  const result = board({
    pendingIssues: [pendingRow(21, { created: '2026-11-01 00:00:00' }),
      pendingRow(22, { created: '2026-11-04 00:00:00' }),
      pendingRow(23, { created: '2026-11-02 00:00:00' })],
    openIssues: [openIssue(22, '[Question] x'), openIssue(23, '[Question] x')],
    bountyIssues: [bountyIssue(5021, 21, [21, 22, 23])],
  });
  assert.equal(result.hot.length, 1);
  assert.equal(result.hot[0].id, 'c-23', 'oldest open member, not the marker anchor');
  assert.equal(result.hot[0].count, 3);
  assert.equal(result.counts.hidden_merged, 0);
  assert.equal(result.counts.hidden_closed, 1);
});

test('a cluster that shrank to one pending member falls back to the tail', () => {
  const result = board({
    pendingIssues: [pendingRow(31)],
    openIssues: [openIssue(31, '[Question] widget will not start')],
    bountyIssues: [bountyIssue(5031, 31, [31, 99])],   // 99 has no pending row any more: answered
  });
  assert.deepEqual(result.hot, []);
  assert.equal(result.tail.length, 1);
  assert.equal(result.tail[0].count, 1);
  assert.equal(result.counts.clusters, 0, 'one pending member is not a cluster');
});

test('a bounty body that cannot be parsed leaves its questions as singletons', () => {
  const result = board({
    pendingIssues: [pendingRow(41), pendingRow(42)],
    openIssues: [openIssue(41, '[Question] one'), openIssue(42, '[Question] two')],
    bountyIssues: [{ number: 5041, state: 'open', body: 'not a bounty body at all' },
      { number: 5042, state: 'open', body: null }],
  });
  assert.equal(result.tail.length, 2, 'a parse failure must not drop a question');
  assert.equal(result.hot.length, 0);
  assert.equal(result.meta.unparsed_bounties, 2);
});

test('two bounty issues for one anchor are merged, not counted twice', () => {
  const { clusters, unparsed } = parseBountyClusters([
    bountyIssue(5051, 51, [51, 52]),
    bountyIssue(5052, 51, [52, 53], { state: 'closed' }),
    bountyIssue(5053, 54, [54, 55]),
  ]);
  assert.equal(unparsed, 0);
  assert.equal(clusters.length, 2);
  const first = clusters.find((cluster) => cluster.anchor === 51);
  assert.deepEqual(first.members, [51, 52, 53]);
  assert.equal(first.bounty.number, 5051);
  assert.equal(first.bounty.state, 'open');
});

test('a retired bounty whose replacement is open resolves to the open task', () => {
  const { clusters } = parseBountyClusters([
    bountyIssue(5061, 61, [61, 62], { state: 'closed' }),
    bountyIssue(5062, 61, [61, 62], { state: 'open' }),
  ]);
  assert.equal(clusters[0].bounty.number, 5062);
});

// ── caps and ordering ────────────────────────────────────────────────────────

test('the tail is capped at 20 and ordered by the documented score', () => {
  const pendingIssues = [];
  const openIssues = [];
  for (let index = 0; index < 25; index += 1) {
    // Oldest first: the tail score rewards waiting time, so the oldest 20 must survive the cap.
    const month = String(1 + (index % 12)).padStart(2, '0');
    pendingIssues.push(pendingRow(100 + index, {
      created: `2026-${month}-01 00:00:00`, updated: `2026-${month}-01 00:00:00`,
    }));
    openIssues.push(openIssue(100 + index, `[Question] widget ${index} will not start`));
  }
  const result = board({ pendingIssues, openIssues });
  assert.equal(result.tail.length, 20);
  assert.equal(result.counts.shown_tail, 20);
  assert.equal(result.counts.displayed, 25);
  assert.equal(result.meta.lists_capped, true, 'the display cap must say it is a cap');
  assert.equal(result.meta.truncated, false, 'no page cap was hit: these are all the questions read');
  assert.ok(result.tail[0].first_seen <= result.tail[4].first_seen);
});

test('the hot list is capped at 10', () => {
  const pendingIssues = [];
  const openIssues = [];
  const bountyIssues = [];
  for (let index = 0; index < 12; index += 1) {
    const anchor = 200 + index * 2;
    pendingIssues.push(pendingRow(anchor), pendingRow(anchor + 1));
    openIssues.push(openIssue(anchor, `[Question] cluster ${index} widget`),
      openIssue(anchor + 1, `[Question] cluster ${index} widget`));
    bountyIssues.push(bountyIssue(6000 + index, anchor, [anchor, anchor + 1]));
  }
  const result = board({ pendingIssues, openIssues, bountyIssues });
  assert.equal(result.counts.clusters, 12);
  assert.equal(result.hot.length, 10);
  assert.equal(result.counts.shown_hot, 10);
});

test('a bigger cluster outranks a fresher pair of the same age', () => {
  const result = board({
    pendingIssues: [pendingRow(301, { created: '2026-11-01 00:00:00', updated: '2026-11-01 00:00:00' }),
      pendingRow(302, { created: '2026-11-01 00:00:00', updated: '2026-11-01 00:00:00' }),
      pendingRow(311, { created: '2026-11-01 00:00:00', updated: '2026-11-01 00:00:00' }),
      pendingRow(312, { created: '2026-11-01 00:00:00', updated: '2026-11-01 00:00:00' }),
      pendingRow(313, { created: '2026-11-01 00:00:00', updated: '2026-11-01 00:00:00' })],
    openIssues: [openIssue(301, '[Question] a'), openIssue(302, '[Question] a'),
      openIssue(311, '[Question] b'), openIssue(312, '[Question] b'), openIssue(313, '[Question] b')],
    bountyIssues: [bountyIssue(6101, 301, [301, 302]), bountyIssue(6111, 311, [311, 312, 313])],
  });
  assert.equal(result.hot.length, 2);
  assert.equal(result.hot[0].id, 'c-311', 'with the same freshness, log1p(3) beats log1p(2)');
});

test('a cluster whose members are all bot-closed still renders from their D1 pending text', () => {
  const result = board({
    pendingIssues: [
      { issue_number: 41, problem: 'How do I fix widget A?',
        issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/41',
        created: '2026-11-01 00:00:00', updated: '2026-11-01 00:00:00' },
      { issue_number: 42, problem: 'widget A keeps crashing',
        issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/42',
        created: '2026-11-02 00:00:00', updated: '2026-11-02 00:00:00' },
    ],
    openIssues: [],
    bountyIssues: [bountyIssue(6041, 41, [41, 42])],
    closedQuestionIssues: [
      { number: 41, state: 'closed', closed_by: { login: 'github-actions[bot]', type: 'Bot' }, labels: [{ name: 'question' }] },
      { number: 42, state: 'closed', closed_by: { login: 'github-actions[bot]', type: 'Bot' }, labels: [{ name: 'question' }] },
    ],
  });
  assert.equal(result.hot.length, 1);
  assert.equal(result.hot[0].id, 'c-41');
  assert.equal(result.hot[0].count, 2);
  assert.equal(result.counts.hidden_merged, 0);
  assert.equal(result.counts.hidden_closed, 0);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

test('a cluster whose members are all manually closed is hidden', () => {
  const result = board({
    pendingIssues: [
      { issue_number: 43, problem: 'Withdraw this question',
        issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/43',
        created: '2026-11-01 00:00:00', updated: '2026-11-01 00:00:00' },
      { issue_number: 44, problem: 'Withdraw this question too',
        issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/44',
        created: '2026-11-02 00:00:00', updated: '2026-11-02 00:00:00' },
    ],
    openIssues: [],
    bountyIssues: [bountyIssue(6043, 43, [43, 44])],
    closedQuestionIssues: [
      { number: 43, state: 'closed', closed_by: { login: 'Ikalus1988' }, labels: [{ name: 'question' }] },
      { number: 44, state: 'closed', closed_by: { login: 'Ikalus1988' }, labels: [{ name: 'question' }] },
    ],
  });
  assert.equal(result.hot.length, 0);
  assert.equal(result.counts.hidden_closed, 2);
  assert.equal(result.counts.displayed, 0);
  assert.equal(identity(result.counts), result.counts.total_pending);
});

// ── digest rows ──────────────────────────────────────────────────────────────

test('a digest pending row becomes a tail row from its already-public comment', () => {
  const result = board({
    digestRows: [digestRow('## Background\n\n**How** do I [reload MCP](https://example.com) config?')],
  });
  assert.equal(result.tail.length, 1);
  const row = result.tail[0];
  assert.equal(row.kind, 'digest');
  assert.equal(row.title, 'How do I reload MCP config?', 'first line, markdown and headings stripped');
  assert.equal(row.url, 'https://github.com/Ikalus1988/MisakaNet/issues/666#issuecomment-900');
  assert.equal(row.count, 1);
  assert.equal(result.counts.pending_digest, 1);
});

test('two digest questions in the same week get distinct ids', () => {
  // Measured 2026-12-15: `id` was `d-${row.comment_id || row.digest_issue}`, but the pending SELECT
  // never asked for `comment_id` — so every digest row of one week collapsed to `d-<issue>` and the
  // three rows of #6668 were indistinguishable to anything keyed on `id`.
  const result = board({
    digestRows: [
      digestRow('first question of the week', { comment: 900 }),
      digestRow('second question of the week', { comment: 901 }),
    ],
  });
  assert.equal(result.tail.length, 2);
  const ids = result.tail.map((row) => row.id);
  assert.deepEqual(ids.sort(), ['d-900', 'd-901'], 'the comment id, not the week issue, is the identity');
  assert.equal(new Set(ids).size, 2, 'two rows in one week must not share an id');
});

test('the digest read asks for comment_id, because the id is built from it', () => {
  // The D1 stub above answers with literals, so a column dropped from the SELECT is invisible to the
  // behavioural test — this one reads the statement instead.
  const source = readFileSync(new URL('./register-proxy-sw.js', import.meta.url), 'utf8');
  // There is more than one `FROM digest_questions` statement (the answered/inbox read does not build an
  // id), so pin the pending one by its own column list rather than by "the first SELECT in the file".
  assert.ok(
    source.includes('"SELECT dedup_hash, digest_issue, comment_id, SUBSTR(problem, 1, "'),
    'the pending digest read must ask for comment_id: id is `d-${comment_id}`, and without the column '
    + 'every row of one week collapses to `d-<week>`');
});

test('a digest title is capped at 160 characters on a word boundary', () => {
  const long = `widget ${'and '.repeat(80)}will not start`;
  const title = cleanQuestionBoardText(long);
  assert.ok(title.length <= 161, title.length);
  assert.ok(title.endsWith('…'));
  assert.ok(!title.includes('  '));
});

test('a digest row with a secret-shaped first line is withheld', () => {
  const result = board({ digestRows: [digestRow(`my token is ${TOKEN}`)] });
  assert.deepEqual(result.tail, []);
  assert.equal(result.counts.withheld_redacted, 1);
  assert.equal(JSON.stringify(result).includes(TOKEN), false);
});

// ── privacy: the whitelist and the columns that must never be read ────────────

test('an issue row carries the public GitHub title and never the D1 problem body', () => {
  const result = board({
    pendingIssues: [{ issue_number: 77, problem: 'SECRET-BODY-TEXT', created: '2026-11-01 00:00:00' }],
    openIssues: [openIssue(77, '[Question] sonarr rescan series id')],
  });
  assert.equal(result.tail[0].title, 'sonarr rescan series id');
  assert.equal(JSON.stringify(result).includes('SECRET-BODY-TEXT'), false);
  assert.equal(JSON.stringify(result).includes('problem'), false, 'no `problem` key may be returned');
});

test('an issue row without html_url falls back to the public GitHub URL, not the API URL', () => {
  const issue = openIssue(78, '[Question] fallback url row');
  delete issue.html_url;
  const result = board({
    pendingIssues: [pendingRow(78)],
    openIssues: [issue],
  });
  assert.equal(result.tail.length, 1);
  assert.equal(result.tail[0].url, 'https://github.com/Ikalus1988/MisakaNet/issues/78');
  assert.equal(new URL(result.tail[0].url).hostname, 'github.com');
});

test('rows carry exactly the whitelisted fields', () => {
  const result = board({
    pendingIssues: [pendingRow(81), pendingRow(82)],
    openIssues: [openIssue(81, '[Question] a'), openIssue(82, '[Question] b')],
    bountyIssues: [bountyIssue(5081, 81, [81, 82])],
    digestRows: [digestRow('a digest question')],
  });
  const rows = [...result.hot, ...result.tail];
  assert.ok(rows.length >= 2);
  for (const row of rows) {
    assert.deepEqual(Object.keys(row).sort(), ROW_KEYS, JSON.stringify(row));
  }
});

test('a secret-shaped title withholds the row and is counted', () => {
  const result = board({
    pendingIssues: [pendingRow(91), pendingRow(92)],
    openIssues: [openIssue(91, '[Question] fine'), openIssue(92, `[Question] token ${TOKEN}`)],
  });
  assert.deepEqual(result.tail.map((row) => row.id), ['c-91']);
  assert.equal(result.counts.withheld_redacted, 1);
  assert.equal(identity(result.counts), result.counts.total_pending);
  assert.equal(JSON.stringify(result).includes(TOKEN), false);
});

test('the payload declares the privacy contract', () => {
  const result = board({
    pendingIssues: [pendingRow(93)],
    openIssues: [openIssue(93, '[Question] fine')],
  });
  assert.deepEqual(result.meta.privacy, 'public-issues-and-pending-d1');
  assert.equal(result.meta.raw_query, false);
  for (const forbidden of ['answer', 'dedup_hash', 'author', 'ip', 'user_agent']) {
    assert.equal(JSON.stringify(result).includes(`"${forbidden}"`), false, forbidden);
  }
});

// ── the title cap is counted in characters, not UTF-16 units (#6711) ──────────

/** The lone surrogates in a string: `[...text]` iterates code points, so a half pair is one entry. */
function loneSurrogates(value) {
  return [...String(value)].filter((character) => {
    const code = character.codePointAt(0);
    return code >= 0xd800 && code <= 0xdfff;
  });
}

// The cap is 160 characters; the old code cut 159 **UTF-16 units**, so a pair starting at unit 158
// was split and `JSON.stringify` emitted `\ud83d` — which a browser renders as `�`.
function cutAcrossAnEmoji() {
  return `${'a'.repeat(158)}😀tail`;
}

test('a cut that lands on an emoji does not leave half a character', () => {
  const title = cleanQuestionBoardText(cutAcrossAnEmoji());
  assert.deepEqual(loneSurrogates(title), [], 'no lone surrogate may reach the payload');
  assert.equal([...title].length, 160, 'the cap counts characters a reader sees');
  assert.equal(title.endsWith('…'), true);
  // 158 'a' + the emoji (one character) + the ellipsis: 160 characters, 161 UTF-16 units.
  assert.equal(title.length, 161);
  assert.equal([...title].slice(-2).join(''), '😀…');
});

test('a cut with a space still prefers the word boundary and stays on code points', () => {
  const title = cleanQuestionBoardText(`${'a'.repeat(140)} ${'b'.repeat(17)}😀tail`);
  assert.deepEqual(loneSurrogates(title), []);
  assert.equal(title, `${'a'.repeat(140)}…`, 'the word boundary wins, and the emoji is not split');
  assert.equal(title.endsWith('…'), true);
});

test('the JSON of such a title has no surrogate escape and parses back clean', () => {
  const title = cleanQuestionBoardText(cutAcrossAnEmoji());
  const blob = JSON.stringify({ title });
  assert.equal(/\\u[dD][89abAB][0-9a-fA-F]{2}/.test(blob), false, blob.slice(-40));
  const parsed = JSON.parse(blob);
  assert.deepEqual(loneSurrogates(parsed.title), []);
  assert.equal(parsed.title, title);
});

test('a lone surrogate that arrived in the source is dropped, not republished', () => {
  // A truncated upstream write can hand the board half a pair; slicing by code points cannot repair
  // that, so the filter removes it before the text is measured or cut.
  const title = cleanQuestionBoardText('abc\udca6def');
  assert.equal(title, 'abcdef');
  assert.deepEqual(loneSurrogates(title), []);
});

test('a title under the cap is returned unchanged, emoji included', () => {
  const source = 'How do I stop 😀 from appearing twice?';
  const title = cleanQuestionBoardText(source);
  assert.equal(title, source);
  assert.deepEqual(loneSurrogates(title), []);
});

test('the board payload carries no lone surrogate anywhere', () => {
  const result = board({
    digestRows: [digestRow(cutAcrossAnEmoji(), { created: '2026-12-14 00:00:00' })],
  });
  const blob = JSON.stringify(result);
  assert.equal(/\\u[dD][89abAB][0-9a-fA-F]{2}/.test(blob), false,
    'a lone surrogate is exactly what JSON.stringify escapes as \\udXXX');
  for (const row of [...result.hot, ...result.tail, ...result.new_questions]) {
    assert.deepEqual(loneSurrogates(row.title), [], `${row.id}: ${row.title}`);
  }
});

// ── the new-question slot (#6686, 2026-12-15) ────────────────────────────────
// 24 old single questions: the tail is full, so a *new* row cannot appear in it. That is the
// production shape (218 tail candidates for 20 slots) and the only state in which the new slot has
// anything to do — with a half-empty tail every row is already visible there.
function denseTail({ count = 24, prefix = 500 } = {}) {
  const pendingIssues = [];
  const openIssues = [];
  for (let index = 0; index < count; index += 1) {
    const day = String(1 + (index % 28)).padStart(2, '0');
    pendingIssues.push(pendingRow(prefix + index, {
      created: `2026-09-${day} 00:00:00`, updated: `2026-09-${day} 00:00:00`,
    }));
    openIssues.push(openIssue(prefix + index, `[Question] old widget ${index} will not start`));
  }
  return { pendingIssues, openIssues };
}


test('three pending digest questions fill the slot with the two newest', () => {
  // The reason this slot exists: `tail` scores by waiting time, so these three never win a tail slot
  // while the tail is full — which it is on production data.
  const result = board({
    ...denseTail(),
    digestRows: [
      digestRow('digest question old', { comment: 900, created: '2026-12-01 00:00:00' }),
      digestRow('digest question newest', { comment: 902, created: '2026-12-14 00:00:00' }),
      digestRow('digest question middle', { comment: 901, created: '2026-12-10 00:00:00' }),
    ],
  });
  assert.deepEqual(result.new_questions.map((row) => row.id), ['d-902', 'd-901']);
  assert.equal(result.counts.shown_new, 2);
  assert.equal(result.counts.pending_digest, 3);
  assert.equal(result.tail.length, 20);
  assert.equal(result.tail.some((row) => row.kind === 'digest'), false,
    'the three digest rows are not in the tail, so the new slot is not a duplicate of it');
});

test('when the digest population is short the slot is filled from the newest unshown issues', () => {
  // 22 issue rows: the tail keeps its 20 oldest, so the two newest are exactly what the tail cannot
  // show — and one digest row takes the first new slot.
  const pendingIssues = [];
  const openIssues = [];
  for (let index = 0; index < 22; index += 1) {
    const day = String(1 + index).padStart(2, '0');
    pendingIssues.push(pendingRow(200 + index, {
      created: `2026-10-${day} 00:00:00`, updated: `2026-10-${day} 00:00:00`,
    }));
    openIssues.push(openIssue(200 + index, `[Question] widget ${index} will not start`));
  }
  const result = board({
    pendingIssues,
    openIssues,
    digestRows: [digestRow('a digest question', { created: '2026-12-14 00:00:00' })],
  });
  assert.equal(result.tail.length, 20, 'the new slot must not take a tail slot away');
  assert.equal(result.counts.shown_tail, 20);
  assert.equal(result.new_questions.length, 2);
  assert.equal(result.new_questions[0].kind, 'digest');
  assert.equal(result.new_questions[1].id, 'c-221', 'the newest issue row the tail cap left out');
  const tailIds = new Set(result.tail.map((row) => row.id));
  assert.equal(new Set([...result.new_questions.map((row) => row.id), ...tailIds]).size,
    result.new_questions.length + tailIds.size, 'no row may appear twice');
});

test('a row already shown in hot or tail is never repeated in the new slot', () => {
  const shared = '[Question] sonarr rescan series id fails';
  const result = board({
    pendingIssues: [pendingRow(1, { created: '2026-11-01 00:00:00' }),
      pendingRow(2, { created: '2026-11-02 00:00:00' })],
    openIssues: [openIssue(1, shared), openIssue(2, shared)],
    bountyIssues: [bountyIssue(7001, 1, [1, 2])],
    // A very old digest row lands in the tail; the new slot must not re-list it.
    digestRows: [digestRow('an old digest question', { created: '2026-01-01 00:00:00' })],
  });
  assert.equal(result.hot.length, 1);
  const shown = new Set([...result.hot, ...result.tail].map((row) => row.id));
  const digestId = result.tail.find((row) => row.kind === 'digest')?.id;
  if (digestId) assert.equal(result.new_questions.some((row) => row.id === digestId), false);
  for (const row of result.new_questions) assert.equal(shown.has(row.id), false);
});

test('a cluster member is not offered as a separate new question', () => {
  const result = board({
    pendingIssues: [pendingRow(11), pendingRow(12)],
    openIssues: [openIssue(11, '[Question] a'), openIssue(12, '[Question] a')],
    bountyIssues: [bountyIssue(7011, 11, [11, 12])],
  });
  assert.equal(result.hot.length, 1);
  assert.deepEqual(result.new_questions, []);
});

test('no digest rows and nothing new left over means an empty slot, not a padded one', () => {
  const result = board({
    pendingIssues: [pendingRow(21)],
    openIssues: [openIssue(21, '[Question] the only one')],
  });
  assert.deepEqual(result.new_questions, []);
  assert.equal(result.counts.shown_new, 0);
  assert.equal(result.tail.length, 1, 'the question is shown in the tail instead');
});

test('a withheld digest row is not offered in the new slot either', () => {
  const token = 'ghp_' + 'y'.repeat(36);
  const result = board({
    ...denseTail(),
    digestRows: [digestRow(`token ${token}`, { created: '2026-12-14 00:00:00' }),
      digestRow('a clean question', { comment: 902, created: '2026-12-13 00:00:00' })],
  });
  const ids = result.new_questions.map((row) => row.id);
  assert.equal(ids[0], 'd-902', 'the clean digest row keeps the digest priority');
  assert.equal(ids.includes('d-901'), false, 'the withheld row is not a candidate');
  assert.equal(ids.length, 2, 'a withheld digest row leaves the slot to be filled elsewhere');
  assert.equal(result.counts.withheld_redacted, 1, 'the withheld row is counted once, not twice');
  assert.equal(JSON.stringify(result).includes(token), false);
});

test('new rows carry the same whitelisted fields and no problem text', () => {
  const dense = denseTail();
  const result = board({
    pendingIssues: [...dense.pendingIssues, pendingRow(31, { created: '2026-12-14 00:00:00' })],
    openIssues: [...dense.openIssues, openIssue(31, '[Question] an issue question about widgets')],
    digestRows: [digestRow('a digest question about widgets', { created: '2026-12-14 00:00:00' })],
  });
  const rows = result.new_questions;
  assert.equal(rows.length, 2);
  for (const row of rows) {
    assert.deepEqual(Object.keys(row).sort(), ROW_KEYS, JSON.stringify(row));
  }
  assert.equal(JSON.stringify(result).includes('"problem"'), false);
  assert.equal(result.new_questions.every((row) => row.count === 1), true);
});

test('the 502 body has the new slot as an empty list, not a missing key', async () => {
  const env = { REGISTER_TOKEN: TOKEN };
  const stub = stubGithub();
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 502);
    const body = await response.json();
    assert.deepEqual(body.new_questions, []);
    assert.equal(body.counts.shown_new, 0);
  } finally {
    await settleBoardReads();
    stub.restore();
  }
});

// ── the handler: cache, stale, degraded, 502 ─────────────────────────────────

test('a fresh cache is served without touching GitHub or D1', async () => {
  const env = createEnv({ pending: [pendingRow(1)], token: null });
  const cachedBoard = buildQuestionBoard({
    pendingIssues: [pendingRow(1)], openIssues: [openIssue(1, '[Question] cached')], now: NOW,
  });
  await env._d1.kvStore.set(QUESTION_BOARD_CACHE_KEY,
    { value: JSON.stringify({ at: NOW.toISOString(), payload: cachedBoard }) });
  const stub = stubGithub();
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.meta.cache, 'hit');
    assert.equal(body.meta.stale, false);
    assert.equal(body.counts.total_pending, 1);
    assert.equal(stub.calls.length, 0, 'a cache hit must not pay for GitHub');
  } finally {
    stub.restore();
  }
});

test('a completed build writes both cache keys and the next request is a hit', async () => {
  const env = createEnv({ pending: [pendingRow(1), pendingRow(2)] });
  const stub = stubGithub({ questions: [openIssue(1, '[Question] one'), openIssue(2, '[Question] two')] });
  try {
    const first = await handleQuestionBoard(env);
    assert.equal(first.status, 200);
    assert.equal((await first.json()).meta.cache, 'miss');
    assert.ok(env._d1.kvStore.has(QUESTION_BOARD_CACHE_KEY));
    assert.ok(env._d1.kvStore.has(QUESTION_BOARD_LAST_KEY), 'the stale copy must survive the TTL');
    const before = stub.calls.length;
    const second = await handleQuestionBoard(env);
    assert.equal((await second.json()).meta.cache, 'hit');
    assert.equal(stub.calls.length, before);
  } finally {
    stub.restore();
  }
});

test('a D1 read failure with no cache is a 502, not an empty board', async () => {
  const d1 = withKvStore(createBoardD1({ failOn: /FROM questions/i }));
  const env = { MISAKANET_D1: d1, REGISTER_TOKEN: TOKEN };
  const stub = stubGithub({ questions: [openIssue(1, '[Question] one')] });
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 502);
    const body = await response.json();
    assert.equal(body.success, false);
    assert.equal(body.available, false);
    assert.equal(body.counts.degraded, 1);
    assert.equal(body.reason, 'd1_read');
  } finally {
    await settleBoardReads();
    stub.restore();
  }
});

test('a missing D1 binding is a 502 too, and never a zero-row success', async () => {
  const env = { REGISTER_TOKEN: TOKEN };
  const stub = stubGithub();
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 502);
    assert.equal((await response.json()).reason, 'd1_unbound');
  } finally {
    await settleBoardReads();
    stub.restore();
  }
});

test('a failed rebuild serves the stale copy with stale:true and degraded:1', async () => {
  // One statement fails, not the whole binding: the stale copy lives in the same D1, and a total
  // outage is the case where `storeGet` also has nowhere to read from (covered by the 502 test).
  const env = createEnv({ failOn: /FROM questions/i });
  const staleBoard = buildQuestionBoard({
    pendingIssues: [pendingRow(5)], openIssues: [openIssue(5, '[Question] stale row')], now: NOW,
  });
  await env._d1.kvStore.set(QUESTION_BOARD_LAST_KEY,
    { value: JSON.stringify({ at: '2026-12-10T00:00:00Z', payload: staleBoard }) });


  const stub = stubGithub();
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.meta.cache, 'stale');
    assert.equal(body.meta.stale, true);
    assert.equal(body.degraded, true);
    assert.equal(body.counts.degraded, 1);
    assert.equal(body.generated_at, staleBoard.generated_at, 'a stale board reports when it was built');
  } finally {
    await settleBoardReads();
    stub.restore();
  }
});

test('a recent failure short-circuits the rebuild instead of paying five calls per request', async () => {
  const env = createEnv();
  await env._d1.kvStore.set(QUESTION_BOARD_FAIL_KEY,
    { value: JSON.stringify({ at: NOW.toISOString(), reason: 'd1_read' }) });
  const stub = stubGithub({ questions: [openIssue(1, '[Question] one')] });
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 502);
    assert.equal((await response.json()).reason, 'rebuild_failed_recently');
    assert.equal(stub.calls.length, 0);
  } finally {
    stub.restore();
  }
});

test('a refused token falls back to the anonymous read and announces it', async () => {
  const env = createEnv({ pending: [pendingRow(1)] });
  const stub = stubGithub({
    questions: [openIssue(1, '[Question] anonymous read')],
    onCall: ({ authorization }) => (authorization
      ? new Response('{"message":"Bad credentials"}', { status: 401 })
      : null),
  });
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.meta.github, 'anonymous');
    assert.equal(body.degraded, true);
    assert.equal(body.counts.degraded, 1);
    assert.equal(body.tail.length, 1);
    assert.ok(stub.calls.some((call) => call.authorization === null), 'the retry must be anonymous');
    assert.equal(JSON.stringify(body).includes(TOKEN), false, 'the token must not reach the body');
  } finally {
    stub.restore();
  }
});

test('no token at all is the same degraded path, not an error', async () => {
  const env = createEnv({ pending: [pendingRow(1)], token: null });
  const stub = stubGithub({ questions: [openIssue(1, '[Question] one')] });
  try {
    const body = await (await handleQuestionBoard(env)).json();
    assert.equal(body.meta.github, 'anonymous');
    assert.equal(body.degraded, true);
  } finally {
    stub.restore();
  }
});

test('both GitHub attempts failing is a 502 and writes the short failure key', async () => {
  const env = createEnv({ pending: [pendingRow(1)] });
  const stub = stubGithub({ status: 500 });
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 502);
    const body = await response.json();
    assert.equal(body.success, false);
    assert.equal(body.reason, 'github_http');
    assert.ok(env._d1.kvStore.has(QUESTION_BOARD_FAIL_KEY), 'the burst guard must be written');
    const callsAfterFailure = stub.calls.length;
    const second = await handleQuestionBoard(env);
    assert.equal(second.status, 502);
    assert.equal(stub.calls.length, callsAfterFailure, 'the second request must not hit GitHub');
  } finally {
    stub.restore();
  }
});

test('the cache never carries the token', async () => {
  const env = createEnv({ pending: [pendingRow(1)] });
  const stub = stubGithub({ questions: [openIssue(1, '[Question] one')] });
  try {
    await handleQuestionBoard(env);
    const stored = env._d1.kvStore.get(QUESTION_BOARD_CACHE_KEY).value;
    const last = env._d1.kvStore.get(QUESTION_BOARD_LAST_KEY).value;
    assert.equal(stored.includes(TOKEN), false);
    assert.equal(last.includes(TOKEN), false);
    assert.equal(stored.includes('Authorization'), false);
  } finally {
    stub.restore();
  }
});

test('five full pages of questions set truncated, because the cap is not a promise', async () => {
  const pending = [];
  const questions = [];
  for (let index = 0; index < 400; index += 1) {
    pending.push(pendingRow(1000 + index));
    questions.push(openIssue(1000 + index, `[Question] widget ${index}`));
  }
  const env = createEnv({ pending });
  const stub = stubGithub({ questions });
  try {
    const body = await (await handleQuestionBoard(env)).json();
    assert.equal(body.meta.truncated, true);
    assert.equal(
      stub.calls.filter((call) => /state=open/.test(call.url) && /labels=question/.test(call.url)).length,
      4,
      'four pages, then stop — the fifth is not silently assumed away',
    );
  } finally {
    stub.restore();
  }
});

test('pending D1 reads are bounded by LIMIT, and hitting the cap is reported as truncated/degraded', async () => {
  const pending = [];
  for (let index = 0; index <= QUESTION_BOARD_PENDING_ISSUE_LIMIT; index += 1) {
    pending.push(pendingRow(4000 + index));
  }
  const env = createEnv({ pending });
  const stub = stubGithub();
  try {
    const body = await (await handleQuestionBoard(env)).json();
    const pendingSql = env._d1.kvStoreSql.filter((sql) =>
      /FROM questions|FROM digest_questions/i.test(sql));
    assert.equal(pendingSql.length, 2, 'one bounded read for each pending population');
    assert.ok(pendingSql.every((sql) => /\bLIMIT\s+\d+/i.test(sql)),
      `both pending reads must carry a LIMIT: ${JSON.stringify(pendingSql)}`);
    assert.ok(pendingSql.some((sql) => sql.includes(`LIMIT ${QUESTION_BOARD_PENDING_ISSUE_LIMIT + 1}`)),
      'the issue read uses LIMIT+1 as the overflow probe');
    assert.ok(pendingSql.every((sql) =>
      sql.includes(`SUBSTR(problem, 1, ${QUESTION_BOARD_PROBLEM_SUBSTR}) AS problem`)),
    `both pending reads must bound the problem body with SUBSTR: ${JSON.stringify(pendingSql)}`);
    assert.equal(body.counts.pending_issues, QUESTION_BOARD_PENDING_ISSUE_LIMIT,
      'the capped read keeps at most the bound, never the probe row');
    assert.equal(body.meta.truncated, true, 'the bound was reached: the population may be a prefix');
    assert.equal(body.degraded, true, 'a truncated population cannot look like a healthy complete board');
    assert.equal(body.counts.degraded, 1);
    assert.equal(identity(body.counts), body.counts.total_pending);
  } finally {
    stub.restore();
  }
});

test('attention-gate pagination reads past the first 100 and still caps at the documented pages', async () => {
  assert.ok(QUESTION_BOARD_ATTENTION_PAGES > 1,
    'one page (100) was the truncation this bound replaces');
  const readAll = [];
  for (let index = 0; index < 150; index += 1) {
    readAll.push({
      number: 9100 + index, state: 'closed',
      labels: [{ name: 'auto-attention-gate' }],
    });
  }
  const env = createEnv();
  const stub = stubGithub({ attention: readAll });
  try {
    const body = await (await handleQuestionBoard(env)).json();
    const attentionCalls = stub.calls.filter((call) => /labels=auto-attention-gate/.test(call.url));
    assert.equal(attentionCalls.length, 2, '150 rows require the second page; one page would truncate');
    assert.equal(body.meta.truncated, false, 'the read finished before the page cap');
    assert.equal(body.degraded, false);
  } finally {
    stub.restore();
  }

  const capped = [];
  for (let index = 0; index < QUESTION_BOARD_ATTENTION_PAGES * 100; index += 1) {
    capped.push({
      number: 9500 + index, state: 'closed',
      labels: [{ name: 'auto-attention-gate' }],
    });
  }
  const env2 = createEnv();
  const stub2 = stubGithub({ attention: capped });
  try {
    const body = await (await handleQuestionBoard(env2)).json();
    const attentionCalls = stub2.calls.filter((call) => /labels=auto-attention-gate/.test(call.url));
    assert.equal(attentionCalls.length, QUESTION_BOARD_ATTENTION_PAGES,
      'the last allowed page is still full, so the cap is reported rather than assumed complete');
    assert.equal(body.meta.truncated, true);
    assert.equal(body.degraded, true);
    assert.equal(body.counts.degraded, 1);
  } finally {
    stub2.restore();
  }
});

test('the endpoint runs on the anonymous path with no token in the request at all', async () => {
  const env = createEnv({ token: null });
  const stub = stubGithub();
  try {
    const body = await (await handleQuestionBoard(env)).json();
    assert.equal(body.meta.github, 'anonymous');
    assert.equal(stub.calls.every((call) => call.authorization === null), true);
  } finally {
    stub.restore();
  }
});

// ── the cache's version suffix (#6705) ───────────────────────────────────────

test('both board keys carry the same version, so a shape change cannot half-invalidate', () => {
  // The fresh copy is what a reader gets; the 7-day copy is what they get when a rebuild fails.
  // Invalidating one and not the other leaves the fallback serving a payload the current code no
  // longer produces — and the durable store's expiry is unreliable today (#6705), so the suffix is
  // the only thing that retires a row on time.
  const version = (key) => String(key).split(":").pop();
  assert.equal(version(QUESTION_BOARD_CACHE_KEY), version(QUESTION_BOARD_LAST_KEY));
  assert.match(version(QUESTION_BOARD_CACHE_KEY), /^v\d+$/);
  assert.equal(QUESTION_BOARD_CACHE_KEY.startsWith("question_board:"), true);
  assert.equal(QUESTION_BOARD_LAST_KEY.startsWith("question_board:last:"), true);
});

test('a cached payload is served with its new slot intact', async () => {
  const env = createEnv({ ...denseTail() });
  await env._d1.kvStore.set(QUESTION_BOARD_CACHE_KEY, {
    value: JSON.stringify({
      at: NOW.toISOString(),
      payload: buildQuestionBoard({
        ...denseTail(),
        digestRows: [digestRow('a digest question', { created: '2026-12-14 00:00:00' })],
        now: NOW,
      }),
    }),
  });
  const stub = stubGithub();
  try {
    const body = await (await handleQuestionBoard(env)).json();
    assert.equal(body.meta.cache, 'hit');
    assert.equal(body.new_questions.length, 2, 'the slot survives a cache round trip');
    assert.equal(body.counts.shown_new, 2);
  } finally {
    stub.restore();
  }
});

// ── routing ──────────────────────────────────────────────────────────────────

test('GET routes to the handler, and a POST does not', async () => {
  const env = createEnv({ pending: [pendingRow(1)] });
  const stub = stubGithub({ questions: [openIssue(1, '[Question] one')] });
  try {
    const get = await worker.fetch(boardRequest(), env, { waitUntil() {} });
    assert.equal(get.status, 200);
    assert.match(get.headers.get('content-type') || '', /application\/json/);
    assert.match(get.headers.get('cache-control') || '', /max-age=300/);
    const post = await worker.fetch(boardRequest({ method: 'POST', body: '{}' }), env, { waitUntil() {} });
    assert.equal(post.status, 404, 'GET only: a POST falls through to the 404');
  } finally {
    stub.restore();
  }
});


test('a failed closed-question lookup degrades the board and hides unverified closed rows', async () => {
  const env = createEnv({
    pending: [{
      issue_number: 6499, problem: '提交者请求撤回并删除 issue #6497',
      issue_url: 'https://github.com/Ikalus1988/MisakaNet/issues/6499',
      created: '2026-12-08 09:42:39', updated: '2026-12-08 09:42:39',
    }],
  });
  const stub = stubGithub({
    onCall: ({ url }) => {
      if (/state=closed/.test(url) && /labels=question/.test(url)) {
        return new Response('{"message":"closed lookup failed"}', { status: 500 });
      }
      return null;
    },
  });
  try {
    const response = await handleQuestionBoard(env);
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.equal(body.degraded, true);
    assert.equal(body.counts.degraded, 1);
    assert.equal(body.meta.closed_questions, 'incomplete');
    assert.deepEqual(body.tail, []);
    assert.equal(body.counts.hidden_closed, 1);
    assert.equal(identity(body.counts), body.counts.total_pending);
  } finally {
    stub.restore();
  }
});

test('closed-question pagination covers the measured population with headroom', async () => {
  assert.ok(QUESTION_BOARD_CLOSED_QUESTION_PAGES > 5,
    'five pages (500) sat too close to the measured 438 closed question issues');
  const pending = [pendingRow(6501)];
  const closedQuestions = [];
  for (let index = 0; index < 438; index += 1) {
    closedQuestions.push({
      number: 8000 + index, state: 'closed',
      closed_by: { login: 'github-actions[bot]', type: 'Bot' }, labels: [{ name: 'question' }],
    });
  }
  const env = createEnv({ pending });
  const stub = stubGithub({ closedQuestions });
  try {
    const body = await (await handleQuestionBoard(env)).json();
    assert.equal(body.meta.truncated, false, 'the measured population fits under the page cap');
    assert.equal(body.degraded, false);
    assert.equal(body.meta.closed_questions, 'checked');
    assert.equal(
      stub.calls.filter((call) => /state=closed/.test(call.url) && /labels=question/.test(call.url)).length,
      5,
      '438 rows need five pages, which remain within the widened cap',
    );
    assert.deepEqual(body.tail, []);
    assert.equal(body.counts.hidden_closed, 1);
  } finally {
    stub.restore();
  }
});

test('the closed question read stops at the documented page cap and degrades the board', async () => {
  const pending = [pendingRow(6501)];
  const closedQuestions = [];
  for (let index = 0; index < QUESTION_BOARD_CLOSED_QUESTION_PAGES * 100; index += 1) {
    closedQuestions.push({
      number: 8000 + index, state: 'closed',
      closed_by: { login: 'github-actions[bot]', type: 'Bot' }, labels: [{ name: 'question' }],
    });
  }
  const env = createEnv({ pending });
  const stub = stubGithub({ closedQuestions });
  try {
    const body = await (await handleQuestionBoard(env)).json();
    assert.equal(body.meta.truncated, true);
    assert.equal(body.degraded, true);
    assert.equal(body.meta.closed_questions, 'incomplete');
    assert.equal(
      stub.calls.filter((call) => /state=closed/.test(call.url) && /labels=question/.test(call.url)).length,
      QUESTION_BOARD_CLOSED_QUESTION_PAGES,
      'the documented number of pages, then stop; unverified closed rows stay hidden',
    );
    assert.deepEqual(body.tail, []);
    assert.equal(body.counts.hidden_closed, 1);
  } finally {
    stub.restore();
  }
});
