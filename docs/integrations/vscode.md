# VS Code (Copilot) Integration

Give **VS Code's Copilot** access to MisakaNet's indexed failure-recovery lessons over MCP
(Streamable HTTP). Reads are anonymous and unmetered; a token only unlocks the write tools.

VS Code's Copilot MCP config is **mid-migration** between two shapes, and the installer does not
write either one for you — it *prints* the snippet. The new native file is the portable
`~/.copilot/mcp-config.json` (top-level `mcpServers`, override `COPILOT_HOME`), which is exactly the
file the `copilot` (Copilot CLI) target already writes. The deprecated editor format keeps user
servers under a top-level **`servers`** object in the User-profile `mcp.json`.

> Evidence: installer side is in this repository —
> `packages/misakanet-setup/bin/misakanet-setup.mjs` (`vscode` target, `printOnly: true`). No live
> VS Code session is recorded here, so the UI steps below are vendor-doc guidance, not a replayed
> run.

## Easiest path: let the `copilot` target write it

The native file is the same one the Copilot CLI target writes, so the simplest install is that
target (not `vscode`, which only prints):

```bash
npx @misaka-net/misakanet-setup --only copilot
npx @misaka-net/misakanet-setup --verify
```

That writes `~/.copilot/mcp-config.json` with a top-level `mcpServers` entry pointing at
`https://misakanet.org/mcp`.

## Manual setup (deprecated editor format)

If you are still on the deprecated editor format, open the User-profile MCP file from the Command
Palette — **`MCP: Open User Configuration`** — and merge this entry into the top-level `servers`
object (do not overwrite existing servers):

```json
{
  "servers": {
    "misakanet": {
      "type": "http",
      "url": "https://misakanet.org/mcp"
    }
  }
}
```

VS Code uses the key **`servers`** here, while Copilot CLI uses `mcpServers` in
`~/.copilot/mcp-config.json` — copying an entry between the two products fails **silently** if you
mix the keys up.

TODO(复核: 如何在 VS Code/Copilot 的 MCP 条目里附加 Bearer token 以解锁写工具 —— 安装器的 print-only 片段不含 headers)
TODO(复核: VS Code 旧编辑器 `servers` 格式的弃用时间线与长期兼容承诺 —— 官方文档未在此仓库复核)

## Rules file

VS Code Copilot reads `.github/copilot-instructions.md` and `AGENTS.md` (project level); the
installer does not write your project files. To make Copilot reach for MisakaNet on its own, add the
rules block to the project's `.github/copilot-instructions.md` or `AGENTS.md`.

## Verify

From the Command Palette run **`MCP: List Servers`** (or open Settings) and confirm `misakanet` is
listed and enabled.

TODO(复核: 改配置后 VS Code 是否需重启/重载窗口才会加载新 MCP 条目)

## Usage

In a Copilot chat in VS Code, ask:

- "Search MisakaNet for DCO sign-off failure"
- "Find lessons about pip install timeout"
- "What does MisakaNet know about GitHub token issues?"

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `misakanet` never appears under `MCP: List Servers` | The entry went into the wrong file/format: the deprecated editor format uses a top-level `servers` object, the native file uses `mcpServers` in `~/.copilot/mcp-config.json`. A key copied from Copilot CLI into the editor file (or vice-versa) is silently ignored. |

## Sources

- Installer: `packages/misakanet-setup/bin/misakanet-setup.mjs` (`vscode` target, `printOnly: true`)
- VS Code Copilot MCP configuration — https://code.visualstudio.com/docs/copilot/reference/mcp-configuration (URL recorded in the installer source; not re-fetched this session)
- Client data: `docs/data/clients.json`

## Learn More

- [MCP Quickstart](../mcp-quickstart.md)
- [Full MCP docs](../mcp.md)
- [Token acquisition](token-acquisition.md)
- [All integrations](README.md)
