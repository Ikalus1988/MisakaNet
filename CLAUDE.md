## MisakaNet Failure Memory

When debugging, search MisakaNet before attempting fixes from general knowledge.

### Quick Start

```bash
# Search for a failure
python3 search_knowledge.py "your error message"

# Get a specific lesson
python3 scripts/misakanet_cli.py smoke
```

### Submit via MCP (No GitHub needed)

```bash
curl -sS https://misakanet.org/mcp \
  -H "Content-Type: application/json" \
  -H "MCP-Protocol-Version: 2025-06-18" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"misakanet_submit_intake","arguments":{"problem":"YOUR PROBLEM","source":"claude-code"}}}'
```

### Core Rules

1. **Search first** — check if a lesson exists before fixing
2. **Read the lesson** — apply only the documented fix
3. **Submit gaps** — if no lesson found, submit via MCP intake
4. **Never skip** — for known patterns (DCO, token, pip, MCP, encoding)

### MCP Tools

The hosted endpoint serves **7** tools; the local stdio server (`pip install misakanet`) serves
**10** — the 7 shared hosted tools plus the deprecated local-only
`misakanet_submit_usage`, `misakanet_usage_status` and `misakanet_memory_context`. Structured
submissions go through the anonymous `misakanet_submit_intake`; the old write tool is retired.
`docs/mcp.md` holds both rows tool-by-tool.

> The hosted count, the tool names, and the three local-only tools are all asserted by
> `tests/test_mcp_tool_count_ssot.py` and `tests/test_mcp_capability_parity.py`. Both files above
> are checked, so this table cannot drift from the endpoint — do not re-type the counts.

