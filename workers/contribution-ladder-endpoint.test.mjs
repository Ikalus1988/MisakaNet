// GET /api/leaderboard/ladder — the sidebar's contribution ladder, driven through the real worker.
//
// The endpoint's only job is to turn `contributions` rows into a ranked board without inventing
// anything: the score comes from `lib/contribution-ladder.js`, automation identities never rank,
// and the response says out loud that lesson attribution does not exist yet (`coverage`) rather
// than printing a zero that reads as "nobody used anything".
//
// Run: node --test workers/contribution-ladder-endpoint.test.mjs
import assert from 'node:assert/strict';
import test from 'node:test';

import worker from './register-proxy-sw.js';

function fakeOps(rows, usedRows = [], authorCount = 0) {
  const statements = [];
  return {
    _statements: statements,
    prepare(sql) {
      const stmt = {
        _bound: [],
        bind(...args) { stmt._bound = args; return stmt; },
        async all() {
          statements.push({ sql, bound: stmt._bound });
          if (sql.includes('FROM contributions')) return { results: rows };
          // Matches every spelling of the used-read: the OR-join (`JOIN lesson_authors la ON …`), the
          // three-join form (`FROM lesson_authors la JOIN search_signals …`), and the single join driven
          // from the deduped key set (`CROSS JOIN search_signals ss`, 2026-11-25). A stub keyed on one
          // spelling silently stops stubbing the moment the query is rewritten.
          if (sql.includes('lesson_authors la')) return { results: usedRows };
          if (sql.includes('CROSS JOIN search_signals ss')) return { results: usedRows };
          if (sql.includes('COUNT(*) AS n FROM lesson_authors')) return { results: [{ n: authorCount }] };
          return { results: [] };
        },
        async run() { return { success: true }; },
      };
      return stmt;
    },
  };
}

// The ladder cuts by window (`week` by default), so a fixture with a hardcoded date falls out of it as
// time passes. Measured 2026-11-17: `2026-11-10`/`2026-11-11` were inside the week when they were
// written and outside it six days later, so `total` read 1 instead of 2 with no code change — a red
// main for everyone. Fixtures are relative to now for that reason.
const recent = (daysAgo) => new Date(Date.now() - daysAgo * 86400000).toISOString();

function envWith(rows, usedRows = [], authorCount = 0) {
  const ops = fakeOps(rows, usedRows, authorCount);
  return { env: { MISAKANET_OPS_D1: ops }, ops };
}

async function ladder(env, query = '') {
  const res = await worker.fetch(new Request(`https://misakanet.org/api/leaderboard/ladder${query}`), env);
  const body = await res.json();
  return { status: res.status, body };
}

test('an empty table is an empty board, not an error', async () => {
  const { env } = envWith([]);
  const { status, body } = await ladder(env);
  assert.equal(status, 200);
  assert.deepEqual(body.top, []);
  assert.equal(body.me, null);
  assert.equal(body.total, 0);
  assert.equal(body.window, 'week');
  assert.equal(body.coverage.lesson_authors, 0);
});

test('rows are scored by the ladder module and ranked', async () => {
  const { env } = envWith([
    { node_id: 'MisakaA', kind: 'lesson', n: 3, last: recent(1) },
    { node_id: 'MisakaA', kind: 'question', n: 2, last: recent(1) },
    { node_id: 'MisakaB', kind: 'lesson', n: 1, last: recent(2) },
  ]);
  const { body } = await ladder(env);
  assert.equal(body.total, 2);
  assert.equal(body.top[0].node, 'MisakaA');
  // 3 lessons ×1.0 + 2 questions ×0.5 = 4.0
  assert.equal(body.top[0].score, 4);
  assert.equal(body.top[1].score, 1);
  assert.deepEqual(body.top.map((r) => r.rank), [1, 2]);
});

test('the automation identities never reach the board', async () => {
  const { env } = envWith([
    { node_id: 'misakanet-doctor', kind: 'lesson', n: 9, last: recent(1) },
    { node_id: 'github-actions[bot]', kind: 'lesson', n: 9, last: recent(1) },
    { node_id: 'MisakaReal', kind: 'lesson', n: 1, last: recent(1) },
  ]);
  const { body } = await ladder(env);
  assert.deepEqual(body.top.map((r) => r.node), ['MisakaReal']);
  assert.equal(body.total, 1);
});

