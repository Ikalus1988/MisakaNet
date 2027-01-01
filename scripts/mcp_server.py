#!/usr/bin/env python3
"""MisakaNet MCP Server — thin CLI wrapper.

All logic lives in misakanet/server/. This file provides the CLI entry point
(`python3 scripts/mcp_server.py`) and backward-compatible re-exports.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from misakanet.server import TOOLS, handle_request, main  # noqa: E402
from misakanet.server._config import get_server_version  # noqa: E402
from misakanet.server.handlers import (  # noqa: E402
    handle_get_lesson,
    handle_me_events,
    handle_me_inbox,
    handle_memory_context,
    handle_preflight,
    handle_register,
    handle_search,
    handle_submit_intake,
    handle_submit_usage,
    handle_usage_status,
    handle_write_lesson,
)
from misakanet.server.prompts import PROMPTS, handle_prompts_get  # noqa: E402
from misakanet.server.resources import (  # noqa: E402
    RESOURCES,
    handle_resources_list,
    handle_resources_read,
)
from misakanet.server.tools import _filtered_tools  # noqa: E402

__all__ = [
    "TOOLS",
    "PROMPTS",
    "RESOURCES",
    "handle_request",
    "main",
    "get_server_version",
    "handle_search",
    "handle_get_lesson",
    "handle_submit_usage",
    "handle_submit_intake",
    "handle_write_lesson",
    "handle_preflight",
    "handle_usage_status",
    "handle_register",
    "handle_memory_context",
    "handle_me_events",
    "handle_me_inbox",
    "handle_resources_list",
    "handle_resources_read",
    "handle_prompts_get",
    "_filtered_tools",
]

if __name__ == "__main__":
    from console_utf8 import force_utf8_streams

    force_utf8_streams()
    main()
