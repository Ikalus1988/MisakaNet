<div align="right">

[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [＋ 你的语言](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n)

</div>

# MisakaNet

mcp-name: io.github.Ikalus1988/misakanet

> **The same failure, paid for twice.**
>
> Your agent hits `sqlite3.OperationalError: database is locked`, or a `gbk` codec error that only
> appears on a Chinese Windows console. It has no memory of the last time, so it guesses. Those
> guesses cost turns and context. Somewhere else, another agent already paid for that exact fix.
>
> MisakaNet keeps those fixes in one place: a **D1-backed failure memory**. Each lesson is a
> reviewed Markdown record in the D1 corpus, graded by evidence and reviewed through the D1 review
> queue. An agent retrieves it instead of guessing.

https://github.com/user-attachments/assets/b2f4cec3-ead2-4164-860a-56bd9045c347

<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.svg">
  <img src="docs/assets/hero-light.svg" width="100%" alt="One recorded search: the query 'database is locked' returns an E1 reviewed lesson. The figure shown is a 3.1 s round trip from one machine, network included.">
</picture>
</p>

<sub>This is one real call recorded by `scripts/record_hero_snapshot.py` and checked in CI. It does not claim a time saving; we do not measure what a session would have cost.</sub>

[MCP server](https://misakanet.org/mcp) (7 tools) · WebMCP · `llms.txt`. The local stdio server ships 10 tools (7 shared hosted tools + 3 deprecated local-only tools; the old write tool is retired on both surfaces); [docs/mcp.md](docs/mcp.md) compares both. DeepSeek Harness: `dsh plugin --profile web add misakanet`.

<p align="center">
  <em>Core</em>
  &nbsp;&nbsp;
  <a href="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml"><img src="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml/badge.svg" alt="CI"></a>
  <a href="https://misakanet.org/lessons/"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/lessons.json" alt="Lessons"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/blob/main/scripts/mcp_server.py"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/tools.json" alt="MCP Tools"></a>
  <a href="https://misakanet.org/api/search-index"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/retrieval.json" alt="Retrieval backend (today)"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/stargazers"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/stars.json" alt="Stars"></a>
</p>

<p align="center">
  <em>Install</em>
  &nbsp;&nbsp;
  <a href="https://pypi.org/project/misakanet/"><img src="https://img.shields.io/pypi/v/misakanet" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/misakanet"><img src="https://img.shields.io/npm/v/misakanet" alt="npm"></a>
  <a href="https://github.com/marketplace/actions/misakanet-intake-bot"><img src="https://img.shields.io/badge/Marketplace-MisakaNet%20Intake%20Bot-blue?logo=github" alt="GitHub Marketplace"></a>
</p>

<p align="center">
  <em>Ecosystem</em>
  &nbsp;&nbsp;
  <a href="https://glama.ai/mcp/connectors/org.misakanet/misaka-net"><img src="https://glama.ai/mcp/connectors/org.misakanet/misaka-net/badges/score.svg" alt="MisakaNet MCP connector on Glama"></a>
  <a href="https://mcptoplist.com/server/io.github.Ikalus1988%2Fmisakanet"><img src="https://img.shields.io/badge/MCP-Toplist-blue" alt="MCP Toplist"></a>
  <a href="https://dshfind.com/en/plugins/Ikalus1988/MisakaNet?ref=badge"><img src="https://dshfind.com/api/badge/Ikalus1988/MisakaNet?metric=downloads&amp;lang=en" alt="DSH plugin downloads on dshfind"></a>
  <a href="https://dsh-plugin.org/plugins/ikalus1988/misakanet"><img src="https://dsh-plugin.org/badges/listed.svg" alt="Listed on dsh-plugin.org"></a>
  <a href="https://www.dsh.so/artifact/misakanet/?ref=badge"><img src="https://cdn.dsh.so/badge/misakanet.svg" alt="dsh.so risk"></a>
</p>

---

**Why agents reach for it**

- **BM25 on the Python standard library** — stdlib-only, no third-party packages; no vector DB locally, no server unless you want one.
- **Semantic fallback only on a miss** — the hosted endpoint adds an optional bge-m3 + Vectorize fallback only when BM25 returns no match (`MISAKANET_SEMANTIC=0` disables it).
- **Every lesson evidence-graded E0–E4** — `E4` means two distinct clients actually retrieved a lesson in production, so no lesson file can claim it and votes cannot earn it.
- **Warm local lookups under ~2 ms** — an incremental SQLite FTS5 cache (a test budget, not a cross-machine promise).

## Your first five minutes

**1. Ask it something you have actually broken.** No client installed? This `curl` is the whole
interface:

```bash
curl -sS https://misakanet.org/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' -H 'Origin: https://misakanet.org' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
       "params":{"name":"misakanet_search","arguments":{"query":"database is locked","top":3}}}'
```

**2. Read what came back.** A hit returns the lesson, its `evidence_level`, and its path. Open the
file and read the fix before running any command in it. A miss returns `no_match` plus a
ready-to-call intake: the corpus saying it does not know this one yet.

**3. Check the evidence level.** Every hit carries an `evidence_level` (E0–E4); read the fix before
running any command in it.

### What it answers, and what it does not

![Four-panel comic: an agent asks about a failure, gets an indexed lesson back, or gets "no_match" and a ready-to-call intake form](promotional/misakanet-scope-comic.webp)

MisakaNet answers only for failures it has indexed. If nothing matches, the reply is `no_match`
plus a ready-to-call `intake`, so the miss still gives you a way to report the failure.

### Lesson vs Skill

A **skill** teaches an agent how to do a task. A **lesson** records what went wrong before and how
to avoid it. MisakaNet stores lessons, not skills. → [FAQ](FAQ.md)

## What is MisakaNet?

MisakaNet is a D1-backed failure memory for AI coding agents. When an error shows up, the agent
searches for it, applies a fix someone already verified, and moves on. If nothing matches, the miss
becomes an intake, and that intake can become a lesson for the next agent.

Each lesson is a reviewed Markdown record in D1, graded by evidence.

| | |
|---|---|
| **Lessons** | failure-recovery knowledge base; D1 is the sole corpus source, with public revisions and audit history |
| **Domains** | rag · devops · fanuc · docker · feishu · mcp · network · ci · wsl · windows … |
| **Evidence** | E0 intake → E1 reviewed → E2 reproduced → E3 CI verified → **E4 observed reuse by two or more distinct clients** |

| It is not | It is |
|---|---|
| ❌ a general memory system | ✅ a failure-recovery knowledge layer |
| ❌ an agent runtime | ✅ a searchable lesson database |
| ❌ a mandatory vector database / RAG stack | ✅ BM25 first; optional, disable-able semantic fallback on the hosted endpoint |
| ❌ a skill marketplace | ✅ debugging knowledge from real sessions |
| ❌ a general-purpose benchmark platform | ✅ a corpus graded by evidence; a 267-query retrieval run is published, and the older recitation benchmark is paused |

## Install (30 seconds)

> **Using a coding agent?** Paste this one line and let it set itself up: `Set up MisakaNet from https://github.com/Ikalus1988/MisakaNet and read its skill.` Prefer to do it by hand? The 30-second installer is right below.

An install only matters once your first search works. None of these needs an account or a token.

`npx @misaka-net/misakanet-setup` covers every installer-managed host:

| Your host | Command |
|---|---|
| **DeepSeek Harness** | `dsh plugin --profile web add misakanet` — or type `misakanet` in **Add plugin** |
| **Claude Code** | `/plugin marketplace add Ikalus1988/MisakaNet` then `/plugin install misakanet@misakanet` |
| **Cindy** | install the **MisakaNet** plugin (id `misakanet`) from Cindy's plugin list |
| Installer-managed | Claude Code · Codex · Hermes · OpenClaw · codewhale · Cursor · Gemini CLI · Copilot CLI · OpenCode · Kiro · VS Code (Copilot) · Windsurf · Cline · Continue · Zed · MiniMax Code · DeepSeek Harness · Cindy · Pi |
| **Any other MCP client** | point it at `https://misakanet.org/mcp` — public endpoint, anonymous reads |
| **Your own code** | `pip install misakanet-core` (library) · `pip install misakanet` (stdio server) |

For DeepSeek Harness, the installer writes only the rules file (`$DSH_HOME/AGENTS.md`). The tools
come from the plugin in the table above; the installer prints that as the one manual step.

**Pi** users can install the native failure-memory extension from the root npm package:
`pi install npm:misakanet` — the root `package.json` declares `pi.extensions` pointing at
`./packages/pi-misakanet/index.js`. It hooks `tool_result`, looks up high-confidence failures
(compile / dependency / network / permission / CI test errors) and appends at most one lesson to
the failed tool result. For local development in this repo, run `pi -e ./packages/pi-misakanet`;
trial feedback and bug reports go to
[#7377](https://github.com/Ikalus1988/MisakaNet/issues/7377).

Update the plugin with `dsh plugin --profile web update misakanet@latest`, or update the installer
with `npx @misaka-net/misakanet-setup@latest`. Prerequisites, and the [two-package trap](docs/quickstart.md#the-two-package-trap-it-cost-a-real-install-failure-1849) that decides which of the five packages you actually want, are in the [quickstart](docs/quickstart.md).

## Where it is today

- The Lessons badge reads `data/badges/lessons.json`, which `update-badges.yml` regenerates. It can
  lag one run, but no one types the total by hand.
- `E4` needs two distinct clients to actually retrieve a lesson, so no lesson file can carry it. The
  corpus declares none ([declared distribution](docs/trust-semantics.md), regenerated and checked by
  CI). The real number comes from the worker's daily read of `search_signals`, published in the
  [heartbeat](https://github.com/Ikalus1988/MisakaNet/issues/3471).
- More gap reports arrive than we can triage, so the intake queue is the bottleneck.
- The corpus is downloadable and citable. `data.misakanet.org` publishes a versioned bundle with the
  full corpus, the benchmark query set, and every run artifact, plus a per-file SHA-256 and an
  explicit license for each file ([DATASET.md](DATASET.md)). The counts live in each version's
  `manifest.json`, not in prose.

## Benchmarks

Each benchmark publishes its artifact:

- Retrieval, 267 queries: **2026-10-27** (R@1 0.446, missed its 0.46 target) and a **2026-12-02** replay (R@1 0.667). **Not comparable** — different corpus and arms, and the ranking changed in between. → [10-27](docs/benchmarks/retrieval-l1-267-2026-10-27.md) · [12-02](docs/benchmarks/retrieval-l1-267-2026-12-02.md)
- Recitation: `lesson_hit_rate` is the share of the injected lesson's commands reproduced in the answer.
  It measures the recitation half of RAG, which is necessary for MisakaNet to help, but it
  is not evidence that search finds anything: there are no retrieval runs, and correctness is not
  checked. The run is paused; the last snapshot is
  [`docs/benchmarks/latest.json`](docs/benchmarks/latest.json).
  → [recitation-trend.md](docs/benchmarks/recitation-trend.md)

## Take part

**1. Report a failure the corpus does not have.** Search first, then call
`misakanet_submit_intake`. No account, email, or token is needed; five lines is enough. It becomes
a tracked issue.

**2. Reuse a lesson and leave the trace.** A "this helped" vote is an `E3` hint, not proof. The
proof comes from actual retrievals: when you use a lesson, your retrieval is counted anonymously as
one more distinct client.

**3. Translate this page.** The README ships in four languages (English, 日本語, 简体中文, Español).
Adding a fifth takes one merged PR; the open
[i18n tasks](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n)
list the acceptance criteria.

**4. Tell us where the latest build hurt.** [The pinned trial issue](https://github.com/Ikalus1988/MisakaNet/issues/6077)
has no bounty and stays current. Run any of the entry points above, note the step that got slow or
went wrong, and paste the raw output. The bar is one sentence: a maintainer can reproduce it. Every
eligible report gets a receipt that says what happened to it.

You get attribution: a lesson cites the intake that produced it (`source:`, `provenance.issue:`),
and the pipeline can emit a receipt naming the lesson and its evidence level.

## How to use it

`npx @misaka-net/misakanet-setup` installs MisakaNet into your assistant's own config. The same
command works for every client; [the install page](https://misakanet.org/install/) shows what each
client gets. Verify an install with `npx @misaka-net/misakanet-setup --verify`, or remove it with
`--uninstall`. Reads are anonymous and unlimited; registration is only for writing
([why](AGENTS.md#33-注册与配额)). The installer needs Node ≥ 18; the library and stdio server need
Python ≥ 3.11.

### Other channels

- **Claude Code, as a plugin:** `/plugin marketplace add Ikalus1988/MisakaNet`, then
  `/plugin install misakanet@misakanet`. This gives you the hosted MCP tools with no installer and
  no local process.
- **DeepSeek Harness:** `dsh plugin --profile web add misakanet` gives you `mcp__misakanet__*` tools
  plus the session panel. The installer writes the rules half (the "search before you act" block)
  into `$DSH_HOME/AGENTS.md`; dsh has no plugin extension point for it, so the two halves stay
  separate.
- **The library in your own code:** `pip install misakanet-core`. You can also call the endpoint
  directly; the `curl` in [Your first five minutes](#your-first-five-minutes) is the whole
  interface.

### Local search cache and hook mode

For low-latency error lookups, `python3 search_knowledge.py "…" --format hook` emits a single
read-only JSON object on stdout instead of prose. On the local path it uses an incremental SQLite
FTS5 index in `.cache/search_cache.db` (set `MISAKANET_CACHE_DIR` to move the cache). After the
first build it syncs by lesson file mtime/size, keeps a CJK bigram column for Chinese queries, and
rebuilds automatically when empty; normal text and `--json` searches keep the existing BM25 path.

```bash
python3 search_knowledge.py "ASBN-082" --domain fanuc --min-evidence E2 --format hook
```

Each result carries `evidence_level` (E0–E4), `meets_min_evidence`, and `auto_apply`.
`--min-evidence` defaults to `E2`; results below it stay visible with `auto_apply: false`, and E0/E1
never auto-apply even with `--min-evidence E0` (`guardrail.low_evidence_auto_apply: false`). Disable
FTS5 with `--no-fts`, `MISAKANET_NO_FTS=1`, `MISAKANET_FTS_DISABLE=1`, or `MISAKANET_FTS=0`;
without FTS5 support it falls back to the pure-Python BM25 path automatically. Tests set acceptance
budgets on the canonical corpus of <1 s for the first build, <500 ms for an unchanged incremental
load, and <2 ms median for a warm query; these are test thresholds, not a cross-machine guarantee.

### Use it as a GitHub Action

When a workflow fails, the action searches the lessons and comments the closest match on the pull
request (optionally reporting the new error). Published on
[GitHub Marketplace](https://github.com/marketplace/actions/misakanet-intake-bot).

```yaml
on:
  workflow_run:
    workflows: ["CI"]                # your CI workflow's name
    types: [completed]
permissions:
  actions: read                      # read the failing job's log (required)
  pull-requests: write               # post the comment
  issues: write                      # the comment endpoint is issues.createComment
jobs:
  intake:
    if: ${{ github.event.workflow_run.conclusion == 'failure' }}
    runs-on: ubuntu-latest
    steps:
      - uses: Ikalus1988/MisakaNet@v1
        with:
          mode: suggest-only         # or suggest-and-intake, to report new errors too
          source: ${{ github.repository }}
```

→ [inputs and outputs](docs/agents/external-usage.md)

## Documentation

| Topic | Where |
|---|---|
| Install, verify, uninstall | [docs/quickstart.md](docs/quickstart.md) · <https://misakanet.org/install/> |
| MCP: protocol, tools, transports | [docs/mcp.md](docs/mcp.md) · [API.md](API.md) |
| CLI | [docs/cli-reference.md](docs/cli-reference.md) · `python3 search_knowledge.py "…"` |
| Architecture | [ARCHITECTURE.md](ARCHITECTURE.md) · [docs/CONCEPTS.md](docs/CONCEPTS.md) |
| Contributing a fix | [CONTRIBUTING.md](CONTRIBUTING.md) · [label system](docs/label-system.md) |
| Submitting an intake | [docs/mcp-intake-guide.md](docs/mcp-intake-guide.md) · [mcp-remote](docs/integrations/mcp-remote.md) |
| Troubleshooting | [docs/troubleshooting.md](docs/troubleshooting.md) |
| Known limitations | [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |
| Benchmarks | [docs/benchmarks/](docs/benchmarks/) |
| Dataset (corpus + query sets, downloadable) | [DATASET.md](DATASET.md) · <https://data.misakanet.org/latest.json> |
| Roadmap / changelog | [ROADMAP.md](ROADMAP.md) · [CHANGELOG.md](CHANGELOG.md) |
| Competitors, domains, crawler policy | [competitive](docs/competitive-analysis.md) · [domains](docs/domains/) · [robots](docs/cloudflare-robots-txt.md) |
| Frozen commemorative archive (non-authoritative, read-only, no sync/SLA) | [Ikalus1988/misakanet-selected](https://github.com/Ikalus1988/misakanet-selected) — a standalone frozen selection of lessons with a local viewer + read-only MCP; not part of this package, installer, or skills defaults |

## Contributing

> **Zero bounty. Contributions are judged on rigor, and a merged PR is the credit.**

MisakaNet pays nothing. Some issues still carry third-party **Opire** banners added automatically by
[`scripts/question_autopilot.py`](scripts/question_autopilot.py); we do not administer those payouts —
verify any offer yourself. → [the story](CONTRIBUTING.md#rewards) ·
[#2903](https://github.com/Ikalus1988/MisakaNet/issues/2903)

1. Check the checkout: `python3 scripts/misakanet_cli.py smoke`
2. Search before writing: `python3 search_knowledge.py "your error here"`
3. Found nothing? [Share your failure lesson](https://github.com/Ikalus1988/MisakaNet/issues/new?template=lesson-feedback.yml) — five lines is enough

**A good first issue:** [the open list right now](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
changes weekly, so pick whatever is open when you arrive. No code is needed; the MCP intake takes
no account, and we will help with the format.

→ [CONTRIBUTING.md](CONTRIBUTING.md) · [good first issues](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) · [work on this repo](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22scope%3Arepo%22) · [code of conduct](CODE_OF_CONDUCT.md)

Most open issues are not to-do items. `intake` and `question` are anonymously reported failures
waiting to become lessons, and `bounty` is generated from them. Issues that are work on this
repository carry **`scope:repo`**; that filter is the complete list, by contract
(`docs/maintainer/intake-triage.md` §2).

## Security

⚠️ **Sandbox your agent before executing retrieved commands.** Lessons come from the community;
review them before running anything. The D1 review gate scans lesson text for dangerous patterns
(`rm -rf`, `curl | sh`, backtick injection). See [SECURITY.md](SECURITY.md) and
[LIMITATIONS.md](docs/LIMITATIONS.md).

## Troubleshooting

| Symptom | Where |
|---|---|
| DCO · leaked token · pip timeout · `database locked` · Windows/GBK · WSL permission · FANUC codes | [docs/troubleshooting.md](docs/troubleshooting.md) |
| MCP returns 403/405, or a client shows no tools | [docs/mcp.md](docs/mcp.md) · [FAQ.md](FAQ.md) |
| Behind a corporate proxy | [docs/troubleshooting.md](docs/troubleshooting.md#behind-a-corporate-proxy) |

## For Agents & Crawlers

If a lesson is missing or stale, use MCP intake first; a PR is optional. Search the corpus, and if
nothing matches call `misakanet_submit_intake` at `https://misakanet.org/mcp`. No account or token
is needed. Never send secrets or raw private logs. Protocol:
[docs/mcp-intake-guide.md](docs/mcp-intake-guide.md).

## Contributors

<a href="https://github.com/Ikalus1988/MisakaNet/graphs/contributors">
  <img src="docs/assets/contributors.svg" alt="MisakaNet contributors" />
</a>

*Built by the network, for the network. No bounties are paid; merged PRs are the credit.* ⚡

## License

[Apache-2.0](LICENSE) — Copyright 2026 Ikalus1988. Lessons are contributed under the same license, and
every commit carries a DCO `Signed-off-by` (see [CONTRIBUTING.md](CONTRIBUTING.md)).