test('the caller asks for a node and gets that row even outside the top ten', async () => {
  const rows = [{ node_id: 'Mine', kind: 'question', n: 1, last: recent(1) }];
  for (let i = 0; i < 12; i++) {
    rows.push({ node_id: `Big${String(i).padStart(2, '0')}`, kind: 'lesson', n: 10, last: recent(1) });
  }
  const { env } = envWith(rows);
  const { body } = await ladder(env, '?node=Mine');
  assert.equal(body.me.node, 'Mine');
  assert.equal(body.me.rank, 13);
  assert.equal(body.top.length, 10);
  assert.ok(!body.top.some((r) => r.node === 'Mine'));
});

test('the window is cut in SQL, and all-time binds no cut', async () => {
  const { env, ops } = envWith([]);
  await ladder(env, '?window=week');
  const weekly = ops._statements.find((s) => s.sql.includes('FROM contributions'));
  assert.ok(weekly.sql.includes('created_at >='));
  assert.equal(weekly.bound.length, 1);
  // SQLite writes `created_at` as "YYYY-MM-DD HH:MM:SS"; binding the ISO form compared space < "T"
  // on the boundary day and silently dropped that day's rows from the window.
  assert.match(weekly.bound[0], /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/);

  const all = envWith([]);
  await ladder(all.env, '?window=all');
  const allTime = all.ops._statements.find((s) => s.sql.includes('FROM contributions'));
  assert.ok(!allTime.sql.includes('created_at >='));
  assert.equal(allTime.bound.length, 0);
});

test('an unknown window falls back to a week rather than failing', async () => {
  const { env } = envWith([]);
  const { status, body } = await ladder(env, '?window=decade');
  assert.equal(status, 200);
  assert.equal(body.window, 'week');
});

test('a broken store answers 503 without echoing the D1 error', async () => {
  // CodeQL js/stack-trace-exposure #258: the D1 message names tables and SQL, so it goes to Workers
  // Logs and the caller gets a stable code. The first version of this handler returned `detail`.
  const d1 = {
    prepare() {
      return {
        bind() { return this; },
        async all() { throw new Error("D1_ERROR: no such table: contributions (SQL: SELECT node_id...)"); },
        async run() { throw new Error("D1_ERROR: no such table: contributions"); },
      };
    },
  };
  const res = await worker.fetch(new Request("https://misakanet.org/api/leaderboard/ladder"), { MISAKANET_OPS_D1: d1 });
  const body = await res.json();
  assert.equal(res.status, 503);
  assert.equal(body.code, "storage_unavailable");
  assert.equal(body.detail, undefined);
  assert.ok(!JSON.stringify(body).includes("no such table"), "the D1 message must not reach the caller");
});

test('a GitHub handle is the display name, and the pseudonym stays on the row', async () => {
  // The agreed design: two identity methods on one board — a GitHub name when the contributor has
  // one, the node pseudonym otherwise. The node id is never dropped: it is what `?node=` matches.
  const { env } = envWith([
    { node_id: "gh:octocat", kind: "lesson", login: "octocat", n: 2, last: recent(1) },
    { node_id: "MisakaY", kind: "question", login: null, n: 1, last: recent(1) },
  ]);
  const { body } = await ladder(env);
  const github = body.top.find((row) => row.node === "gh:octocat");
  const pseudonym = body.top.find((row) => row.node === "MisakaY");
  assert.equal(github.login, "octocat");
  assert.equal(github.name, "octocat");
  assert.equal(github.identity, "both");
  assert.equal(pseudonym.login, "");
  assert.equal(pseudonym.name, "MisakaY");
  assert.equal(pseudonym.identity, "node");
});

test('a handle on a pseudonym row is not a verified identity', async () => {
  // Observed on the live board 2026-11-14: `Misaka38084` rendered as `GH claude-code`, because the
  // intake's `contributor` argument (documented as "GitHub username, agent name, or email") was
  // written straight into `contributions.login`. Only the sweep's `gh:<login>` rows are verified —
  // it writes the `user.login` of a merged lesson PR — so a login elsewhere must not badge a row.
  const { env } = envWith([
    { node_id: "Misaka38084", kind: "question", login: "claude-code", n: 3, last: recent(1) },
  ]);
  const { body } = await ladder(env);
  const row = body.top.find((entry) => entry.node === "Misaka38084");
  assert.equal(row.login, "");
  assert.equal(row.name, "Misaka38084");
  assert.equal(row.identity, "node");
});

