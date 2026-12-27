# codewhale Integration

Give **codewhale** access to MisakaNet's indexed failure-recovery lessons over MCP (Streamable
HTTP). Reads are anonymous and unmetered; a token only unlocks the write tools.

codewhale keeps MCP servers in `~/.codewhale/mcp.json` under `servers` — the file its own
`codewhale mcp add` writes. The `misakanet` entry carries `url` and names an environment variable
for the bearer token (`bearer_token_env_var: "MISAKANET_TOKEN"`), because codewhale does not take
the token inline. Workspace rules are a plain `AGENTS.md`, but codewhale only reads them in
projects it trusts (`[projects."<dir>"] trust_level = "trusted"` in `~/.codewhale/config.toml`);
on 0.9.7 no user-level `AGENTS.md` is read. The status matrix records Streamable HTTP with a
legacy SSE fallback.

> Evidence: installer side plus a live run on codewhale 0.9.7 are recorded in this repository —
> see the [agent integration matrix](../field-reports/agent-integration-matrix-2026-09-16.md)
> §1/§2.5 (`codewhale mcp tools` listed the `mcp_misakanet_*` tools; search → get_lesson) and the
> [status matrix](status.md).

## Installer (recommended)

codewhale is one of the agents `npx @misaka-net/misakanet-setup` writes for you:

```bash
npx @misaka-net/misakanet-setup --only codewhale
npx @misaka-net/misakanet-setup --verify
npx @misaka-net/misakanet-setup --client codewhale --verify   # one-client verdict
```

`--dry-run` shows what would change without writing; `--list-writes` prints the same manifest
(MCP entry = tier ①, rules block = tier ②). `--mcp-only` registers only the endpoint and skips the
rules blocks.

What it writes (and `--uninstall` removes, keeping a `.misakanet.bak` backup):

| File | What goes in it |
|---|---|
| `~/.codewhale/mcp.json` | `servers.misakanet` with `url: "https://misakanet.org/mcp"`, `bearer_token_env_var: "MISAKANET_TOKEN"`, `enabled: true`, `disabled: false`, empty `enabled_tools` / `disabled_tools`, and the timeout/command fields shown below. Existing servers are preserved; when the file is absent the installer creates it with top-level `timeouts: {connect_timeout: 10, execute_timeout: 60, read_timeout: 120}`. A corrupt/unparseable `mcp.json` is preserved byte-for-byte and reported rather than overwritten. |
| `<trusted project>/AGENTS.md` | the rules block, between `<!-- misakanet:start -->` / `<!-- misakanet:end -->` markers, for each existing project directory listed as trusted in `~/.codewhale/config.toml`. |

The `/install/` client table summarizes this target's writes as `~/.codewhale/mcp.json`; the
installer also writes the rules block into trusted projects.

codewhale is the one target that gets no `X-MisakaNet-*` headers: its server entry has a fixed
field set with no custom-header field, and inventing one would risk the file being rejected.

## Manual setup

From the field report, codewhale's own CLI registers the server as:

```bash
codewhale mcp add misakanet --url https://misakanet.org/mcp --bearer-token-env-var MISAKANET_TOKEN
codewhale mcp list    # → misakanet [enabled auth=bearer-token] https://misakanet.org/mcp
codewhale mcp tools   # → the mcp_misakanet_* tools
```

The equivalent hand-written entry in `~/.codewhale/mcp.json` is the shape the installer writes:

```json
{
  "servers": {
    "misakanet": {
      "command": null,
      "args": [],
      "env": {},
      "url": "https://misakanet.org/mcp",
      "connect_timeout": null,
      "execute_timeout": null,
      "read_timeout": null,
      "disabled": false,
      "enabled": true,
      "required": false,
      "enabled_tools": [],
      "disabled_tools": [],
      "bearer_token_env_var": "MISAKANET_TOKEN"
    }
  }
}
```

### Token: environment variable only

codewhale will not take a token inline; the entry names `MISAKANET_TOKEN` and the installer ends
with the step it cannot do for you:

```bash
export MISAKANET_TOKEN=<你的 token>
```

