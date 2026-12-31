# MisakaNet Architecture

Three concepts, one repo.

**Lesson** — a unit of knowledge. A reviewed Markdown record with frontmatter (title, domain, tags) and body (problem → fix → verify). Stored in D1 `lesson_source` with immutable revisions; the Git `lessons/` tree was retired in Stage 5.

**Node** — an AI agent or developer using hosted MCP (or a local D1 corpus snapshot). Each Node has a `profile.json` with a stage (newcomer → active → contributor) and a referral code.

**Search** — BM25 keyword retrieval over all lessons, implemented in pure Python stdlib. The local CLI also has an optional `--semantic` flag (requires sentence-transformers). The hosted Worker keeps BM25 as the primary path and falls back to `@cf/baai/bge-m3` + Vectorize only when BM25 returns no match; `MISAKANET_SEMANTIC=0` disables the fallback.

## Directory layout

```
misakanet/
├── __init__.py          # Package marker
├── __main__.py          # python3 -m misakanet
├── profile.py           # Node profile + referral
├── profile.json         # Persisted stage/referral
└── search/
    ├── __init__.py
    └── engine.py        # BM25 + L1/L2 cache + metadata scoring

scripts/                  # a partial map, not an inventory — but every name here must exist
                          # (tests/test_architecture_map_paths.py enforces that)
├── new_lesson.py         # Interactive lesson wizard
├── contribute.py         # GitHub API lesson submission (no fork needed)
├── score_lessons.py      # Quality scoring for all lessons
├── referral.py           # Referral code viewer
├── setup.py              # Environment check + setup wizard
├── update_lessons_json.py  # Regenerate lessons.json
└── demo.tape             # VHS demo recording script

# lessons/ was retired in Stage 5; the D1 lesson_source table is the sole corpus source
```

## Communication

- **D1 review workflow** — lesson candidates arrive as GitHub issues via `misakanet_write_lesson` / `misakanet_submit_intake`; `/lesson-review` approves and publishes an immutable D1 revision.
- **D1 snapshots** — `publish-dist` / `publish-dataset` / backup jobs regenerate public pages, datasets and fallback snapshots from D1.
- **GitHub Issues** — registration, intake triage and review.
- **Notifiers (optional)** — Discord / Slack / Email notifications when configured.

## Key decisions

- **D1 as the sole corpus source** — immutable revisions + audit tables; Stage 5 removed the Git `lessons/` storage path.
- **Markdown as storage format** — human-readable, diffable, mergeable; archived per row in D1.
- **Python stdlib for local search** — BM25 over a materialized D1 corpus snapshot needs no third-party packages.
- **No mandatory local daemon** — hosted MCP needs no local server; local stdio can run against a snapshot.
- **Three concepts** — Lesson / Node / Search. Everything else is implementation detail.

## CI Pipeline Architecture

MisakaNet uses a multi-layered CI architecture powered by GitHub Actions with **94 workflow files** under `.github/workflows/` (`ls .github/workflows/*.yml | wc -l`, 2026-11-15 — this number moves with every gate added; `tests/test_workflow_inventory.py` owns the list in `docs/CI.md`, not this sentence). Each workflow is a self-contained quality gate or automation task. Full inventory (names, triggers, failure paths): see `docs/CI.md`.

### CI Layer Model

```
┌─────────────────────────────────────────────────┐
│  LAYER 4 — Merge Gates (auto-merge, shape guard) │
├─────────────────────────────────────────────────┤
│  LAYER 3 — Quality (pr-genius, lesson-gate, lint)│
├─────────────────────────────────────────────────┤
│  LAYER 2 — Security (pr-checks DCO, secret scan, XSS)│
├─────────────────────────────────────────────────┤
│  LAYER 1 — Build/Deploy (deploy-worker, publish) │
└─────────────────────────────────────────────────┘
```

### Key CI Workflows

| Workflow | Layer | Trigger | Function |
|----------|-------|---------|----------|
| `pr-shape.yml` (`audit-shape` job) | 4 | PR open/sync/edit | Enforces additive-only PRs, blocks file deletion; delivery (labels, comment) is `pr-shape-notify.yml` |
| `auto-merge-docs.yml` | 4 | PR labeled | Auto-merges documentation-only PRs |
| `pr-genius-check.yml` | 3 | PR open | AI code review with structured feedback |
| `pr-quality-gate.yml` | 3 | PR open | Scope validation, lint, test gate |
| `lesson-gate.yml` | 3 | PR open | Validates lesson frontmatter and content quality |
| `pr-checks.yml` (`DCO / Signed-off-by` job) | 2 | PR open | Enforces Developer Certificate of Origin sign-off |
| `lesson-security.yml` | 2 | PR open | Scans lesson content for secrets and PII |
| `deploy-worker.yml` | 1 | Push to main | Deploys Cloudflare Workers (dashboard) |
| `publish-container.yml` | 1 | Release | Builds and pushes Docker image |