test('used counts retrievals of lessons whose author is known', async () => {
  // `search_signals.top_id` is the lesson path; `lesson_authors` maps that path to the PR author.
  // Without the join, `used` is 0 and the 0.2 weight never applies — which is what the board showed
  // before attribution landed.
  const ops = fakeOps(
    [{ node_id: "gh:octocat", kind: "lesson", login: "octocat", n: 1, last: recent(1) }],
    [{ node_id: "gh:octocat", n: 5, last: recent(1) }],
  );
  const res = await worker.fetch(new Request("https://misakanet.org/api/leaderboard/ladder?window=week"), { MISAKANET_OPS_D1: ops });
  const body = await res.json();
  assert.equal(body.top[0].used, 5);
  assert.equal(body.top[0].score, 2); // 1 lesson (1.0) + 5 retrievals (0.2 each)
  assert.equal(body.coverage.used_source, "lesson_authors + search_signals");
});

test('coverage reports how many lessons have a recorded author', async () => {
  // The field was hardcoded to 0 while the table held 424 rows — the same false zero the join had,
  // and the panel printed it as fact (2026-11-14). The count is now read, and `null` (not 0) says
  // "could not read it", which the panel renders as a different sentence.
  const { env } = envWith(
    [{ node_id: "gh:octocat", kind: "lesson", login: "octocat", n: 1, last: recent(1) }],
    [],
    424,
  );
  const { body } = await ladder(env);
  assert.equal(body.coverage.lesson_authors, 424);
});

test('an unreadable author count is null, not zero', async () => {
  const d1 = {
    prepare(sql) {
      return {
        bind() { return this; },
        async all() {
          if (sql.includes('FROM contributions')) return { results: [] };
          // Matches both spellings of the used-read: the OR-join (`JOIN lesson_authors la ON …`) and the
          // three-join form (`FROM lesson_authors la JOIN search_signals …`). A stub keyed on one
          // spelling silently stops stubbing the moment the query is rewritten.
          if (sql.includes('lesson_authors la')) return { results: [] };
          throw new Error('D1_ERROR: no such table: lesson_authors');
        },
        async run() { return { success: true }; },
      };
    },
  };
  const res = await worker.fetch(new Request("https://misakanet.org/api/leaderboard/ladder"), { MISAKANET_OPS_D1: d1 });
  const body = await res.json();
  assert.equal(body.coverage.lesson_authors, null);
  assert.equal(body.coverage.used_source, "unavailable");
});

// ── shared cache (edge + durable) ────────────────────────────────────────────
//
// The ladder had no Cache-Control and no shared entry (measured live 2026-12-18: 1.8 s on every
// request, 1,364 504s in the 2026-12-11..18 window). Its D1 reads are the same for every caller
// within a window, but the caller's `me` row depends on `?node=`, so both the edge entry and the
// durable key must separate window and node or one caller's row/window answers another's.

function withFakeEdgeCache(run) {
  const store = new Map();
  const before = Object.getOwnPropertyDescriptor(globalThis, "caches");
  globalThis.caches = {
    default: {
      async match(key) {
        const hit = store.get(key.url);
        return hit ? hit.clone() : undefined;
      },
      async put(key, response) {
        store.set(key.url, response.clone());
      },
    },
  };
  return Promise.resolve().then(() => run(store)).finally(() => {
    if (before) Object.defineProperty(globalThis, "caches", before);
    else delete globalThis.caches;
  });
}

function durableOps(rows) {
  const store = new Map();
  const state = { sql: [], failLadder: false };
  const d1 = {
    prepare(sql) {
      const flat = String(sql).replace(/\s+/g, " ").trim();
      const stmt = {
        _bound: [],
        bind(...args) { stmt._bound = args; return stmt; },
        async all() {
          if (state.failLadder && /FROM contributions/.test(flat)) {
            throw new Error("D1_ERROR: unavailable");
          }
          state.sql.push(flat);
          if (/FROM kv_store/.test(flat)) {
            const value = store.get(String(stmt._bound[0]));
            return { results: value === undefined ? [] : [{ value }] };
          }
          if (/FROM contributions/.test(flat)) return { results: rows };
          if (/COUNT\(\*\) AS n FROM lesson_authors/.test(flat)) return { results: [{ n: 0 }] };
          if (/FROM lesson_authors|CROSS JOIN search_signals/.test(flat)) return { results: [] };
          return { results: [] };
        },
        async run() {
          if (/INSERT INTO kv_store/.test(flat)) {
            store.set(String(stmt._bound[0]), String(stmt._bound[1]));
          }
          return { success: true };
        },
      };
      return stmt;
    },
  };
  return { d1, state, store };
}

