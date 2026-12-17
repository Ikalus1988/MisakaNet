# CLI Reference — MisakaNet

## `search_knowledge.py` — Core Search Tool

```bash
python3 search_knowledge.py <query> [options]
```

| Argument | Target | Description | Example |
|----------|--------|-------------|---------|
| `query` | (positional) | Search keywords | `python3 search_knowledge.py "pip install timeout"` |
| `--lessons` | Mode | Switch to lesson search mode (not a path/id filter) | `--lessons` |
| `--ref` | Mode | Switch to reference search mode (not a path/id filter) | `--ref` |
| `--top=<N>` | Pagination | Show top N results (default: 10) | `--top=3` |
| `--titles` | Display | Show titles only | `--titles` |
| `--json` | Display | Emit a JSON array with `title`, `domain`, `tags`, `score`, `path`, and `preview`; each result also carries `freshness` (`{score, tier, badge}`) when the freshness computation succeeds; errors are JSON objects | `"pip timeout" --json \| jq '.[0]'` |
| `--format=hook` | Display | Emit one compact JSON object for hook/error lookup (evidence levels and `auto_apply` guardrails; see below) | `--format hook` |
| `--min-evidence=<level>` | Guardrail | Minimum evidence level for `auto_apply`: `E0`–`E4` (default: `E2`; unknown values fall back to `E2`). Results below it stay visible with `auto_apply: false`; E0/E1 never auto-apply | `--min-evidence E2` |
| `--no-fts` | Search | Disable the local SQLite FTS5 index and use the pure-Python BM25 fallback | `--no-fts` |
| `--broad` | Matching | Broader keyword matching | `--broad` |
| `--suggest` | Mode | List matching titles (≥2 chars) | `--suggest` |
| `--semantic` | Mode | Use sentence-transformers _(optional dep)_ | `--semantic` |
| `--score` | Mode | Lesson quality scoring from telemetry | `--score --top=5` |
| `--telemetry=<path>` | Scoring | Custom telemetry DB path | `--telemetry=/tmp/t.db --score` |
| `--explain` | Search | Show BM25/Meta/Base score breakdown | `--explain` |
| `--verbose` | Search | Alias for `--explain`; JSON output includes `score_breakdown` | `--verbose --json` |
| `--env=<env>` | Filter | Filter by environment tag (wsl2, docker, ...) | `--env=wsl2` |
| `--domain=<d>` | Filter | Filter by domain (devops, rag, ...), case-insensitive; applies in normal and hook modes | `--domain=devops` |
| `--lang=<lang>` | Filter | Filter by language | `--lang=zh` |
| `--heal` | Mode | Diagnose error logs from file/stdin | `--heal error.log` |
| `--harvest --from-file=<f>` | Mode | Parse log for errors → draft lesson | `--harvest --from-file=crash.log` |

**Exit codes:** `0` = results found, `1` = no results or error.

### `freshness` is not the same measure in both tools

Two surfaces in this repository publish a field called `freshness`, and they do not mean the same
thing — one is a **score** and one is an **age**:

| surface | shape | how it is computed | values |
|---|---|---|---|
| this CLI (`--json`) | `{"score": 0-100, "tier": "fresh", "badge": "🟢"}` | `misakanet/freshness.py` — a score that decays daily, with boosts for usage, votes, edits and pins | `fresh` / `stable` / `aging` / `stale` / `outdated` |
| the MCP tool (`misakanet_search`) | `"fresh"` — a plain string | `misakanet/server/handlers/search.py::_freshness` — days since the lesson was updated | `fresh` (<30d) / `recent` (<180d) / `aging` (<365d) / `stale` / `unknown` |

Three of the names are shared and **their boundaries are not**: a lesson updated ten days ago can
be `fresh` by age and `stable` by score. They are two independent implementations of one idea, so
do not compare the two values — and note that the MCP one is a string while this one is an object.
(Hand-off §124.9: unifying them is a product decision, not a documentation fix.)

`--json` keeps standard output machine-readable, so it can be piped directly to
tools such as `jq`:

```bash
python3 search_knowledge.py "database locked" --json --top=3 | jq '.[].path'
```

### Local SQLite FTS5 index and `--format hook`

`--format hook` is a compact local lookup mode for agents and error hooks. It prints one compact
JSON object to stdout (no prose) and never modifies the corpus or contacts the network on the local
path; it may populate/update the derived local index cache below (falling back to an in-memory
cache when that cache directory is not writable):

