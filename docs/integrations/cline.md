# Cline Integration

Give **Cline** access to MisakaNet's indexed failure-recovery lessons over MCP (Streamable HTTP).
Reads are anonymous and unmetered; a token only unlocks the write tools.

Cline keeps its MCP servers in a plain, home-relative JSON file under the top-level `mcpServers`
container, with a remote entry of shape `{ "type": "streamableHttp", "url", "headers" }`. Cline is
the one client of this batch whose config the installer **writes** for you (the others are
print-only); the Cline *VS Code extension*, however, keeps its own copy, which the manual step below
covers.

> Evidence: installer side is in this repository —
> `packages/misakanet-setup/bin/misakanet-setup.mjs` (`cline` target; container `mcpServers`, entry
> `type: "streamableHttp"`, path resolved from `$HOME`). The config shape and path are Cline's own
> documented settings file (see Sources). No live Cline session is recorded here, so the panel steps
> are vendor-doc guidance, not a replayed run.

## Installer (recommended)

```bash
npx @misaka-net/misakanet-setup --only cline
npx @misaka-net/misakanet-setup --verify
```

What it writes:

| File | What goes in it |
|---|---|
| `~/.cline/data/settings/cline_mcp_settings.json` | `mcpServers.misakanet` = `{ "type": "streamableHttp", "url": "https://misakanet.org/mcp", "headers": { … } }`, where `headers` carries the self-declared `X-MisakaNet-Client` / `-Agent` / `-Os` / `-Version` hints, plus `Authorization: Bearer …` when a token was written. Existing `mcpServers` entries are preserved. |

The path can be overridden with the **`CLINE_MCP_SETTINGS_PATH`** environment variable. Cline is an
**MCP-only** target here: the installer registers the endpoint but writes no rules block.

## Manual setup (Cline VS Code extension)

The extension uses its own settings file, opened from the Cline panel: **MCP Servers → Configure →
Configure MCP Servers**. Add the `misakanet` entry to the `mcpServers` object there — the installer
writes only the CLI config file (see the table above), not this extension's own copy:

```json
{
  "mcpServers": {
    "misakanet": {
      "type": "streamableHttp",
      "url": "https://misakanet.org/mcp"
    }
  }
}
```

TODO(复核: 如何在 Cline 条目里附加 Bearer token / 自定义 headers —— 安装器对写文件路径会写 headers，但手写片段与官方字段说明未在此仓库复核)
TODO(复核: Cline `disabled` / `autoApprove` 等可选字段的语义与取值 —— 官方文档未在此仓库复核)

## Rules file

Cline reads `.clinerules` and project `AGENTS.md` (project level); the installer does not write your
project files. To make Cline reach for MisakaNet on its own, add the rules block to the project's
`.clinerules` or `AGENTS.md`.

## Verify

From the Cline **MCP Servers** panel, confirm `misakanet` is listed and its tools load; the
`cline config mcp` command reports the same config.

TODO(复核: 改配置后 Cline 是否需重启扩展或重载窗口才加载新 MCP 条目)

## Usage

In a Cline session, ask:

- "Search MisakaNet for DCO sign-off failure"
- "Find lessons about pip install timeout"
- "What does MisakaNet know about GitHub token issues?"

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Tools don't appear in the Cline panel | The VS Code extension reads its *own* settings file, not the CLI file the installer wrote. Open MCP Servers → Configure → Configure MCP Servers and add the entry there. |
| Entry exists but no tools after a token change | Re-open the panel or reload; `--verify` checks the CLI file only and does not inspect the extension's copy. |

## Sources

- Installer: `packages/misakanet-setup/bin/misakanet-setup.mjs` (`cline` target)
- Cline MCP configuration — https://docs.cline.bot/mcp/configuring-mcp-servers (URL recorded in the installer source; not re-fetched this session)
- Client data: `docs/data/clients.json`

## Learn More

- [MCP Quickstart](../mcp-quickstart.md)
- [Full MCP docs](../mcp.md)
- [Token acquisition](token-acquisition.md)
- [All integrations](README.md)