test("the ladder answers with a public cache header and a repeat hits the edge cache", async () => {
  await withFakeEdgeCache(async () => {
    const { env, ops } = envWith([
      { node_id: "MisakaA", kind: "lesson", n: 2, last: recent(1) },
    ]);
    const req = () => new Request("https://misakanet.org/api/leaderboard/ladder?window=week");
    const first = await worker.fetch(req(), env);
    assert.equal(first.status, 200);
    const cc = first.headers.get("cache-control") || "";
    assert.match(cc, /\bpublic\b/);
    assert.match(cc, /s-maxage=300/);
    const afterFirst = ops._statements.length;
    assert.ok(afterFirst > 0, "the first request has to reach D1");
    const second = await worker.fetch(req(), env);
    assert.equal(second.status, 200);
    assert.equal(ops._statements.length, afterFirst, "the edge hit still queried D1");
    assert.deepEqual(await second.json(), await first.json());
  });
});

test("the edge ladder cache separates windows and requested nodes", async () => {
  await withFakeEdgeCache(async (store) => {
    const { env, ops } = envWith([
      { node_id: "MisakaA", kind: "lesson", n: 2, last: recent(1) },
      { node_id: "MisakaB", kind: "question", n: 1, last: recent(1) },
    ]);
    const get = (query) => worker.fetch(
      new Request(`https://misakanet.org/api/leaderboard/ladder${query}`), env);

    const a = await get("?window=week&node=MisakaA");
    assert.equal((await a.json()).me.node, "MisakaA");
    const afterA = ops._statements.length;

    const b = await get("?window=week&node=MisakaB");
    assert.ok(ops._statements.length > afterA, "node B was answered from node A's edge entry");
    assert.equal((await b.json()).me.node, "MisakaB");
    const afterB = ops._statements.length;

    const month = await get("?window=month&node=MisakaA");
    assert.ok(ops._statements.length > afterB, "month was answered from the week edge entry");
    const monthBody = await month.json();
    assert.equal(monthBody.window, "month");
    assert.equal(monthBody.me.node, "MisakaA");
    const afterMonth = ops._statements.length;

    const again = await get("?window=week&node=MisakaA");
    assert.equal(ops._statements.length, afterMonth, "a repeat window/node missed the edge cache");
    assert.equal((await again.json()).me.node, "MisakaA");
    assert.equal(store.size, 3, "each window/node pair should have its own edge key");
  });
});

test("the durable ladder cache avoids recomputation and is keyed by window and node", async () => {
  const rows = [
    { node_id: "MisakaA", kind: "lesson", n: 2, last: recent(1) },
    { node_id: "MisakaB", kind: "question", n: 1, last: recent(1) },
  ];
  const { d1, state } = durableOps(rows);
  const env = { MISAKANET_D1: d1, MISAKANET_OPS_D1: d1 };
  const ladderSql = () => state.sql.filter((sql) =>
    /FROM contributions|FROM lesson_authors|CROSS JOIN search_signals/.test(sql)).length;
  const get = (query) => worker.fetch(
    new Request(`https://misakanet.org/api/leaderboard/ladder${query}`), env);

  const first = await get("?window=week&node=MisakaA");
  assert.equal(first.status, 200);
  const firstBody = await first.json();
  assert.equal(firstBody.me.node, "MisakaA");
  const afterFirst = ladderSql();
  assert.ok(afterFirst > 0, "the first request has to reach the ladder queries");

  const second = await get("?window=week&node=MisakaA");
  assert.equal(second.status, 200);
  assert.equal(ladderSql(), afterFirst, "the durable hit still ran ladder SQL");
  assert.deepEqual(await second.json(), firstBody);

  const b = await get("?window=week&node=MisakaB");
  assert.equal((await b.json()).me.node, "MisakaB");
  assert.ok(ladderSql() > afterFirst, "node B was answered from node A's durable entry");
  const afterB = ladderSql();

  const month = await get("?window=month&node=MisakaA");
  assert.equal((await month.json()).window, "month");
  assert.ok(ladderSql() > afterB, "month was answered from the week durable entry");
});

test("a failed ladder read is not cached", async () => {
  const { d1, state, store } = durableOps([]);
  state.failLadder = true;
  const env = { MISAKANET_D1: d1, MISAKANET_OPS_D1: d1 };
  const req = () => new Request("https://misakanet.org/api/leaderboard/ladder?window=week");

  const first = await worker.fetch(req(), env);
  assert.equal(first.status, 503);
  assert.equal((await first.json()).code, "storage_unavailable");
  assert.ok(![...store.keys()].some((key) => key.includes("leaderboard-ladder")),
    "the failure was written to the durable cache");

  state.failLadder = false;
  const second = await worker.fetch(req(), env);
  assert.equal(second.status, 200);
});
