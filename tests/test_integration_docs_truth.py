#!/usr/bin/env python3
"""The integration docs are the product's front door; three kinds of rot are gated here.

1. **`mcpServers` in the wrong file.** Claude Code reads MCP servers from `~/.claude.json`
   (local/user scope) and `.mcp.json` at the project root (project scope). `settings.json` holds
   hooks, permissions and env. Five documents — including the canonical `docs/mcp.md` — told readers
   to put `mcpServers` in `settings.json`, which contradicts both the official scope table
   (https://docs.claude.com/en/docs/claude-code/mcp) and this repository's own installer, which
   writes `~/.claude.json`. The symptom for a reader is an empty `/mcp` panel and no error.
2. **Agent lists that drift from capability.** The README describes which agents the installer
   manages; the installer's real target list is the `AGENTS` array in
   `packages/misakanet-setup/bin/misakanet-setup.mjs` (and its `--only` help text). A previous README
   sentence put Claude Code and Codex under "(MCP)" while calling only Hermes/OpenClaw/codewhale
   installer-managed — the opposite of the truth.
3. **Links inside `docs/integrations/`.** `status.md` pointed at its own evidence file with a path
   that did not exist (`agent-integration-matrix-2026-09-16.md` instead of
   `../field-reports/agent-integration-matrix-2026-09-16.md`), and the index linked
   `continue/README.md` when the file is `continue.md`. A reader following the "evidence" link got a
   404, which is worse than no link: it is the one place the table asks you to verify it.
"""
from __future__ import annotations

import re
import urllib.parse
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SETUP = REPO / "packages" / "misakanet-setup" / "bin" / "misakanet-setup.mjs"
DOCS = sorted((REPO / "docs").rglob("*.md")) + sorted(REPO.glob("*.md"))


# What `--only` accepts, spelled the way a human writes it in the docs.
AGENT_DISPLAY = {
    "claude": "Claude Code",
    "codex": "Codex",
    "hermes": "Hermes",
    "openclaw": "OpenClaw",
    "codewhale": "codewhale",
    # Added with the installer's sixth target. The map exists so the README's public grouping and
    # the installer's real capability can be compared by name — a target nobody mapped must fail
    # loudly here rather than be silently dropped from the comparison.
    "cursor": "Cursor",
    "gemini": "Gemini CLI",
    "copilot": "Copilot CLI",
    "opencode": "OpenCode",
    "kiro": "Kiro",
    # feat/installer-more-clients: five mainstream clients added together with the five JSON/
    # print-only targets — the README row has to name every one of them.
    "vscode": "VS Code (Copilot)",
    "windsurf": "Windsurf",
    "cline": "Cline",
    "continue": "Continue",
    "zed": "Zed",
    # Issue #3777: a plugin directory instead of a JSON config file, but still one of `AGENTS` —
    # and the README's public row has to name it like every other target.
    "mcode": "MiniMax Code",
    # The installer writes only this target's rules half (its tools come from `dsh plugin`), which
    # is exactly why the README has to spell the split out next to the row rather than leave it
    # looking like the other eleven.
    "dsh": "DeepSeek Harness",
    # The 13th target, and the first that writes nothing: its tools come from the plugin the app
    # installs itself. The README's row has to name it like every other target, and the integration
    # doc has to explain what the installer does *not* do.
    "cindy": "Cindy",
    "pi": "Pi",
}


def installer_targets() -> list[str]:
    text = SETUP.read_text(encoding="utf-8")
    match = re.search(r"^const AGENTS = \[([^\]]+)\]", text, re.M)
    assert match, "the installer's AGENTS array moved; update this gate rather than deleting it"
    return re.findall(r"'([^']+)'", match.group(1))


def _json_blocks_with_mcp_servers(path: Path):
    """(line number, the preceding prose) for every ```json block that defines mcpServers."""
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if not line.strip().startswith("```json"):
            continue
        block = []
        for follow in lines[i + 1:]:
            if follow.strip().startswith("```"):
                break
            block.append(follow)
        if not any('"mcpServers"' in b for b in block):
            continue
        yield i + 1, " ".join(lines[max(0, i - 4):i]).lower()


# Clients whose MCP configuration file really **is** called `settings.json`. The rule below exists to
# protect Claude Code readers, and a doc for one of these clients is not making that mistake.
#
# Measured on 2026-09-20: PR #1957 added `docs/integrations/gemini-cli.md` — correct content, and the
# same file this repository's own `docs/integrations/status.md` matrix names for that client
# (`~/.gemini/settings.json`, key `mcpServers`, URL field `httpUrl`) — and this gate turned it red:
#
#     assert not ['docs/integrations/gemini-cli.md:13']
#
# A gate that fires on the right answer is worse than a missing one: `audit` is the check
# contributors are told to trust, and the fix here is not to soften the rule but to scope it to the
# client it is about. Mapping client → the path its own docs tell you to edit.
CLIENT_MCP_PATHS_THAT_ARE_SETTINGS_JSON = {
    "gemini": ".gemini/settings.json",
}


