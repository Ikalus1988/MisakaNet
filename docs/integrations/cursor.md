# Cursor Integration

Give Cursor access to MisakaNet's indexed failure lessons.

Cursor (0.45+) supports the Model Context Protocol (MCP) directly. MisakaNet is served as a remote
Streamable HTTP endpoint, so you do not need a clone or a local Python install.

## Installer (recommended)

```bash
npx @misaka-net/misakanet-setup --only cursor
npx @misaka-net/misakanet-setup --verify
```

The installer writes the user-level `~/.cursor/mcp.json` entry, with container `mcpServers` and the
remote field `url` (plus headers for the client hints and, if configured, a Bearer token). Cursor's
project-scoped `.cursor/mcp.json` is left to you.

## Manual setup

For a project-scoped entry, create or open `.cursor/mcp.json` in the project root. For a user-level
entry use `~/.cursor/mcp.json`.

```json
{
  "mcpServers": {
    "misakanet": {
      "url": "https://misakanet.org/mcp"
    }
  }
}
```

`url` is the remote field; do not use `command` for a remote server, and the Streamable HTTP endpoint
does not need `type: "sse"`. Reads are anonymous; to unlock write tools add
`"headers": {"Authorization": "Bearer <token>"}` (get a token from the MisakaNet intake flow or
`docs/integrations/token-acquisition.md`).

After saving, restart Cursor and confirm `misakanet` appears under **Settings → MCP**.

### Local stdio (offline alternative)

If you already have a checkout with the Python dependencies installed, a local stdio server also
works:

```json
{
  "mcpServers": {
    "misakanet": {
      "command": "python3",
      "args": ["-m", "misakanet.server"],
      "cwd": "/path/to/MisakaNet"
    }
  }
}
```

### Difference between MCP and `.cursor/rules/*.mdc`

- **Rules (`*.mdc`)**: pure text guidelines injected into the context window. They do not call tools.
- **MCP (`mcp.json`)**: active tool execution. Cursor can search MisakaNet on demand.

## Usage

In Cursor's AI chat, ask: "Search MisakaNet for DCO sign-off failure". Cursor will discover the tool
and run `misakanet_search`.

## Troubleshooting

| Issue | Fix |
|---|---|
| Silent failure / tools not showing up | Check the JSON keys: `mcpServers`, `url`, and no trailing commas. Cursor fails silently when the shape is invalid. |
| Server appears but tools do not | Restart Cursor after editing `mcp.json`, then re-check **Settings → MCP**. |
| `401` / write tool rejected | Reads need no token; add the `Authorization` header or run `--only cursor --verify` again. |

## Sources

- Installer target: `packages/misakanet-setup/bin/misakanet-setup.mjs` (`cursor` target; writes
  `~/.cursor/mcp.json` with container `mcpServers`, field `url`)
- Cursor MCP docs: https://docs.cursor.com/context/model-context-protocol