Add that to your shell configuration. Reads remain anonymous and unmetered without it; only the
write tools need the token. Get a token: `misakanet_register` → `node_id` + `token` (see
[token acquisition](token-acquisition.md)). `--verify` checks the `mcp.json` entry and the rules
blocks; it does not inspect your shell environment for `MISAKANET_TOKEN`.

## Rules file and trusted projects

The installer reads `~/.codewhale/config.toml` for trusted projects:

```toml
[projects."/path/to/your/project"]
trust_level = "trusted"
```

For every such project that exists on disk, it writes the rules block into that project's
`AGENTS.md`. It does not write `~/.codewhale/config.toml`, and it does not write a user-level
`AGENTS.md` (0.9.7 was checked and reads none). If no trusted project is configured, the MCP
registration still lands, and the installer reports `没有受信任的项目目录` with the next step:
open the project in codewhale and trust it once, then re-run the installer.

<!-- TODO: 官方文档待核 -->（codewhale 信任项目的界面/CLI 操作，以及项目级规则文件的加载与优先级）

## Verify

```bash
npx @misaka-net/misakanet-setup --verify
npx @misaka-net/misakanet-setup --client codewhale --verify
```

`--verify` probes the endpoint, checks that `servers.misakanet` exists in `~/.codewhale/mcp.json`
with the expected `url`, and checks the `AGENTS.md` marker block in every trusted project. Exit
codes are `0` READY, `1` NOT READY, `2` could not verify.

From the 2026-09-16 field report on codewhale 0.9.7:

```bash
codewhale mcp list    # → misakanet [enabled auth=bearer-token] https://misakanet.org/mcp
codewhale mcp tools   # → the mcp_misakanet_* tools
```

A live `codewhale exec --auto --output-format stream-json` run then called
`mcp_misakanet_misakanet_search` and `mcp_misakanet_misakanet_get_lesson`. The same report records
honest variance: one run followed the rules fully, one ignored them, and one ran in a workspace
with no trust entry — so a missing rules block in an untrusted workspace is a plausible cause of
the agent not following the rule, not a proven one.

<!-- TODO: 官方文档待核 -->（codewhale 是否需要重启或重载配置后才会加载新的 MCP 条目）

## Usage

In a codewhale session, ask:

- "Search MisakaNet for DCO sign-off failure"
- "Find lessons about pip install timeout"
- "What does MisakaNet know about GitHub token issues?"

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `codewhale：没有受信任的项目目录` | `~/.codewhale/config.toml` has no `[projects."<dir>"]` with `trust_level = "trusted"`. Open the project in codewhale and trust it once, then re-run the installer. MCP registration still lands; only the rules block is skipped. |
| `codewhale：MCP 条目指向的端点不对` / `没有 url 字段` | The entry exists in `~/.codewhale/mcp.json` but does not point at `https://misakanet.org/mcp` (or lacks `url`). Re-run the installer; the entry lives under `servers.misakanet`. |
| Tools work for reads but writes fail | `MISAKANET_TOKEN` is not exported in the shell that runs codewhale. Add `export MISAKANET_TOKEN=<你的 token>` to your shell configuration; `--verify` does not check this environment variable. |
| Rules block not followed | The workspace may not be a trusted project, or codewhale may not have loaded the rules yet. Check `~/.codewhale/config.toml` for the trust entry and `AGENTS.md` in the project. |
| Want to add custom headers | Don't: codewhale's server entry has no custom-header field and adding unknown keys risks the file being rejected. The installer deliberately writes no `X-MisakaNet-*` hints for this client. |

## Sources

- Installer: `packages/misakanet-setup/bin/misakanet-setup.mjs` (`codewhaleProjects`,
  `installCodewhale`, `verify`, `uninstall`) and `workers/misakanet-setup.test.mjs` (codewhale cases)
- Client data: `docs/data/clients.json`
- [Status matrix](status.md)
- [Agent integration matrix — 2026-09-15/16](../field-reports/agent-integration-matrix-2026-09-16.md)
- [MCP-only client verification notes](../agents/mcp-only-client-verification.md)

<!-- TODO: 官方文档待核 -->（codewhale 官方文档链接；status.md 记录项目为 `Hmbown/Codewhale`）

## Learn More

- [MCP Quickstart](../mcp-quickstart.md)
- [Full MCP docs](../mcp.md)
- [Token acquisition](token-acquisition.md)
- [All integrations](README.md)
