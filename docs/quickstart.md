# Use MisakaNet in 5 Minutes

Two tracks to start with — pick one, 30 seconds each — then three deeper steps: search, contribute,
integrate.

## Track A — Let your assistant search (30 seconds)

For Claude Code / Codex / Hermes / OpenClaw / codewhale / Cursor / Gemini CLI / Copilot CLI /
OpenCode / Kiro / VS Code (Copilot) / Windsurf / Cline / Continue / Zed / MiniMax Code /
DeepSeek Harness / Cindy / Pi — the same nineteen the installer wires
(`AGENTS` in `packages/misakanet-setup/bin/misakanet-setup.mjs`). The installer writes the MCP
endpoint into each assistant's own config; for DeepSeek Harness it writes the rules block instead
and prints `dsh plugin --profile web add misakanet` for the tools; for Cindy it writes nothing at
all and prints the plugin step, because Cindy's tools come from a plugin the app installs itself
([cindy.md](integrations/cindy.md)); for VS Code (Copilot), Windsurf, Continue and Zed it writes
nothing and prints the exact snippet and where to paste it, because their config cannot be written
safely. **从插件市场装，别从 `.cindy` 文件装**：市场来源的安装会跟随市场更新，自签文件装的不会（已经装过的，卸掉再从市场装一次）。
It does not install anything behind your back, and it
registers the anonymous node itself, so **no pairing code is involved**.

1. **Install the endpoint** into every assistant you use:

   ```bash
   npx @misaka-net/misakanet-setup
   ```

2. **Close and reopen your assistant window**, then confirm the endpoint landed:

   ```bash
   npx @misaka-net/misakanet-setup --verify
   ```

3. **Ask something only a lesson can answer.** Paste the rawest fragment of an error — `switch vision
   model`, `pip install timeout`, `tool call permission denied` — and the assistant should search the
   lessons *before* it answers.

   Check: `claude mcp list` (or `codex mcp list`) lists `misakanet` with 8 tools. Nothing to undo?
   `npx @misaka-net/misakanet-setup --uninstall`.

## Track B — Call the endpoint yourself (30 seconds)

No install and no account: the read tools are open, and only a per-address burst limit applies — a speed
limit, not a quota.

1. **Search:**

   ```bash
   curl -sS https://misakanet.org/mcp \
     -H 'Content-Type: application/json' -H 'Accept: application/json' \
     -H 'MCP-Protocol-Version: 2025-06-18' -H 'Origin: https://misakanet.org' \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
          "params":{"name":"misakanet_search","arguments":{"query":"database is locked","top":3}}}'
   ```

2. **Read the answer.** A hit returns `structuredContent.results[]`, each with `id`, `title` and a
   truncated `problem`:

   ```json
   {"structuredContent":{"source":"worker-bm25",
     "results":[{"id":"hermes-state-database-lock-issues-cleanup-protocol",
                 "title":"Hermes State Database Lock Issues - Cleanup Protocol"}]}}
   ```

   No hit returns `"no_match": true` plus a ready-to-send `intake` object naming
   `misakanet_submit_intake` — that is a useful answer too, not an error.

3. **Need the hosted write tool** (`misakanet_write_lesson`)? Register once, then keep the token
   for later calls (`misakanet_preflight` is read-only and open to anonymous callers). The local
   stdio server retires `misakanet_write_lesson`; use the anonymous `misakanet_submit_intake` there:

   ```bash
   curl -sS https://misakanet.org/mcp \
     -H "Content-Type: application/json" \
     -H "MCP-Protocol-Version: 2025-06-18" \
     -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"misakanet_register","arguments":{"agent_type":"your-agent"}}}'
   ```

