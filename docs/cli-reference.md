# CLI Reference — MisakaNet

## Installed package CLI (`pip install misakanet`)

An installed wheel has no `lessons/` corpus, so the package CLI is remote-first: it calls the
hosted MCP endpoint (`https://misakanet.org/mcp`, override with `--endpoint` or
`MISAKANET_ENDPOINT`). No repository checkout is needed.

### `misakanet "<error text>"` — search

```bash
misakanet "database is locked"
misakanet --domain python --detail summary --kind lessons --top 10 "no such table"
misakanet --json --timeout 15 "ECONNREFUSED"
```

| Argument | Description |
|----------|-------------|
| `query` | (positional) distinctive fragment of the error text |
| `--top N` | Number of lessons to return, integer `1`–`40` (default `5`) |
| `--domain D` | Filter by lesson domain, a single token with no whitespace (e.g. `python`, `devops`) |
| `--detail {compact,summary,full}` | Result detail level (default: endpoint default, `compact`) |
| `--kind {all,lessons,evidence,related}` | Filter results by kind |
| `--json` | Print the full endpoint payload as JSON (`results`, `detail`, `kind`, `query`, ...) |
| `--token TOKEN` | Bearer token, sent in the `Authorization` header only (default `$MISAKANET_TOKEN`) |
| `--client-id ID` | Stable client pseudonym as an argument (default `$MISAKANET_CLIENT_ID`) |
| `--endpoint URL` | Override the endpoint (default `$MISAKANET_ENDPOINT` or `https://misakanet.org/mcp`) |
| `--timeout SECONDS` | Request timeout, `1`–`120` seconds (default `30`) |

Human output prints each hit as `1. Title [score]` followed by its `path`. With
`--detail summary` or `--detail full`, each hit also shows whichever of `domain=`, `tags=`,
`problem:` and `fix:` the endpoint returned (the lesson body is not dumped; use `get`).

### `misakanet get <id|path>` — read a lesson's full text

```bash
misakanet get some-lesson-id
misakanet get lessons/core/x.md --json
misakanet get --path lessons/core/x.md
misakanet get --id some-lesson-id
```

| Argument | Description |
|----------|-------------|
| `reference` | (positional) lesson id or path. Starting with `lessons/`, containing `/`, or ending in `.md` is sent as `path`; anything else is sent as `id` |
| `--id ID` | Force the request to send `id` (mutually exclusive with `--path` and a positional reference) |
| `--path PATH` | Force the request to send `path` (mutually exclusive with `--id` and a positional reference) |
| `--json` | Print the full endpoint payload as JSON (`path`, `content`, truncation fields, ...) |
| `--token`, `--client-id`, `--endpoint`, `--timeout` | Same meaning and defaults as above |

Human output prints the lesson path (when present), a blank line, and the raw content. If the
endpoint reports `truncated: true`, a notice containing the returned/total character counts and
`full_content_url` is written to stderr; stdout keeps the content and the exit code stays `0`.
The CLI does not follow `full_content_url` automatically.

`get` is a reserved subcommand (like `tombstone` and `heal`). To search for that literal word, use
`misakanet -- get` or a longer query.

### `misakanet heal <log|->` — diagnose an error log

```bash
misakanet heal error.log
misakanet heal error.log --json
misakanet heal - --json < error.log
misakanet heal error.log --top 5 --domain python
```

Reads the log tail (at most 5 MB / 200 lines), extracts error signatures with the same extractor
the source-tree `--heal` mode uses, and searches hosted lessons once per signature. Only the
extracted signatures are sent to the endpoint — the raw log body is never forwarded. A
credential-shaped signature is skipped before any network call and is shown only in redacted form.

| Argument | Description |
|----------|-------------|
| `log` | (positional) path to the error log, or `-` to read from stdin |
| `--json` | Print a pure JSON report (no human banner/progress on stdout) |
| `--top N` | Lessons to keep per signature, integer `1`–`10` (default `3`) |
| `--domain D` | Filter by lesson domain, a single token with no whitespace (e.g. `python`, `devops`) |
| `--token`, `--client-id`, `--endpoint`, `--timeout` | Same meaning and defaults as above (endpoint must be HTTP(S) with a hostname) |

Each signature is searched with `detail=summary`, `kind=lessons` and the chosen `top`/`domain`.
Up to 8 signatures are checked per run (each is a serial remote request); the report carries
`signature_count` (checked), `signatures_total` (extracted), and `truncated` so a larger log is
never silently cut. `--json` fields:

| Field | Meaning |
|-------|---------|
| `signature_count` | Signatures checked in this run (≤ 8) |
| `signatures_total`, `truncated` | Total valid signatures extracted; whether more than 8 were found |
| `matched_count`, `uncovered_count`, `credential_skipped_count` | Outcome tallies |
| `backend` | Always `"hosted"` |
| `results[]` | Per signature: `signature`, `status` (`matched` / `uncovered` / `skipped_credential`), `lessons[]` (`id`, `title`, `path`, `score`) |

On error with `--json`, stdout holds one JSON object `{"error": ..., "code": ...}` and stderr has
the readable `misakanet heal: ...` line; human mode prints the error to stderr. No traceback is
printed and endpoint failures never fabricate matched/uncovered results. In `--json` mode a
credential-shaped signature is redacted, never echoed verbatim.

Exit codes: `0` = diagnosis completed (even when some signatures are `uncovered` or all were
credential-skipped); `1` = no valid error signature could be extracted; `2` = invalid arguments,
log missing/empty/unreadable, or endpoint/transport/structured error.

The source-tree `python3 search_knowledge.py --heal error.log` (local BM25 coverage report and
opt-in `--write` fixtures) remains available in a checkout; `misakanet heal` does not write
fixtures or touch the repository.

### Exit codes

| Code | Meaning |
|------|---------|
| `0` | Results found / lesson fetched / `heal` completed, or `--help` |
| `1` | Search returned no match; `get` got `lesson_not_found`; `heal` extracted no valid signature |
| `2` | Invalid arguments (validated before any network call), structured endpoint error, or unreachable endpoint / transport failure |

All errors are printed to stderr without a traceback; `--json` output on stdout stays valid JSON.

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
| `python3 scripts/benchmarks/bench_orchestrator.py [--include-drafts]` | Agent benchmark runner (Phase B/C) |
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

