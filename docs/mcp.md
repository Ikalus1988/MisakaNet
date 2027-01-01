# MisakaNet MCP Server

MisakaNet exposes its lesson knowledge base via the [Model Context Protocol](https://modelcontextprotocol.io/), enabling AI assistants to search and retrieve engineering lessons in real time.

## Quick Start

### 1. Prerequisites

```bash
cd MisakaNet
# Homebrew/Debian/Fedora Python refuse a system-wide install (PEP 668), so this
# creates a virtualenv first. Harmless everywhere else.
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
```

### 2. Test the server

```bash
# Start the MCP server (stdio transport)
python3 scripts/mcp_server.py
```

### 3. Connect from Claude Code

Add to `~/.claude.json` (user/local scope) or `.mcp.json` at the project root (project scope, committable):

```json
{
  "mcpServers": {
    "misakanet": {
      "command": "python3",
      "args": ["/path/to/MisakaNet/scripts/mcp_server.py"]
    }
  }
}
```

> **不是 `settings.json`。** Claude Code 从 `~/.claude.json`（local/user scope）和项目根的
> `.mcp.json`（project scope）读 MCP servers；`~/.claude/settings.json` 放的是 hooks、
> `permissions`、env。这一页此前写错成 `settings.json`（安装器 `npx @misaka-net/misakanet-setup`
> 写的是 `~/.claude.json`，两边对不上）；把 `mcpServers` 放错文件的症状是 `/mcp` 里什么都看不到。
> 官方 scope 表：<https://docs.claude.com/en/docs/claude-code/mcp>
>
> 更省事的路径：整仓都不用 clone —— `claude mcp add --transport http misakanet https://misakanet.org/mcp`
> 直接接远端端点（托管工具集，读不限次数免注册）。

### 4. Connect from Cursor

Create `.cursor/mcp.json` in your project root:

```json
{
  "mcpServers": {
    "misakanet": {
      "command": "python3",
      "args": ["/path/to/MisakaNet/scripts/mcp_server.py"],
      "env": {}
    }
  }
}
```

### 5. Connect from Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS):

```json
{
  "mcpServers": {
    "misakanet": {
      "command": "python3",
      "args": ["/path/to/MisakaNet/scripts/mcp_server.py"]
    }
  }
}
```

## Which surface?

This page documents the **local stdio** server, because that is what the install steps above configure.
It is **not the same surface** as the hosted endpoint that most agents are pointed at by the README and
`AGENTS.md`, and the difference is the thing a reader gets wrong:

| surface | how you reach it | tools | resources | prompts |
|---|---|---|---|---|
| **local stdio** — what this page installs | `python3 scripts/mcp_server.py` | 10: `misakanet_search`, `misakanet_get_lesson`, `misakanet_submit_usage`, `misakanet_submit_intake`, `misakanet_preflight`, `misakanet_usage_status`, `misakanet_register`, `misakanet_memory_context`, `misakanet_me_events`, `misakanet_me_inbox` | 7 (below) | 3 (below) |
| local HTTP (optional) | `python3 scripts/mcp_http_server.py` | 6: `misakanet_search`, `misakanet_get_lesson`, `misakanet_submit_intake`, `misakanet_submit_usage`, `misakanet_usage_status`, `misakanet_register` | 3 | 2 |
| **hosted** — what agents usually call | `https://misakanet.org/mcp` | 7: the stdio set **minus** the three local-only tools `misakanet_submit_usage`, `misakanet_usage_status`, `misakanet_memory_context` | **none** | **none** |

The stdio server is a **thin proxy** to the hosted endpoint over the same MCP protocol (override the
target with `MISAKANET_ENDPOINT`, default `https://misakanet.org/mcp`). It keeps no local corpus,
SAG/BM25 index, contribution queue, usage meter or credential store: `misakanet_search`,
`misakanet_get_lesson` and `misakanet_preflight` forward to the hosted tools, and a failed call
returns a structured `{error, code: "hosted_endpoint_unavailable"}` response rather than an empty
result or a false `no_match` / `not found`. Set `MISAKANET_SERVER_LOCAL_ONLY=1` to disable the
hosted endpoint: every proxy then returns `{error, code: "local_only"}` and performs no network call.

`misakanet_submit_intake` is remote-only and reports `outcome: accepted | rejected | unknown`
(`unknown` means the request may or may not have reached MisakaNet; re-send the same problem text —
hosted dedup is idempotent). There is no local queue fallback. The old structured write tool
(`write_lesson`) is **retired on both surfaces**: stdio returns `code: "tool_retired"`
pointing at `misakanet_submit_intake`; the hosted endpoint no longer lists it and answers
`Tool not found` (`-32601`). Use anonymous structured `misakanet_submit_intake` instead.
`misakanet_register` proxies the hosted registration (returning the hosted token; nothing is written
locally), and `misakanet_me_inbox` proxies the hosted inbox with no local shortcut.

**The hosted endpoint exposes tools only.** It handles `tools/list` and `tools/call` and nothing else
(measured 2026-09-25), so an MCP client that calls `resources/list` or `prompts/list` against
`misakanet.org/mcp` gets an error rather than the tables below. `misaka://…` URIs and prompts are a
**local-only** feature; the hosted surface's tool set is the seven names above.

Since **2026-09-30** (owner decision D4=A, issue #2000) the local stdio server proxies
`misakanet_me_events` as well; the local-only tools are the three kept for this minor and marked
deprecated in their descriptions — `misakanet_submit_usage`, `misakanet_usage_status`,
`misakanet_memory_context`. The old structured write tool is retired on both surfaces; structured
submissions go through anonymous `misakanet_submit_intake`.
`.codex-plugin/plugin.json` declares both sets, and `tests/test_mcp_capability_parity.py` checks them
against this server and the worker.

`misakanet_me_inbox` is a pure proxy: intake status lives in the worker's D1/KV stores, and the
hosted tool answers on both surfaces. Before 2026-11-03 the stdio handler called a `/api/inbox` route
that does not exist and answered `not_found` for every hosted lookup (#3577).

The three sets are pinned against their sources by `tests/test_mcp_doc_surface.py`, so a tool added
without a line here fails the suite rather than leaving a reader with a wrong map.

## Tool naming

The ten local stdio tool names predate a single convention, and they are a **public protocol surface** —
clients, agent prompts, the plugin bundles, the installer, the MCP Registry entry and the two
surfaces' parity gate all name them. Renaming them is a v2-protocol decision, not a cleanup, so the
names are **frozen** (#4409, option b):

- **New tools follow the convention**: reads are `misakanet_get_<noun>` / `misakanet_search_<noun>`
  (node-scoped reads: `misakanet_get_my_<noun>`), writes are `misakanet_write_<noun>` /
  `misakanet_submit_<noun>`.
- **The names below are frozen as-is** — they are the deviation, kept deliberately, not a pattern:

  ```
  misakanet_search        misakanet_register      misakanet_preflight
  misakanet_usage_status  misakanet_memory_context
  misakanet_me_events     misakanet_me_inbox
  ```

- `misakanet_get_lesson`, `misakanet_submit_intake` and `misakanet_submit_usage` already fit
  the convention.
- A future tool whose name deviates must be added to the list above **and** to the frozen set in
  `tests/test_tool_naming_convention.py`; the gate fails on an undeclared deviation.

## Available Tools

The three below are the ones with parameters people ask about; the full set is in the table above
(which also says which surface has which).


| Tool | Description | Parameters |
|------|-------------|------------|
| `misakanet_search` | Search lessons by query | `query` (required), `domain?`, `top?` (default 5) |
| `misakanet_get_lesson` | Get a specific lesson | `path` or `id` (required) |
| `misakanet_submit_usage` | Report lesson usage — outcome feeds live reuse signals (solved → helpful vote; partial/not-helpful → feedback) | `lesson_id` (required), `tool?`, `outcome?` |

Reading and searching need no node. Registration raises the per-address burst limit; structured
write submissions use the anonymous `misakanet_submit_intake` (the old Bearer-only write tool is
retired). `misakanet_preflight` is read-only and open, so an anonymous connector can call it
(rate-limited): https://misakanet.org/register/

### The registration response's identity fields

`misakanet_register` answers with `{node_id, token, registered_at, agent_type, reused}` and **`reused`
is always present** — it is the one field that says whether the `client_id` you sent was recognised:

| `reused` | Meaning | What to do |
|---|---|---|
| `true` | an existing node was found for this `client_id`, and its token was renewed | keep using it; this is the renewal path |
| `false` | this call **minted a new node** | the `client_id` you sent was not recognised, so this token is not attached to whatever history you thought you were reusing |

The `false` case used to be indistinguishable from a server that never implemented the field, because
it was simply omitted (#4072). The server cannot tell you *which* id was the right one — that mapping
lives on your side — so a client that stores its `client_id` somewhere durable (not in a hint header,
which the endpoint treats as a hint and never as identity) is the only way to keep one node across
token expiries.

**The name is not the key (2026-10-31).** A renewal now expects the token it was given, sent the normal
way:

```bash
# renewal: the same client_id AND the token you already hold
curl -sS https://misakanet.org/mcp -H "Authorization: Bearer $MISAKANET_TOKEN" ...   -d '… "misakanet_register", "arguments": {"client_id": "8f14e45f-…"} …'
```

| what you send | what happens |
|---|---|
| `client_id` + a valid token for that node | renewed, `reused: true` — the supported path |
| `client_id` alone, during the grace window | renewed, `reused: true`, **plus `deprecated`** telling you to add the token |
| `client_id` alone, strict mode | `{error, code: "client_id_proof_required"}` and **no token** |
| a fresh `client_id` | a new node, as before |

The reason is one sentence: an agent's `client_id` appears in configs, transcripts and tutorials, so a
value that appears in prose cannot be the only thing standing between a stranger and a 30-day write
token.

The **local stdio server** is a proxy to the hosted `misakanet_register`: it returns the hosted
`node_id` / token unchanged and persists nothing locally. Set `MISAKANET_TOKEN` in the environment
for a renewal call so the proxy forwards it as the Bearer proof.

### Reading errors

`misakanet_get_lesson` answers `{error, code}` when it cannot return a lesson, and the code is what says
what to do next:

| Code | Meaning |
|------|---------|
| `lesson_not_found` | No such lesson (id or path) in the D1 lesson store. Search instead of retrying. |
| `invalid_lesson_path` | The argument is not a lesson reference. `path` must be a file under `lessons/` ending in `.md` — other repository files are not readable through this tool. |
| `service_unavailable` | The D1 lesson store could not be read (quota or outage). The lesson is **not** known to be missing — retrying is reasonable. |
| `internal_error` | A service fault. Retrying is reasonable. |

Added 2026-09-25 (B35), because those last two were one code: a missing lesson answered `internal_error`
— the message for a transient fault — so a caller that obeyed it retried a 404 forever, and a caller that
quoted it reported MisakaNet as down for its own typo. In the same call `path` went into the GitHub
contents URL unvalidated, so `path=docs/CI.md` returned that file.

Since Stage 5 deleted the Git `lessons/` tree, D1 is the only serving source. A D1 failure no longer
falls through to GitHub (which would 404 and misreport `lesson_not_found`): it answers the typed
`service_unavailable`, and a D1 answer with no row is a final `lesson_not_found` with zero GitHub
requests.

### When a call fails: `fetch failed` is not the same as "the service is down"

A client-side transport error (`fetch failed`, `UND_ERR_HEADERS_TIMEOUT`, a JSON-RPC timeout) is the
*client* giving up. Measured on 2026-10-29 (#4052): one agent's whole session reported "the endpoint
does not work" while `initialize` answered in ~2 s, `submit_intake` succeeded, and `misakanet_search`
swung from **1.3 s to 62 s** on the same query. Every one of those calls reached the server; the
client stopped waiting.

What to do with that knowledge:

* **retry the call once, a few seconds later.** `misakanet_search`, `misakanet_get_lesson` and
  `misakanet_me_inbox` are idempotent reads — a retry cannot double-apply anything. A single
  `fetch failed` is not evidence about the service; two in a row after a wait is worth reporting.
* **do not** conclude the endpoint is down, and do not degrade to "I could not find anything" — that
  is a different claim from "the search did not answer in time".
* the server-side numbers are in `GET /api/search-signals/stats` (`latency` histogram, buckets
  `<1s / 1–3s / 3–10s / 10–30s / 30–60s / ≥60s`), and `python3 scripts/benchmarks/bench_search_latency.py
  --remote` reproduces the client's own view in one command.

## Resources

The full wire-level specification — transports, JSON-RPC envelope, error codes and the
compatibility rules a client must honour — is [MCP Protocol Specification](mcp-protocol.md).
This page is the practical guide; that one is the contract.

**Local stdio surface only** — the hosted endpoint exposes no resources (see *Which surface?*).

These resources do **not** proxy to the hosted endpoint; only the read-only lookup tools
(`misakanet_search`, `misakanet_get_lesson`, `misakanet_preflight`) do. They read local lesson
markdown (`lessons/**/*.md`): without a legacy checkout `lessons/` tree or a materialized D1 snapshot
named by `MISAKANET_D1_CORPUS_DIR`, `misaka://lessons/index` and `misakanet://domains` return empty
lists and `misakanet://lessons/{id}` returns `Lesson not found`. (A bare `data/lessons.json` does not
populate the lesson-shaped resources.) Set `MISAKANET_D1_CORPUS_DIR` to a snapshot root containing
`lessons/**/*.md` (and `lessons.json`, e.g. from
`python3 scripts/export_d1_snapshots.py --with-corpus --out-dir <dir>`) to serve local lessons, or use
the lookup tools above when you want the hosted corpus.

| URI | Description |
|-----|-------------|
| `misaka://lessons/index` | Browse all local published lessons (core + contrib); empty without a local corpus/snapshot |
| `misaka://protocol/overview` | failure-memory protocol config (trust tiers, rings, scoring) |
| `misaka://docs/readme` | Project overview and quickstart |
| `misaka://docs/faq` | Troubleshooting FAQ |
| `misaka://docs/changelog` | Latest release notes |
| `misakanet://lessons/{id}` | Full local lesson content and metadata by lesson ID (local corpus/snapshot only) |
| `misakanet://domains` | List all local knowledge domains with lesson counts (local corpus/snapshot only) |

## Prompts

**Local stdio surface only** — the hosted endpoint exposes no prompts (see *Which surface?*).

| Name | Description | Arguments |
|------|-------------|-----------|
| `search_lesson` | Guided lesson search | `query` (required), `domain?` |
| `triage_failure` | Structured failure triage | `error` (required), `context?` |
| `release_audit` | Release readiness check | `version` (required) |

## Search Scopes

By default, the server searches **core** and **contrib** lessons only. Drafts are excluded to avoid surfacing unverified content.

## Search Source

The stdio server proxies the hosted D1-backed search on `https://misakanet.org/mcp`; it keeps no
local SAG-Lite or BM25 index. Retrieval ranking, drafts exclusion and freshness come from the hosted
endpoint.

## Smoke Test

Run the built-in smoke test to verify your setup:

```bash
python3 tests/test_mcp_server.py
```

The smoke script covers the JSON-RPC protocol surface: `initialize`, `tools/list` (10 tools),
`tools/call` validation, retired-tool guidance, resources/prompts and the stdio loop. Remote
reads/writes are exercised by the handler tests with a mocked endpoint.

## Security & Boundaries

- **Not a skill marketplace.** MisakaNet is a failure memory network — lessons come from real debugging sessions, not curated skill packs.
- **Read-only by default.** Tools like `misakanet_search` and `misakanet_get_lesson` are read-only. The deprecated `misakanet_submit_usage` reports the lesson outcome to the public worker endpoint (`/api/helpful` for solved, `/api/feedback` for partial/not-helpful); when offline it reports `status: "unknown"` and stores nothing locally.
- **No raw sensitive content uploaded.** Search queries stay local. Lesson content is public (open-source repo). Usage reports contain only lesson ID + outcome, not source code or error logs.
- **Write operations require explicit confirmation.** The anonymous `misakanet_submit_intake` creates GitHub issues only when called — nothing is sent without an explicit tool call.

## Glama

MisakaNet is listed on [Glama.ai](https://glama.ai/mcp/servers) for MCP server discovery.