> The same six steps are on the [home page](https://misakanet.org/). The commands are mirrored there on
> purpose — a static HTML page cannot include Markdown — and `#1895` adds the check that keeps both copies
> byte-identical, so a change here cannot silently miss the page.

---

## The two-package trap (it cost a real install failure, #1849)

Five packages are involved, and two share the name `misakanet`. That is the trap. Check the source, not just the name:

| Name | What it actually is |
|---|---|
| `@misaka-net/misakanet-setup` (npm) | the **installer** — a `bin`, no plugin entry; use it to teach an assistant to search |
| `misakanet` (npm) | the **DSH / Codex plugin** — `dsh plugin --profile web add misakanet` |
| this repository (git) | a **Claude Code plugin marketplace** — `/plugin marketplace add Ikalus1988/MisakaNet` |
| `misakanet` (PyPI) | the stdio **MCP server** — `python3 -m misakanet.server` |
| `misakanet-core` (PyPI) | the **library** (stdlib BM25) — `from misakanet.search import search_lessons` |

In short: the **assistant integration** (Track A) is `npx @misaka-net/misakanet-setup`; you only reach for `misakanet-core` (library) or `misakanet` (stdio server) when you are embedding MisakaNet in your own Python code.

---

## Step 1: Search for a Lesson (30 seconds)

**Option A — Hosted MCP (recommended, no clone or install):**

```bash
curl -sS https://misakanet.org/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' -H 'Origin: https://misakanet.org' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"misakanet_search","arguments":{"query":"database is locked","top":3}}}'
```

The hosted endpoint reads D1 directly; reads are anonymous and unlimited (only a per-address burst
window applies).

**Option B — Installed Python CLI (remote-first):**

```bash
python3 -m venv .venv && . .venv/bin/activate   # see the venv note below
pip install misakanet
misakanet "database is locked"
```

> **Use a venv, not bare `pip`.** A bare `pip install` is rejected by Homebrew, Debian and Fedora
> Python with `error: externally-managed-environment` ([PEP 668](https://peps.python.org/pep-0668/)).
> The venv keeps the package out of your system Python.

An installed wheel carries no local corpus and does not need one: the CLI calls the hosted MCP
endpoint (`https://misakanet.org/mcp`; override with `--endpoint` or `MISAKANET_ENDPOINT`). See
[cli-reference](cli-reference.md).

**Option C — Docker (containerized MCP stdio server, no local Python needed):**

```bash
docker pull ghcr.io/ikalus1988/misakanet:latest
docker run -i --rm ghcr.io/ikalus1988/misakanet:latest
```

Point an MCP client at that `docker run -i --rm ...` command (stdio transport). The image carries
`data/` but no `lessons/` corpus, so the read-only lookup tools proxy to the hosted endpoint. Use it
for CI smoke tests, isolated trials, or Claude Desktop MCP config.

> **Source-tree local search.** `python3 search_knowledge.py` in a checkout defaults to a legacy local
> BM25 mode that reads a `lessons/` tree; Stage 5 retired that tree from Git, so a fresh checkout has
> none. `--remote` fetches the hosted API instead. A materialized D1 snapshot via
> `MISAKANET_D1_CORPUS_DIR` is read by site/data generator scripts (and legacy local resources) —
> not by the stdio tool proxy or the CLI search path.

> **Windows user?** Run this once to avoid vim popping up during `git pull` / rebase:
> ```powershell
> git config --global pull.rebase true
> git config --global core.editor "notepad"
> ```
> This also works for VS Code: `git config --global core.editor "code --wait"`

Source-tree `search_knowledge.py` flags (legacy local / `--remote` modes):

| Flag | Effect |
|------|--------|
| `--top=5` | Limit results |
| `--domain=infra` | Filter by domain |
| `--lang=en` | English results only |
| `--titles` | One line per result |
| `--remote` | Fetch the hosted corpus instead of reading local `lessons/` |

Common failure when running the source-tree script: `ModuleNotFoundError: No module named 'misakanet_core'`.

Fix: the package is `misakanet-core` (not `misakanet`) — it is a separate PyPI package. If `pip install misakanet-core` itself fails with `error: externally-managed-environment`, that is PEP 668 refusing a system-wide install: create a virtualenv first (`python3 -m venv .venv && . .venv/bin/activate`) and install inside it.

---

## Step 2: Contribute a Lesson (2 minutes)

Stage 5 retired the Git `lessons/` PR flow: D1 is the sole editable corpus source. Submit through MCP;
a maintainer reviews the resulting GitHub issue with `/lesson-review evaluate|approve|reject` and the
approved revision is published to D1 (no Git merge).

**Option A — Anonymous intake:**

```bash
curl -sS https://misakanet.org/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' -H 'Origin: https://misakanet.org' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"misakanet_submit_intake","arguments":{"kind":"missing_lesson","problem":"SQLite WAL mode crash on NFS"}}}'
```

**Option B — Structured lesson:** on the hosted endpoint, register once for a node token
(`misakanet_register`) and call `misakanet_write_lesson` with `title`, `domain`, `problem`,
`root_cause`, and `fix`. On the local stdio server `misakanet_write_lesson` is retired — send the
same structured content through the anonymous `misakanet_submit_intake`. Reads and `preflight` stay
anonymous.

**Lesson quality checklist** (see `docs/lesson-checklist.md` for full list):

- [ ] Exact error message or traceback included
- [ ] Root cause explained (not just "it broke")
- [ ] Solution is copy-pasteable
- [ ] Verification steps confirm the fix

---

## Step 3: Integrate with Your Agent (2 minutes)

**Python (LangChain):**

```python
from misakanet.tools.langchain_tool import MisakaNetSearchTool

tool = MisakaNetSearchTool()
results = tool._run("database locked")
print(results)
```

**MCP Server (for Claude Code, Cursor, etc.):**

```bash
# Start the MCP server
python3 scripts/mcp_server.py

# In your MCP client config:
{
  "mcpServers": {
    "misakanet": {
      "command": "python3",
      "args": ["scripts/mcp_server.py"],
      "cwd": "/path/to/MisakaNet"
    }
  }
}
```

**Direct import (no framework):**

```python
from misakanet_core import BM25, tokenize

# Load lessons, tokenize, search
# See misakanet/search/engine.py for the full API
```

Common failure: `ModuleNotFoundError: No module named 'misakanet'`.

Fix: run `pip install -e .` from the repo root, then retry.

---

## What's Next?

| Goal | Go to |
|------|-------|
| Understand the architecture | `docs/CONCEPTS.md` |
| Set up a federation node | `AGENTS.md` §3.3 |
| Run the benchmark suite | `scripts/benchmarks/bench_orchestrator.py` |
| Join the network | `JOIN.md` |

## What a lesson looks like (three real ones)

<details>
<summary>rag — ChromaDB crash on NTFS</summary>

**Problem:** ChromaDB SQLite backend fails on NTFS-mounted WSL paths.
**Fix:** Move DB to ext4: `mv ~/.chromadb /mnt/ext4/`.
**Verify:** `python3 -c "import chromadb; c=chromadb.Client(); print(c.heartbeat())"`.
</details>

<details>
<summary>devops — WSL terminal underscore corruption</summary>

**Problem:** WSL terminal paste swallows underscores under high load.
**Fix:** Use tmux or pipe stdin via temp script files.
**Verify:** `echo "test_underscore_command"` shows correct output.
</details>

<details>
<summary>fanuc — Karel ERR_ABORT vs ERR_PAUSE</summary>

**Problem:** Robot hard-aborts instead of pausing on error.
**Fix:** Use `POST_ERR(..., ERR_PAUSE)` (value 1) instead of `ERR_ABORT` (value 2).
**Verify:** Robot pauses, system stays responsive.
</details>

> More best practices for `ci`, `claude`, `docker`, `feishu`, `mcp`, `network` → [`docs/domains/`](domains/)

→ 更多按主题整理的课程：[docs/domains/](domains/) · 全库检索：<https://misakanet.org/search/>
