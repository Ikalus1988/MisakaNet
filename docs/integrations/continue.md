# Continue Integration

Give **Continue** access to MisakaNet's indexed failure-recovery lessons over MCP (Streamable HTTP).
Reads are anonymous and unmetered; a token only unlocks the write tools.

Continue declares MCP servers as a **YAML list** under `mcpServers` (a list, *not* a map), and a
remote entry needs `type: streamable-http` together with `url`. The installer does not parse or
rewrite YAML, so it *prints* the snippet rather than writing it.

> Evidence: installer side is in this repository —
> `packages/misakanet-setup/bin/misakanet-setup.mjs` (`continue` target, `printOnly: true`; the
> printed YAML shape is built there). No live Continue session is recorded here, so the steps below
> are vendor-doc guidance, not a replayed run.

## Manual setup

Two equivalent options:

**Option A — a per-server JSON file.** Create `.continue/mcpServers/misakanet.json` at the project
root.

**Option B — the YAML list.** Add this entry to the `mcpServers` list in `~/.continue/config.yaml`:

```yaml
- name: misakanet
  type: streamable-http
  url: https://misakanet.org/mcp
  headers:
    X-MisakaNet-Agent: continue
```

Because Continue's `mcpServers` is a **list**, an object-shaped entry copied from another product
(e.g. `{ "mcpServers": { "misakanet": { … } } }`) does not parse here.

TODO(复核: 选项 A 的 `.continue/mcpServers/misakanet.json` 官方 schema 与字段（是否同样需要 type/url/headers） —— 安装器注释给出该路径，官方文档未在此仓库复核）
TODO(复核: 如何在 Continue 条目里附加 Bearer token 以解锁写工具 —— 安装器的 print-only 片段只含 `X-MisakaNet-Agent`，不含 Authorization）

## Rules file

Continue reads `.continue/rules` and `AGENTS.md` (project and global); the installer does not write
them. To make Continue reach for MisakaNet on its own, add the rules block to the project's
`.continue/rules/` or `AGENTS.md`.

## Verify

In Continue's **Agent** mode, ask it to call `misakanet_search` once and confirm it returns lesson
results.

TODO(复核: 改配置后 Continue 是否需重启扩展或重载窗口才加载新 MCP 条目)

## Usage

In a Continue chat, ask:

- "Search MisakaNet for DCO sign-off failure"
- "Find lessons about pip install timeout"
- "What does MisakaNet know about GitHub token issues?"

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `misakanet` never appears in Continue | Continue's `mcpServers` is a YAML **list**; an object-shaped entry copied from another product (or JSON where YAML is expected) does not parse. Use the list form above. |
| Remote server added but tools don't load | A remote entry needs `type: streamable-http` **and** `url`; a local entry defaults to a `command`/stdio shape, which is the wrong transport for the hosted endpoint. |

## Sources

- Installer: `packages/misakanet-setup/bin/misakanet-setup.mjs` (`continue` target, `printOnly: true`)
- Continue MCP deep dive — https://docs.continue.dev/customize/deep-dives/mcp (URL recorded in the installer source; not re-fetched this session)
- Client data: `docs/data/clients.json`

## Learn More

- [MCP Quickstart](../mcp-quickstart.md)
- [Full MCP docs](../mcp.md)
- [Token acquisition](token-acquisition.md)
- [All integrations](README.md)