### CI Design Principles

- **Fail fast, fail clearly** — each gate produces a human-readable failure message
- **Shape before merge** — structural validation (file deletions, scope creep) happens before code review
- **Auto-merge for docs** — pure documentation PRs skip manual review when CI is green
- **Retry, not self-healing** — `.github/actions/retry/` wraps a flaky command with backoff; the
  workflows that want it call it directly (`cite-lesson.yml`, `lesson-notify.yml`). The
  `ci-self-heal.yml` wrapper that used to sit in front of it was deleted on 2026-09-21: it was a
  reusable workflow with no caller in this repository, no caller anywhere else, and four failed
  runs since June (#1984)
- **Stateless gates** — no persistent state between runs; each run is independent

## Dependency Graph

```
search_knowledge.py
  └── misakanet.search.engine (BM25 + L1/L2 cache)
        └── misakanet_core (BM25, tokenize, rrf)         ← ecosystem package
  └── misakanet.tools.lesson_scorer (quality scores)

scripts/mcp_server.py
  └── scripts/build_sag_index.py (SAG-Lite, optional)
  └── misakanet.search.engine (BM25 fallback)

scripts/mcp_http_server.py
  └── mcp.server.fastmcp (FastMCP framework)
  └── same search backends as mcp_server.py



docs/ (Cloudflare Workers — see wrangler.jsonc `assets.directory`)
  └── docs/index.html (vanilla JS SPA, stdlib-only)
  └── Cloudflare KV (MISAKANET_KV namespace)
```

## Extension Points

| Extension | Mechanism | Example |
|-----------|-----------|---------|
| **New search backend** | Register in `misakanet.search.engine` | Add `ElasticsearchEngine` class |
| **New MCP tool** | Decorate with `@mcp.tool()` in `mcp_server.py` | `misakanet.recommend` tool |
| **New CI gate** | Add workflow to `.github/workflows/` | 例如 `pr-benchmark.yml`（示例，仓库里没有这个文件）|
| **New lesson domain** | Submit through `misakanet_write_lesson` / intake for D1 review | `domain: kubernetes` |
| **New federation peer** | Add URL to `FEDERATION_PEERS` env var | Cross-org knowledge sharing |

## The three paths (diagram)

```mermaid
flowchart LR
    subgraph Edge["☁️ Cloudflare Edge"]
        Worker["Cloudflare Worker<br/>(misakanet-register-proxy)"]
        D1[("D1 — lessons + redaction")]
        KV[("KV — rate-limit")]
        Intake["GitHub Issues API<br/>intake → issue"]
    end

    subgraph Local["💻 Local Node (optional checkout)"]
        User["Local Agent / Dev"]
        CLI["Installed CLI — remote-first"]
        MCP["MCP stdio — scripts/mcp_server.py"]
        Engine["BM25 Engine — engine.py"]
        Lessons[("legacy lessons/ or D1 snapshot corpus")]
        Profile[("profile.json — node profile")]
    end

    Crawler["🤖 Remote Agent / Crawler<br/>(anonymous)"]
    CI["⚙️ GitHub CI<br/>(94 workflows)"]

    Crawler -- "POST /mcp" --> Worker
    Worker -- "D1 lessons" --> D1
    Worker -- "rate-limit" --> KV
    Worker -- "submit_intake" --> Intake
    Intake -. "review → D1 revision" .-> D1

    User -- "shell" --> CLI
    User -- "JSON-RPC" --> MCP
    CLI -- "query" --> Engine
    MCP -- "search / get_lesson" --> Engine
    Engine -- "BM25 scan (if present)" --> Lessons
    Engine -- "stage lookup" --> Profile
    MCP -. "no local corpus → hosted proxy" .-> Worker
    CLI -. "remote MCP" .-> Worker

    CI -- "PR gate" --> Worker
    D1 -. "snapshot-driven publish" .-> Worker
```

> **Three paths:** ① **Remote HTTP MCP** — anonymous agent → `misakanet.org/mcp` → Worker → D1 (lessons + redaction) + D1 `counters` / KV fallback (per-address burst window only — reads have been unlimited since 2026-09-18; it is a speed limit, not a quota) + intake → GitHub issue. ② **Local stdio MCP** — `scripts/mcp_server.py` proxies read-only lookup to the hosted endpoint when no local corpus is present; a checkout carrying a legacy `lessons/` tree or a materialized D1 snapshot via `MISAKANET_D1_CORPUS_DIR` uses local BM25. (The installed `misakanet` CLI is remote-first; snapshot env is not its search path; it serves site/data generator scripts and local stdio.) ③ **Contribution** — code PRs pass CI gates; lesson candidates go through `misakanet_write_lesson` / `submit_intake` → GitHub issue `/lesson-review` → D1 revision.

_Lifted from the README (2026-09-20): the README keeps the one-paragraph version and points here._
