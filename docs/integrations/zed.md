# Zed Integration

Give **Zed** access to MisakaNet's indexed failure-recovery lessons over MCP (Streamable HTTP).
Reads are anonymous and unmetered; a token only unlocks the write tools.

Zed keeps MCP servers under the top-level **`context_servers`** container, and a remote entry is an
object with `url` (and optional `headers`). Zed's `settings.json` is **JSONC** (it allows comments),
is a *shared* user settings file, and its path varies by platform — so rewriting it in place would
strip comments or pick the wrong OS path. The installer therefore does not write it; it *prints* the
snippet.

> Evidence: installer side is in this repository —
> `packages/misakanet-setup/bin/misakanet-setup.mjs` (`zed` target, `printOnly: true`). No live Zed
> session is recorded here, so the steps below are vendor-doc guidance, not a replayed run.

## Manual setup

Open Zed's settings file with the command **`zed: open settings file`**, then merge this entry into
the top-level `context_servers` object (do not overwrite your existing settings):

```json
{
  "context_servers": {
    "misakanet": {
      "url": "https://misakanet.org/mcp"
    }
  }
}
```

The settings file is JSONC and lives at a platform-specific path — `~/.config/zed`, `~/Library/Application Support/Zed`, or `%APPDATA%/Zed` — which is why the command above is safer than editing a hard-coded path by hand.

TODO(复核: `context_servers` 条目里 `headers`（含 Authorization）的确切写法 —— 安装器的 print-only 片段只含 `url`，官方字段说明未在此仓库复核）
TODO(复核: 各平台 settings.json 的精确文件名与优先级 —— 安装器只声明「路径随平台变」，未在此仓库核对具体值）

## Rules file

Zed reads `.rules` and `AGENTS.md` (project level); the installer does not write them. To make Zed
reach for MisakaNet on its own, add the rules block to the project's `.rules` or `AGENTS.md`.

## Verify

Open **Settings → AI → MCP Servers** and confirm `misakanet` shows a green indicator
("Server is active"), which means Zed connected and loaded its tools.

TODO(复核: 改配置后 Zed 是否需重启或重开设置页才加载新 MCP 条目)

## Usage

In Zed's assistant, ask:

- "Search MisakaNet for DCO sign-off failure"
- "Find lessons about pip install timeout"
- "What does MisakaNet know about GitHub token issues?"

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `misakanet` not shown under MCP Servers | The entry must be under top-level `context_servers` (not `mcpServers`/`servers`), and the file must remain valid JSONC — a trailing comma or a broken comment can make Zed ignore the whole settings file. |
| Settings stopped applying after editing | You likely overwrote existing settings or broke a comment while hand-editing. Re-open with `zed: open settings file` and merge the `context_servers` entry instead of replacing the file. |

## Sources

- Installer: `packages/misakanet-setup/bin/misakanet-setup.mjs` (`zed` target, `printOnly: true`)
- Zed — Model Context Protocol — https://zed.dev/docs/assistant/model-context-protocol (URL recorded in the installer source; not re-fetched this session)
- Client data: `docs/data/clients.json`

## Learn More

- [MCP Quickstart](../mcp-quickstart.md)
- [Full MCP docs](../mcp.md)
- [Token acquisition](token-acquisition.md)
- [All integrations](README.md)
