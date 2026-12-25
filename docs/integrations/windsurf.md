# Windsurf (Cascade) Integration

Give **Windsurf (Cascade)** access to MisakaNet's indexed failure-recovery lessons over MCP
(Streamable HTTP). Reads are anonymous and unmetered; a token only unlocks the write tools.

Windsurf keeps MCP servers in an `mcpServers` container and uses the remote field **`serverUrl`**
(not `url`). The installer does not write the file — the config has two possible homes and a
per-build / per-platform path it must not guess — so it *prints* the snippet and location instead.

> Evidence: installer side is in this repository —
> `packages/misakanet-setup/bin/misakanet-setup.mjs` (`windsurf` target, `printOnly: true`). No live
> Windsurf session is recorded here, so the steps below are vendor-doc guidance, not a replayed run.

## Manual setup

Merge this entry into the `mcpServers` object of Windsurf's config file:

```json
{
  "mcpServers": {
    "misakanet": {
      "serverUrl": "https://misakanet.org/mcp"
    }
  }
}
```

Where that file lives depends on the build and platform:

- Editor / legacy Cascade: `~/.codeium/windsurf/mcp_config.json` (stable build) or
  `~/.codeium/windsurf-next/…` (Next build). This path also needs the setting
  **`chat.mcp.discovery.enabled`** turned on.
- What Cascade's **"Open MCP config file"** action opens: `~/.config/devin/mcp_config.json` on
  macOS/Linux (override `XDG_CONFIG_HOME`) or `%AppData%/devin/mcp_config.json` on Windows.

Because the file moves with the build/platform, the installer deliberately does not pin a path.

TODO(复核: 哪个路径对当前稳定版 Cascade 是权威的 —— 官方文档 2026-09-20 之后已迁移到 docs.devin.ai，路径可能继续变)
TODO(复核: 如何在 `serverUrl` 条目里附加 Bearer token / 自定义 headers —— 安装器的 print-only 片段不含 headers)

## Rules file

Windsurf reads `.windsurf/rules/` and `.windsurfrules` (project level); the installer does not write
your project files. To make Windsurf reach for MisakaNet on its own, add the rules block to the
project's `.windsurf/rules/` or `.windsurfrules`.

## Verify

Open Cascade's **MCP** panel (hammer icon) and confirm `misakanet` is listed; refresh it if it does
not appear immediately.

TODO(复核: 改配置后 Windsurf/Cascade 是否需重启或重开面板才加载新 MCP 条目)

## Usage

In a Cascade session, ask:

- "Search MisakaNet for DCO sign-off failure"
- "Find lessons about pip install timeout"
- "What does MisakaNet know about GitHub token issues?"

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `misakanet` not listed in the Cascade MCP panel | The entry went into the wrong config file (stable vs Next build, or the `devin` path vs the `codeium` path), or `chat.mcp.discovery.enabled` is off. Check the path for your build and enable discovery. |
| Tools don't appear even with the entry present | Windsurf uses **`serverUrl`** for remote servers, not `url`; an entry copied with `url` is ignored. |

## Sources

- Installer: `packages/misakanet-setup/bin/misakanet-setup.mjs` (`windsurf` target, `printOnly: true`)
- Windsurf Cascade MCP — https://docs.devin.ai/windsurf/plugins/cascade/mcp (URL recorded in the installer source; not re-fetched this session)
- Client data: `docs/data/clients.json`

## Learn More

- [MCP Quickstart](../mcp-quickstart.md)
- [Full MCP docs](../mcp.md)
- [Token acquisition](token-acquisition.md)
- [All integrations](README.md)