```bash
python3 search_knowledge.py "ASBN-082" --domain fanuc --min-evidence E2 --format hook
```

On the local path, `--format hook` uses an incremental SQLite FTS5 index stored in
`.cache/search_cache.db` (override the cache directory with `MISAKANET_CACHE_DIR`). The first run
builds the index; later runs sync it by lesson file mtime/size, re-reading only added or changed
files and removing deleted ones. The FTS table stores a CJK bigram column alongside title/body so
Chinese queries match, and it is rebuilt automatically if empty. The same cache database also holds
the existing L2 file cache. Normal text and `--json` searches keep the in-memory BM25 path; the FTS
index is used by `--format hook` and the Python helpers in `misakanet/search/engine.py`
(`build_local_fts_index`, `search_local_fts`, `local_fts_hook_search`).

The payload contains `query`, `domain`, `min_evidence`, `backend`, `count`, `results`,
`auto_apply_allowed`, `evidence_levels`/`evidence_scale`, `guardrail`, and `elapsed_ms`. `backend` is
`local-fts5` on the FTS path and `local-bm25` on the fallback path. Each result carries
`evidence_level` (E0–E4), `evidence_label`, `evidence_how`, `evidence_weight`, `min_evidence`,
`meets_min_evidence`, `auto_apply`, `score`, and `preview` (FTS results also include `fts_score`).
`--min-evidence` defaults to `E2`; results below the requested level stay visible with
`meets_min_evidence: false` and `auto_apply: false`. E0 and E1 are always `auto_apply: false`, even
with `--min-evidence E0`; `guardrail.low_evidence_auto_apply` is always `false` and
`guardrail.note` states the rule.

Rollback to the pure-Python BM25 path with `--no-fts` or environment variables:
`MISAKANET_NO_FTS=1` / `MISAKANET_FTS_DISABLE=1` (any non-empty value other than
`0`/`false`/`no`/`off`) or `MISAKANET_FTS=0`/`false`/`no`/`off`. If SQLite lacks FTS5 support, the
CLI falls back automatically.

Test acceptance budgets on the canonical corpus are <1 s for the first build, <500 ms for an
unchanged incremental load, and <2 ms median for a warm query (cached <0.5 ms). These are test
thresholds, not a guarantee for every filesystem or machine.

## Other CLI Tools

| Command | Description |
|---------|-------------|
| `python3 scripts/new_lesson.py` | Interactive lesson generator |
| `python3 scripts/queue_lesson.py` | Queue a lesson via CLI args |
| `python3 scripts/tombstone_to_draft.py --from-file <f>` | fatal-guard tombstone → draft lesson |
| `python3 scripts/bench_orchestrator.py [--include-drafts]` | Agent benchmark runner (Phase B/C) |
| `python3 scripts/contribute.py --wizard` | 7-step interactive lesson creation wizard |
| `python3 scripts/check_worker_secrets.py` | Scan workers/ for hardcoded secrets |
| `python3 scripts/site_health_check.py [--write] [--strict]` | Public site + Worker health snapshot (read-only probes) |
| `python3 scripts/screen_bounties.py <issue-url|number>... [--json]` | Read-only question-bounty funding/claim/ambiguity screening (GitHub GET or offline `--input`) |
| `python3 search_knowledge.py --score` | Telemetry-based lesson ranking |
| `python3 -m misakanet.tools.dashboard` | Launch telemetry dashboard (stdlib HTTP server) |

## Environment

| Variable | Default | Description |
|----------|---------|-------------|
| `MISAKANET_HOME` | `~/.misakanet` | Data directory (cache, telemetry DB) |
| `MISAKANET_TELEMETRY` | `$MISAKANET_HOME/langchain_telemetry.db` | Telemetry database path |
| `MISAKANET_CACHE_DIR` | `<repo>/.cache` | Cache directory holding `search_cache.db` (L2 file cache + local FTS5 tables) |
| `MISAKANET_NO_FTS` | unset | Non-empty value other than `0`/`false`/`no`/`off` disables local FTS5 |
| `MISAKANET_FTS_DISABLE` | unset | Same as `MISAKANET_NO_FTS` |
| `MISAKANET_FTS` | unset | Set to `0`/`false`/`no`/`off` to disable local FTS5 |