def settings_json_mcp_problems(path: Path) -> list[str]:
    """`<file>:<line>` for every `mcpServers`-in-`settings.json` block that would mislead a reader.

    Split out of the test so the fixtures below can exercise the real rule instead of a copy of it.
    """
    problems = []
    for line_no, prose in _json_blocks_with_mcp_servers(path):
        if "settings.json" not in prose:
            continue
        # Claude Desktop's own file legitimately contains mcpServers; `settings.json` does not.
        if "claude_desktop_config" in prose:
            continue
        # A sentence that *warns* against the wrong file is the fix, not the bug — the docs that
        # explain the trap necessarily name `settings.json` next to an `mcpServers` block. The
        # gap must allow dots, because the very path being warned about is `.claude/settings.json`.
        if re.search(r"(not|never|不是|不要|别)[^\n]{0,60}settings\.json", prose):
            continue
        # …and a doc that is telling the reader to edit *another* client's `settings.json` is
        # answering the question this rule asks, not failing it. Two signals, because the prose can be
        # terse ("Create or edit `~/.gemini/settings.json`"): the path it names, and the file it is.
        if any(p in prose for p in CLIENT_MCP_PATHS_THAT_ARE_SETTINGS_JSON.values()):
            continue
        if any(client in path.name.lower() for client in CLIENT_MCP_PATHS_THAT_ARE_SETTINGS_JSON):
            continue
        problems.append(f"{path.relative_to(REPO)}:{line_no}")
    return problems


def test_no_doc_tells_claude_code_to_use_settings_json_for_mcp_servers():
    problems = [p for path in DOCS for p in settings_json_mcp_problems(path)]
    assert not problems, (
        "these docs put `mcpServers` in a settings.json: Claude Code reads MCP servers from "
        "`~/.claude.json` (local/user) or `.mcp.json` (project), and settings.json is hooks + "
        "permissions. A reader following this gets an empty /mcp panel:\n  " + "\n  ".join(problems)
    )


# The two fixtures are the same document shape, one word apart — the whole point is that the rule
# must tell them apart.
_GEMINI_DOC = """# Gemini CLI Integration

Create or edit `~/.gemini/settings.json` (user scope) or project `.gemini/settings.json`:

```json
{
  "mcpServers": {
    "misakanet": {"httpUrl": "https://misakanet.org/mcp"}
  }
}
```
"""

_CLAUDE_TRAP_DOC = """# Claude Code Integration

Add this to `~/.claude/settings.json` (user scope):

```json
{
  "mcpServers": {
    "misakanet": {"type": "http", "url": "https://misakanet.org/mcp"}
  }
}
```
"""


def _scan_this_repo(tmp_path, name: str, body: str) -> list[str]:
    """Run the real rule against a document placed inside the repository layout it expects."""
    scratch = tmp_path / "repo"
    (scratch / "docs" / "integrations").mkdir(parents=True)
    victim = scratch / "docs" / "integrations" / name
    victim.write_text(body, encoding="utf-8")
    # `settings_json_mcp_problems` reports paths relative to REPO, so point the module at the copy.
    global REPO
    original, REPO = REPO, scratch
    try:
        return settings_json_mcp_problems(victim)
    finally:
        REPO = original


def test_a_gemini_doc_is_not_accused_of_the_claude_trap(tmp_path):
    """`~/.gemini/settings.json` is Gemini CLI's own file — this was #1957's false red."""
    assert _scan_this_repo(tmp_path, "gemini-cli.md", _GEMINI_DOC) == [], (
        "the rule flagged a correct Gemini CLI doc: its config file really is settings.json")


def test_the_claude_trap_itself_is_still_caught(tmp_path):
    """The positive control: without this, 'no problems' above could just mean a rule that never fires."""
    problems = _scan_this_repo(tmp_path, "claude-code.md", _CLAUDE_TRAP_DOC)
    assert problems, (
        "`~/.claude/settings.json` + mcpServers is the exact mistake this gate was written for "
        "(#1938) — it must still be reported")


def test_the_readmes_installer_managed_list_equals_the_installers_targets():
    """The README's grouping is the public claim; AGENTS is the capability. They must agree."""
    text = (REPO / "README.md").read_text(encoding="utf-8")
    row = next(
        (l for l in text.splitlines() if l.startswith("| Installer-managed |")), None
    )
    assert row, (
        "README.md must keep a table row starting `| Installer-managed |` listing the agents "
        "`npx @misaka-net/misakanet-setup` configures — this gate reads that row"
    )
    claimed_cell = row.split("|")[2]
    claimed = {part.strip().lower() for part in claimed_cell.split("·") if part.strip()}
    expected = {AGENT_DISPLAY[a].lower() for a in installer_targets()}
    assert claimed == expected, (
        f"README says the installer manages {sorted(claimed)} but the installer's AGENTS are "
        f"{sorted(expected)} (packages/misakanet-setup/bin/misakanet-setup.mjs)"
    )


