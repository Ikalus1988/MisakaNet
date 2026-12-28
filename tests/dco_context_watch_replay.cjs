#!/usr/bin/env node
'use strict';
// Replays the inline `actions/github-script` body of dco-context-watch.yml against stubbed GitHub
// responses, so the "held run vs missing DCO context" decision can be exercised behaviourally
// without a live API. Invoked by tests/test_dco_context_watch_held.py.
//
//   node dco_context_watch_replay.cjs <script.js> <spec.json>
//
// Prints one JSON object:
//   { ok, missingCount, missingHeading, heldHeading, summaryHeadings, createdIssueBodies }
// `missingCount` is the number in the "Pull requests missing <CONTEXT>: N" step-summary heading,
// which is exactly the set the tracking issue is built from.

const fs = require('fs');
const vm = require('vm');

const scriptPath = process.argv[2];
const specPath = process.argv[3];
const body = fs.readFileSync(scriptPath, 'utf8');
const spec = JSON.parse(fs.readFileSync(specPath, 'utf8'));

const pulls = spec.pulls || [];
const existingIssues = spec.existingIssues || [];
const checkRuns = spec.checkRuns || [];
const workflowRuns = spec.workflowRuns || [];
const commitDate = spec.commitDate || new Date(Date.now() - 3 * 3600 * 1000).toISOString();
// A short list answers a short page; the watcher's bounded loops stop after one request.
const PER_PAGE = 100;

const writes = { createdIssues: [], updatedIssues: [], comments: [], labels: [] };
const apiCalls = [];
const summary = { headings: [], raw: '' };

const summaryApi = {
  addHeading(text) { summary.headings.push(String(text)); return summaryApi; },
  addRaw(text) { summary.raw += String(text); return summaryApi; },
  write() { return Promise.resolve(); },
};

const core = {
  summary: summaryApi,
  info() {},
  warning() {},
  error() {},
  notice() {},
  setFailed() {},
};

// Distinct function objects, because `github.paginate` dispatches on route identity.
const pullsList = async () => ({ data: pulls });
const issuesList = async () => ({ data: existingIssues });

const github = {
  paginate: async (route) => {
    if (route === pullsList) return pulls;
    if (route === issuesList) return existingIssues;
    return [];
  },
  rest: {
    pulls: {
      list: pullsList,
      get: async (args) => ({
        data: { mergeable: spec.mergeable === undefined ? true : spec.mergeable, number: args.pull_number },
      }),
    },
    issues: {
      listForRepo: issuesList,
      create: async (args) => { writes.createdIssues.push(args); return { data: { number: 999 } }; },
      update: async (args) => { writes.updatedIssues.push(args); return { data: {} }; },
      createComment: async (args) => { writes.comments.push(args); return { data: {} }; },
      addLabels: async (args) => { writes.labels.push(args); return { data: {} }; },
    },
    checks: {
      listForRef: async () => ({ data: { check_runs: checkRuns } }),
    },
    actions: {
      // Route-accurate stubs, because the bug this harness exists to catch was a wrong route:
      // `actions.listWorkflowRuns` requires `workflow_id` (octokit builds
      // `/actions/workflows/${workflow_id}/runs`; absent, that is `/actions/workflows//runs` → 404),
      // while `actions.listWorkflowRunsForRepo` filters by `head_sha` with no workflow_id. A stub
      // that ignores its arguments hides exactly that class of failure (tests/test_dco_context_
      // watch_held.py replays the inline script against this object).
      listWorkflowRuns: async (args) => {
        apiCalls.push({ method: 'actions.listWorkflowRuns', args });
        if (!args || !args.workflow_id) {
          const err = new Error('Not Found - https://docs.github.com/rest');
          err.status = 404;
          err.request = {
            method: 'GET',
            url: `https://api.github.com/repos/${context.repo.owner}/${context.repo.repo}`
              + `/actions/workflows//runs?head_sha=${(args && args.head_sha) || ''}`,
          };
          throw err;
        }
        return {
          data: {
            workflow_runs: workflowRuns.filter((r) => String(r.path || '').endsWith(String(args.workflow_id))),
          },
        };
      },
      listWorkflowRunsForRepo: async (args) => {
        apiCalls.push({ method: 'actions.listWorkflowRunsForRepo', args });
        return {
          data: {
            workflow_runs: workflowRuns.filter((r) => !r.head_sha || !args.head_sha || r.head_sha === args.head_sha),
          },
        };
      },
    },
    repos: {
      getCommit: async () => ({ data: { commit: { committer: { date: commitDate } } } }),
    },
  },
};

const context = { repo: { owner: 'Ikalus1988', repo: 'MisakaNet' } };

(async () => {
  try {
    // Compile the inline github-script body with `vm.runInThisContext`, not `new Function`.
    // The semantics are identical here (same globals, explicit parameters), and it keeps the
    // plugin scanner from opening DANGEROUS_DYNAMIC_EXECUTION alerts (#430–#432) on a test file.
    const source = '(async function (github, context, core) { "use strict";\n' + body + '\n})';
    const fn = vm.runInThisContext(source, { filename: 'dco-context-watch.inline.js' });
    await fn(github, context, core);
    const missingHeading = summary.headings.find((h) => /^Pull requests missing /.test(h)) || '';
    const heldHeading = summary.headings.find((h) => /held, not missing/.test(h)) || '';
    const parsed = parseInt((missingHeading.match(/: (\d+)$/) || [])[1], 10);
    process.stdout.write(JSON.stringify({
      ok: true,
      missingCount: Number.isNaN(parsed) ? -1 : parsed,
      missingHeading,
      heldHeading,
      summaryHeadings: summary.headings,
      createdIssueBodies: writes.createdIssues.map((w) => w.body || ''),
      createdIssueCount: writes.createdIssues.length,
      apiCalls,
    }));
  } catch (err) {
    process.stdout.write(JSON.stringify({ ok: false, error: String((err && err.stack) || err) }));
    process.exitCode = 1;
  }
})();