@pytest.mark.live_corpus
def test_relative_links_across_all_docs_resolve():
    problems = []
    for path in DOCS:
        text = path.read_text(encoding="utf-8")
        for target in re.findall(r"\]\((?!https?:|mailto:|#)([^)\s]+)", text):
            target = urllib.parse.unquote(target).split("#")[0]
            if not target:
                continue
            resolved = (path.parent / target).resolve()
            if not resolved.exists():
                problems.append(f"{path.relative_to(REPO)} → {target}")
    assert not problems, (
        "relative links across all docs must resolve (an evidence link that 404s is worse "
        "than no link):\n  " + "\n  ".join(problems)
    )


def test_relative_link_checker_handles_url_encoding_and_fragments(tmp_path):
    doc = tmp_path / "test.md"
    target = tmp_path / "my file.md"
    target.write_text("# Target", encoding="utf-8")
    doc.write_text("[link](my%20file.md#section)", encoding="utf-8")

    text = doc.read_text(encoding="utf-8")
    targets = re.findall(r"\]\((?!https?:|mailto:|#)([^)\s]+)", text)
    assert len(targets) == 1
    unquoted = urllib.parse.unquote(targets[0]).split("#")[0]
    resolved = (doc.parent / unquoted).resolve()
    assert resolved.exists()


def test_relative_link_checker_fails_on_broken_link(tmp_path):
    doc = tmp_path / "test.md"
    doc.write_text("[broken](non_existent_file.md)", encoding="utf-8")

    text = doc.read_text(encoding="utf-8")
    targets = re.findall(r"\]\((?!https?:|mailto:|#)([^)\s]+)", text)
    assert len(targets) == 1
    unquoted = urllib.parse.unquote(targets[0]).split("#")[0]
    resolved = (doc.parent / unquoted).resolve()
    assert not resolved.exists()


# The matrix and integration pages used to carry `api.misakanet.com` with `type: "sse"` long after the
# endpoint moved to `https://misakanet.org/mcp` (Streamable HTTP), and rows said "docs here: —" months
# after the client pages were added. These two gates keep those two kinds of rot from returning.
_STATUS_CLIENT_DOCS = {
    "Codex": "codex.md",
    "Hermes Agent": "hermes.md",
    "OpenClaw": "openclaw.md",
    "Codewhale": "codewhale.md",
    "Gemini CLI": "gemini-cli.md",
    "Windsurf": "windsurf.md",
    "GitHub Copilot": "copilot.md",
    "OpenCode": "opencode.md",
    "Kiro": "kiro.md",
    "Google Antigravity": "antigravity.md",
    "Oh-my-Pi": "oh-my-pi.md",
    "Cline": "cline.md",
    "Zed": "zed.md",
}


def _rows(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("| **")]


def status_matrix_doc_link_problems(status_text: str) -> list[str]:
    problems = []
    rows = _rows(status_text)
    for client, slug in _STATUS_CLIENT_DOCS.items():
        row = next((line for line in rows if line.startswith(f"| **{client}**")), None)
        if row is None:
            problems.append(f"missing status row for {client}")
        elif f"[{slug}]({slug})" not in row:
            problems.append(f"{client} row does not link {slug}")
    return problems


RETIRED_ENDPOINT_RE = re.compile(r"(?<![A-Za-z0-9._-])misakanet\.com(?![A-Za-z0-9.-])")


def retired_endpoint_host_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    return [
        f"{path.name}:{lineno}: {line.strip()}"
        for lineno, line in enumerate(text.splitlines(), 1)
        if RETIRED_ENDPOINT_RE.search(line)
    ]


def test_status_matrix_links_the_client_docs_it_has():
    status = REPO / "docs" / "integrations" / "status.md"
    problems = status_matrix_doc_link_problems(status.read_text(encoding="utf-8"))
    assert not problems, (
        "the compatibility matrix must link the integration page that exists for each client "
        "(#1944):\n  " + "\n  ".join(problems)
    )


def test_retired_endpoint_host_check_fixture():
    """The positive and negative halves of the retired-host rule."""
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        scratch = Path(td)
        good = scratch / "good.md"
        good.write_text("Use `https://misakanet.org/mcp` for the hosted endpoint.\n", encoding="utf-8")
        assert retired_endpoint_host_lines(good) == []
        bad = scratch / "bad.md"
        bad.write_text('  "url": "https://api.misakanet.com/mcp"\n', encoding="utf-8")
        assert retired_endpoint_host_lines(bad), "the rule must catch the retired host"


def test_integration_docs_never_point_at_the_retired_endpoint_host():
    directory = REPO / "docs" / "integrations"
    problems = []
    for path in sorted(directory.glob("*.md")):
        problems.extend(retired_endpoint_host_lines(path))
    assert not problems, (
        "`misakanet.com` is a retired host; the hosted endpoint is https://misakanet.org/mcp:\n  "
        + "\n  ".join(problems)
    )
