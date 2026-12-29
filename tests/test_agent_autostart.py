"""Tests for integrations/agent-autostart (installer + checkpoint hook).

These exist because the first version of the installer was wrong in three ways that
only a test could see:

  * the injected rules block contains literal ``\\n`` (it documents the intake call), and
    ``re.sub`` interpreted those escapes — so every run rewrote the file (idempotency
    broken, silently);
  * the checkpoint hook searched for the *command* of a failed tool call rather than its
    error text, which retrieves nothing from the corpus;
  * the Codex TOML blocks used prefix-overlapping markers (``misakanet:end`` is a prefix
    of ``misakanet-top:end``), so spanning the second block deleted it on install.

Everything here runs against a temporary HOME, so the developer's real agent configs are
never touched.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from posix_shell import find_posix_shell

REPO = Path(__file__).resolve().parent.parent
INTEGRATION = REPO / "integrations" / "agent-autostart"
# Synthetic token, derived per run: a literal is indistinguishable from a hardcoded credential
# to a scanner (hol-guard reported one as HARDCODED_SECRET, 2026-09-19). See
# workers/_test-token.mjs for the same fix in the JS suite.
SYNTHETIC_TOKEN = f"mcp_{uuid.uuid4().hex}"

INSTALLER = INTEGRATION / "install_misakanet_agent.py"
HOOK = INTEGRATION / "checkpoint_reminder.py"

pytestmark = pytest.mark.skipif(
    not INSTALLER.exists(), reason="integrations/agent-autostart is not present"
)

SEED_CLAUDE_JSON = {"mcpServers": {"cloudflare": {"type": "http", "url": "https://x"}}}
SEED_SETTINGS = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo hi"}]}]}}
SEED_CODEX_TOML = 'model = "gpt-5"\n\n[mcp_servers.context7]\ncommand = "npx"\n'


def make_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    for sub in (".claude", ".codex", ".hermes", ".dsh"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    (home / ".claude.json").write_text(json.dumps(SEED_CLAUDE_JSON), encoding="utf-8")
    (home / ".claude" / "settings.json").write_text(json.dumps(SEED_SETTINGS), encoding="utf-8")
    (home / ".codex" / "config.toml").write_text(SEED_CODEX_TOML, encoding="utf-8")
    (home / ".hermes" / "config.yaml").write_text("name: hermes\n", encoding="utf-8")
    return home


# An unroutable endpoint by default: unit tests must never register a real anonymous node
# on misakanet.org (that is why `test_installing_twice_changes_nothing` was flaky - the
# first run failed to register while the second one succeeded). Tests that DO want the
# network path point at the local stub instead.
OFFLINE_ENDPOINT = "http://127.0.0.1:9/mcp"


def run_installer(home: Path, *args: str, env_extra: dict | None = None) -> subprocess.CompletedProcess:
    env = dict(os.environ, MISAKANET_ENDPOINT=OFFLINE_ENDPOINT)
    env.update(env_extra or {})
    return subprocess.run(
        [sys.executable, str(INSTALLER), "--home", str(home), *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )


def snapshot(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): p.read_text(encoding="utf-8")
        for p in sorted(root.rglob("*")) if p.is_file()
    }


# ── installer ───────────────────────────────────────────────────────
def test_install_wires_every_detected_agent(tmp_path):
    home = make_home(tmp_path)
    result = run_installer(home)
    assert result.returncode == 0, result.stdout + result.stderr

    claude = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
    entry = claude["mcpServers"]["misakanet"]
    assert {k: v for k, v in entry.items() if k != "headers"} == {
        "type": "http", "url": "https://misakanet.org/mcp"}
    # The self-declared hint headers ride along from the first write — the npm installer has done
    # that since 0.5.6, and this one did not, which is the parity gap these tests now close.
    # `Authorization` is the credential and is asserted absent in the no-token test below.
    assert entry["headers"]["X-MisakaNet-Agent"] == "claude-code"
    assert "cloudflare" in claude["mcpServers"], "existing servers must survive"

    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert "Stop" in settings["hooks"], "the user's own hooks must survive"
    flat = json.dumps(settings["hooks"])
    assert "checkpoint_reminder" in flat and "UserPromptSubmit" in settings["hooks"]
    assert "PostToolUseFailure" in settings["hooks"]

    for rel in (".claude/CLAUDE.md", ".codex/AGENTS.md", ".hermes/SOUL.md"):
        text = (home / rel).read_text(encoding="utf-8")
        assert "misakanet:start" in text and "misakanet:end" in text, rel
        assert "misakanet_search" in text, rel
    assert (home / ".agents" / "skills" / "misakanet" / "SKILL.md").exists()


def test_cursor_gets_the_entry_cursor_documents_and_nothing_else(tmp_path):
    """Cursor is the one target whose config this installer writes without a behaviour layer.

    Its documented remote shape is {"url": …, "headers": {…}} with no `type`/`transport` key —
    that is the Claude Code entry's shape — so Cursor gets its own writer. And because
    `.cursor/rules/*.mdc` is project-scoped, the install must say out loud that it wrote no rules
    block and no hook rather than let the user assume otherwise.
    """
    home = tmp_path / "home"
    (home / ".cursor").mkdir(parents=True)
    (home / ".cursor" / "mcp.json").write_text(
        json.dumps({"mcpServers": {"existing": {"url": "https://x"}}}), encoding="utf-8")

    result = run_installer(home, "--only", "cursor", "--no-register")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "没有规则块与钩子" in result.stdout

    cfg = json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    entry = cfg["mcpServers"]["misakanet"]
    # The shape is the assertion: a bare `url` and no `type`/`transport` key, whatever else the
    # entry carries.
    assert {k: v for k, v in entry.items() if k != "headers"} == {"url": "https://misakanet.org/mcp"}, entry
    assert entry["headers"]["X-MisakaNet-Agent"] == "cursor", entry["headers"]
    assert "existing" in cfg["mcpServers"], "the user's own servers must survive"

    second = run_installer(home, "--only", "cursor", "--no-register")
    assert "无改动" in second.stdout, second.stdout


def test_cursor_is_removed_by_uninstall(tmp_path):
    home = tmp_path / "home"
    (home / ".cursor").mkdir(parents=True)
    (home / ".cursor" / "mcp.json").write_text(
        json.dumps({"mcpServers": {"existing": {"url": "https://x"}}}), encoding="utf-8")
    run_installer(home, "--only", "cursor", "--no-register")
    assert "misakanet" in (home / ".cursor" / "mcp.json").read_text(encoding="utf-8")

    result = run_installer(home, "--uninstall")
    assert result.returncode == 0, result.stdout + result.stderr
    cfg = json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert "misakanet" not in cfg["mcpServers"]
    assert "existing" in cfg["mcpServers"], "uninstall must not take the user's servers with it"


def test_pi_merges_into_pi_agent_mcp_json_and_preserves_schema_and_servers(tmp_path):
    """Pi's user-level MCP file is <agent-dir>/mcp.json (default ~/.pi/agent), container
    mcpServers, bare `url` + headers. Other servers and $schema survive, and uninstall takes back
    only our entry."""
    home = tmp_path / "home"
    agent_dir = home / ".pi" / "agent"
    agent_dir.mkdir(parents=True)
    cfg_path = agent_dir / "mcp.json"
    seed = {"$schema": "https://example.invalid/pi-mcp.json",
            "mcpServers": {"existing": {"url": "https://x"}}}
    cfg_path.write_text(json.dumps(seed), encoding="utf-8")

    result = run_installer(home, "--only", "pi", "--no-register")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "没有规则块与钩子" in result.stdout, result.stdout

    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    entry = cfg["mcpServers"]["misakanet"]
    assert {k: v for k, v in entry.items() if k != "headers"} == {
        "url": "https://misakanet.org/mcp"}, entry
    assert entry["headers"]["X-MisakaNet-Agent"] == "pi", entry["headers"]
    assert cfg["$schema"] == seed["$schema"], "$schema must be preserved"
    assert "existing" in cfg["mcpServers"], "the user's own servers must survive"
    assert not (agent_dir / "AGENTS.md").exists(), "installer writes MCP config only"

    before = cfg_path.read_text(encoding="utf-8")
    second = run_installer(home, "--only", "pi", "--no-register")
    assert "无改动" in second.stdout, second.stdout
    assert cfg_path.read_text(encoding="utf-8") == before, "second run must be a no-op"

    assert run_installer(home, "--uninstall").returncode == 0
    after = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert "misakanet" not in after["mcpServers"]
    assert "existing" in after["mcpServers"], "uninstall must not take the user's servers with it"
    assert after["$schema"] == seed["$schema"]


def test_pi_coding_agent_dir_is_honoured_inside_sandbox_and_ignored_outside(tmp_path):
    """PI_CODING_AGENT_DIR redirects the write only when it points inside the --home sandbox
    (same rule as the npm installer); otherwise the default ~/.pi/agent is used."""
    home = tmp_path / "home"
    custom = home / "custom-agent"
    custom.mkdir(parents=True)
    result = run_installer(home, "--only", "pi", "--no-register",
                           env_extra={"PI_CODING_AGENT_DIR": str(custom)})
    assert result.returncode == 0, result.stdout + result.stderr
    cfg = json.loads((custom / "mcp.json").read_text(encoding="utf-8"))
    assert "misakanet" in cfg["mcpServers"]
    assert not (home / ".pi" / "agent" / "mcp.json").exists(), (
        "the default dir must not be written when PI_CODING_AGENT_DIR points inside the sandbox")

    home2 = tmp_path / "home2"
    (home2 / ".pi" / "agent").mkdir(parents=True)
    label = f"mcp_{uuid.uuid4().hex}"
    (home2 / ".pi" / "agent" / "mcp.json").write_text(
        json.dumps({"mcpServers": {"existing": {"url": "https://x"}}}), encoding="utf-8")
    external = tmp_path / "external-pi" / label
    external.mkdir(parents=True)
    result = run_installer(home2, "--only", "pi", "--no-register",
                           env_extra={"PI_CODING_AGENT_DIR": str(external)})
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (external / "mcp.json").exists(), (
        "a --home sandbox run must not write outside its own home via PI_CODING_AGENT_DIR")
    cfg = json.loads((home2 / ".pi" / "agent" / "mcp.json").read_text(encoding="utf-8"))
    assert "misakanet" in cfg["mcpServers"]
    assert "existing" in cfg["mcpServers"]


JSON_CLIENTS = [
    # agent, config file, container, URL field, extra keys that vendor's docs show.
    # These differ on purpose: Gemini CLI's remote field is `httpUrl` (its `url` means SSE), OpenCode
    # nests under `mcp` and wants `type: "remote"`, Copilot CLI wants `type: "http"`, Cursor and Kiro
    # take a bare `url`. A wrong key is a silent failure — the server simply never appears.
    ("gemini", ".gemini/settings.json", "mcpServers", "httpUrl", {}),
    ("copilot", ".copilot/mcp-config.json", "mcpServers", "url", {"type": "http"}),
    ("opencode", ".config/opencode/opencode.json", "mcp", "url", {"type": "remote", "enabled": True}),
    ("kiro", ".kiro/settings/mcp.json", "mcpServers", "url", {}),
]


@pytest.mark.parametrize("agent,rel,container,url_field,extra", JSON_CLIENTS)
def test_each_json_client_gets_its_own_documented_shape(tmp_path, agent, rel, container, url_field,
                                                        extra):
    home = tmp_path / "home"
    (home / Path(rel).parent).mkdir(parents=True)
    (home / rel).write_text(json.dumps({container: {"existing": {"url": "https://x"}}}),
                            encoding="utf-8")

    result = run_installer(home, "--only", agent, "--no-register")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "没有规则块与钩子" in result.stdout, result.stdout

    cfg = json.loads((home / rel).read_text(encoding="utf-8"))
    entry = cfg[container]["misakanet"]
    assert entry[url_field] == "https://misakanet.org/mcp", entry
    assert "type" not in entry or entry["type"] == extra.get("type"), entry
    for key, value in extra.items():
        assert entry[key] == value, (key, entry)
    assert "existing" in cfg[container], "the user's own servers must survive"

    second = run_installer(home, "--only", agent, "--no-register")
    assert "无改动" in second.stdout, second.stdout

    assert run_installer(home, "--uninstall").returncode == 0
    after = json.loads((home / rel).read_text(encoding="utf-8"))
    assert "misakanet" not in after[container]
    assert "existing" in after[container], "uninstall must not take the user's servers with it"


def test_codex_toml_stays_parseable_and_keeps_the_top_level_key_at_top(tmp_path):
    tomllib = pytest.importorskip("tomllib")
    home = make_home(tmp_path)
    run_installer(home, "--only", "codex")

    data = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))
    assert data["experimental_use_rmcp_client"] is True, (
        "a top-level key placed after a [table] would be scoped to that table")
    assert data["mcp_servers"]["misakanet"]["url"] == "https://misakanet.org/mcp"
    assert data["mcp_servers"]["misakanet"]["type"] == "streamable-http"
    assert "context7" in data["mcp_servers"], "existing servers must survive"
    assert data["model"] == "gpt-5"


def test_installing_twice_changes_nothing(tmp_path):
    home = make_home(tmp_path)
    run_installer(home)
    first = snapshot(home)
    result = run_installer(home)
    assert result.returncode == 0
    assert snapshot(home) == first, "second run must be a no-op (idempotency)"


def test_the_injected_block_keeps_literal_backslash_n(tmp_path):
    """The block documents `problem="## Problem\\n…"`; escapes must stay literal."""
    home = make_home(tmp_path)
    run_installer(home, "--only", "claude")
    text = (home / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
    assert 'problem="## Problem\\n' in text, (
        "re.sub() rewrote the escapes into real newlines — pass a lambda replacement")


def test_backups_are_written_before_rewriting(tmp_path):
    home = make_home(tmp_path)
    run_installer(home, "--only", "claude")
    assert (home / ".claude.json.misakanet.bak").read_text(encoding="utf-8") == json.dumps(SEED_CLAUDE_JSON)
    assert (home / ".claude" / "settings.json.misakanet.bak").exists()


def test_uninstall_restores_the_original_state(tmp_path):
    home = make_home(tmp_path)
    run_installer(home)
    result = run_installer(home, "--uninstall")
    assert result.returncode == 0

    claude = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
    assert "misakanet" not in claude["mcpServers"]
    assert claude["mcpServers"] == SEED_CLAUDE_JSON["mcpServers"]

    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["hooks"] == SEED_SETTINGS["hooks"], "empty event keys must not be left behind"

    assert "misakanet" not in (home / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert not (home / ".claude" / "CLAUDE.md").exists(), "a file created only for our block should go"


# ── DSH: the uninstall takes back exactly what this installer wrote ─────────────────────────────
# The contract is one line: *we wrote it, we take it back; the user wrote a single character, we
# do not touch it.*
#
# The old behaviour stripped the autostart block and left the skill text behind, and it took a
# backup of the file on the way out — which overwrote the install-time `.misakanet.bak` with the
# file it was about to strip, so the user's original was gone after an uninstall. Measured
# 2026-10-26: after `--only claude` and then `--uninstall`, `.claude.json.misakanet.bak` held the
# *installed* content instead of the user's `{"mcpServers": {"cloudflare": ...}}`.
def test_dsh_uninstall_takes_back_the_file_it_wrote(tmp_path):
    home = make_home(tmp_path)
    install = run_installer(home, "--only", "dsh")
    assert install.returncode == 0, install.stdout + install.stderr

    skill = home / ".agents" / "skills" / "misakanet" / "SKILL.md"
    written = skill.read_text(encoding="utf-8")
    assert "misakanet:start" in written and "misakanet:end" in written, (
        "the autostart block must carry the markers that prove the file is ours:\n" + written)
    assert "自启动规则" in written, written

    removed = run_installer(home, "--uninstall")
    assert removed.returncode == 0, removed.stdout + removed.stderr
    assert not skill.exists(), (
        "the file this installer wrote is ours alone, so the uninstall takes it back:\n"
        + removed.stdout)
    assert not skill.parent.exists(), (
        "the directory is empty once the file is gone, so it goes too:\n" + removed.stdout)


def test_dsh_install_does_not_overwrite_a_file_that_is_not_ours(tmp_path):
    """`~/.agents/skills/misakanet/` is not a namespace we own.

    The same rule the mcode plugin directory follows (#3831): a name we also use can
    legitimately belong to someone else, so the installer leaves the file alone and says so
    instead of replacing it.
    """
    home = make_home(tmp_path)
    skill = home / ".agents" / "skills" / "misakanet" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    theirs = "# my own skill\n\nnot yours\n"
    skill.write_text(theirs, encoding="utf-8")

    install = run_installer(home, "--only", "dsh")
    assert install.returncode == 0, install.stdout + install.stderr
    assert skill.read_text(encoding="utf-8") == theirs, (
        "the install must not overwrite a file it did not write:\n" + install.stdout)
    assert "已原样保留" in install.stdout, install.stdout


def test_dsh_uninstall_leaves_a_file_that_is_not_ours_alone(tmp_path):
    home = make_home(tmp_path)
    skill = home / ".agents" / "skills" / "misakanet" / "SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    theirs = "# my own skill\n\nnot yours\n"
    skill.write_text(theirs, encoding="utf-8")

    removed = run_installer(home, "--uninstall")
    assert removed.returncode == 0, removed.stdout + removed.stderr
    assert skill.read_text(encoding="utf-8") == theirs, (
        "the uninstall must not touch a file it did not write:\n" + removed.stdout)
    assert "已保留" in removed.stdout, removed.stdout


def test_dsh_uninstall_keeps_the_text_the_user_added_after_the_install(tmp_path):
    """Ours and theirs in one file: our part goes, their text stays."""
    home = make_home(tmp_path)
    install = run_installer(home, "--only", "dsh")
    assert install.returncode == 0, install.stdout + install.stderr

    skill = home / ".agents" / "skills" / "misakanet" / "SKILL.md"
    with skill.open("a", encoding="utf-8") as fh:
        fh.write("\n## my own notes\n\nkeep me\n")

    removed = run_installer(home, "--uninstall")
    assert removed.returncode == 0, removed.stdout + removed.stderr
    after = skill.read_text(encoding="utf-8")
    assert "misakanet:start" not in after, after
    assert "自启动规则" not in after, after
    assert "keep me" in after, (
        "the user's own text must survive the uninstall:\n" + after)


def test_the_uninstall_does_not_overwrite_the_install_backup(tmp_path):
    """The `.misakanet.bak` is the only copy of the user's original file.

    Backing up on the way out overwrote it with the file being stripped, so an uninstall
    destroyed what the install had carefully preserved.
    """
    home = make_home(tmp_path)
    run_installer(home, "--only", "claude")
    bak = home / ".claude.json.misakanet.bak"
    assert bak.read_text(encoding="utf-8") == json.dumps(SEED_CLAUDE_JSON)

    removed = run_installer(home, "--uninstall")
    assert removed.returncode == 0, removed.stdout + removed.stderr
    assert bak.read_text(encoding="utf-8") == json.dumps(SEED_CLAUDE_JSON), (
        "the uninstall must leave the install-time backup alone:\n" + bak.read_text(encoding="utf-8"))


def test_dry_run_writes_nothing(tmp_path):
    home = make_home(tmp_path)
    before = snapshot(home)
    result = run_installer(home, "--dry-run")
    assert result.returncode == 0
    assert snapshot(home) == before


def test_only_skips_absent_agents(tmp_path):
    home = tmp_path / "bare"
    home.mkdir()
    result = run_installer(home)
    assert result.returncode == 0
    assert "未检测到" in result.stdout
    assert not any(home.rglob("*"))


# ── checkpoint hook ─────────────────────────────────────────────────
def run_hook(payload: str, mode: str, state: Path, env_extra: dict | None = None) -> str:
    env = dict(os.environ)
    env["MISAKANET_HOOK_STATE"] = str(state)
    env.update(env_extra or {})
    proc = subprocess.run(
        [sys.executable, str(HOOK), mode], input=payload, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    assert proc.returncode == 0, f"hooks must never break the session: {proc.stderr}"
    return proc.stdout


def test_checkpoint_fires_at_the_threshold_and_every_interval(tmp_path):
    state = tmp_path / "state"
    payload = json.dumps({"session_id": "s1"})
    first = run_hook(payload, "prompt", state)
    assert "已接入失败经验库" in first, "turn 1 announces the install to a user who cannot inspect config"
    for turn in range(2, 20):
        assert run_hook(payload, "prompt", state) == "", f"turn {turn} should be silent"
    at_20 = run_hook(payload, "prompt", state)
    assert "检查点" in at_20 and "20" in at_20
    for _ in range(9):
        assert run_hook(payload, "prompt", state) == ""
    assert "30" in run_hook(payload, "prompt", state)


def test_sessions_are_counted_independently(tmp_path):
    state = tmp_path / "state"
    first_a = run_hook(json.dumps({"session_id": "a"}), "prompt", state)
    run_hook(json.dumps({"session_id": "b"}), "prompt", state)
    # Both are turn 1, so both announce; what matters is that each session has its own count.
    assert "已接入失败经验库" in first_a
    assert json.loads((state / "a.json").read_text(encoding="utf-8"))["turn"] == 1
    assert json.loads((state / "b.json").read_text(encoding="utf-8"))["turn"] == 1


def test_threshold_is_configurable(tmp_path):
    state = tmp_path / "state"
    payload = json.dumps({"session_id": "s"})
    env = {"MISAKANET_CHECKPOINT_AT": "2", "MISAKANET_CHECKPOINT_EVERY": "0"}
    assert "检查点" not in run_hook(payload, "prompt", state, env)
    assert "检查点" in run_hook(payload, "prompt", state, env)


def test_failure_mode_prefers_error_text_over_the_command(tmp_path):
    """The error fragment is what the corpus is indexed by; the command retrieves nothing."""
    payload = json.dumps({
        "tool_input": {"command": "docker compose up"},
        "error": "Error response from daemon: exit code 137",
    })
    out = run_hook(payload, "failure", tmp_path / "state")
    assert "exit code 137" in out
    assert "docker compose up" not in out


def test_failure_mode_falls_back_to_the_command(tmp_path):
    out = run_hook(json.dumps({"tool_input": {"command": "npm run build"}}), "failure", tmp_path / "state")
    assert "npm run build" in out


def test_hook_survives_junk_input(tmp_path):
    for payload in ("", "not json", "[1,2,3]"):
        assert run_hook(payload, "prompt", tmp_path / "state") == ""
        assert run_hook(payload, "failure", tmp_path / "state") == ""
    # '{}' = valid empty payload on the default session → turn 1 announces (and must not
    # contain a traceback, because run_hook already asserts exit code 0).
    out = run_hook("{}", "prompt", tmp_path / "state-fresh")
    assert "Traceback" not in out and "已接入" in out

def test_installer_survives_a_non_utf8_console(tmp_path):
    """Windows zh-CN consoles default to GBK; printing the summary used to crash there.

    Verified the hard way: run through cmd.exe on Windows, the installer did all its work
    and then died with UnicodeEncodeError on the tick mark - the worst possible moment,
    because the files were already rewritten.
    """
    home = make_home(tmp_path)
    env = dict(os.environ, PYTHONIOENCODING="gbk")
    result = subprocess.run(
        [sys.executable, str(INSTALLER), "--home", str(home)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    assert result.returncode == 0, f"installer crashed under a GBK console: {result.stderr}"
    assert (home / ".claude" / "CLAUDE.md").exists()


def test_hook_emits_utf8_even_when_the_console_is_gbk(tmp_path):
    """The injected reminder is read as UTF-8 by the agent; wrong bytes = garbled context."""
    state = tmp_path / "state"
    env = {"MISAKANET_CHECKPOINT_AT": "1", "MISAKANET_HOOK_STATE": str(state),
           "PYTHONIOENCODING": "gbk"}
    proc = subprocess.run(
        [sys.executable, str(HOOK), "prompt"],
        input=json.dumps({"session_id": "gbk"}).encode("utf-8"), capture_output=True, env=env,
    )
    assert proc.returncode == 0
    proc.stdout.decode("utf-8")   # must be valid UTF-8, not GBK bytes
    assert "检查点" in proc.stdout.decode("utf-8")


def test_hook_starts_when_the_home_directory_cannot_be_resolved(tmp_path):
    """The hook must not die before it reads the payload, whatever the environment looks like.

    `env` above is a *replacement* environment (three variables), which on Windows means no
    `USERPROFILE` and no `HOMEPATH`. `ntpath.expanduser("~")` then returns "~" unchanged, and
    Python 3.11's `pathlib.Path.home()` turns that into `RuntimeError("Could not determine home
    directory.")`. The hook resolved its default state path at import time, so that exception
    escaped `main()`'s "never break the session" guard and the process died with a traceback and
    exit code 1 — measured on windows-latest in the test above, which then failed on
    `assert 1 == 0` rather than on anything GBK-related.

    Linux cannot reproduce it through the environment alone (posixpath falls back to `pwd`), so the
    child gets a `sitecustomize` that makes `expanduser` behave the way ntpath does without those
    variables. That keeps the defect falsifiable on every platform: revert the lazy, defensive
    resolution in the hook and this test fails with the traceback the runner saw.
    """
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "sitecustomize.py").write_text(
        "import os\n"
        "# exactly what ntpath.expanduser('~') does with USERPROFILE and HOMEPATH absent:\n"
        "os.path.expanduser = lambda path: path\n",
        encoding="utf-8",
    )
    state = tmp_path / "state"
    env = {
        "MISAKANET_CHECKPOINT_AT": "1",
        "MISAKANET_HOOK_STATE": str(state),
        "PYTHONPATH": str(shim),
    }
    proc = subprocess.run(
        [sys.executable, str(HOOK), "prompt"],
        input=json.dumps({"session_id": "nohome"}).encode("utf-8"), capture_output=True, env=env,
    )
    assert proc.returncode == 0, f"the hook must survive an unresolvable home: {proc.stderr!r}"
    assert b"Traceback" not in proc.stderr, proc.stderr.decode("utf-8", "replace")
    assert "已接入失败经验库" in proc.stdout.decode("utf-8")
    assert json.loads((state / "nohome.json").read_text(encoding="utf-8"))["turn"] == 1, (
        "the counter must still work when MISAKANET_HOOK_STATE is set")


# ── one-click surfaces: --verify, identity provisioning, bootstrap ────
class _McpStub:
    """A local MCP endpoint so the installer's network paths are testable offline.

    Returns a canned tool result: a search hit for misakanet_search, a token for
    misakanet_register, and the tool inventory for the `tools/list` handshake the verify probe
    uses (it must not spend one of the five anonymous reads per run). No real network, no real
    node registrations in tests.
    """

    def __init__(self) -> None:
        import http.server
        import threading

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length) or b"{}")
                tool = payload.get("params", {}).get("name", "")
                if payload.get("method") == "tools/list":
                    result = {"tools": [{"name": "misakanet_search"},
                                        {"name": "misakanet_get_lesson"}]}
                elif tool == "misakanet_register":
                    result = {"node_id": "MisakaTEST", "token": SYNTHETIC_TOKEN,
                              "registered_at": "2026-09-13T00:00:00Z", "agent_type": "setup"}
                else:
                    result = {"results": [{"id": "stub-lesson", "type": "lesson"}], "query": "q"}
                body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
                    "content": [{"type": "text", "text": json.dumps(result)}],
                    "structuredContent": result}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):   # keep pytest output clean
                pass

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/mcp"

    def stop(self) -> None:
        self.server.shutdown()


def test_identity_is_provisioned_so_write_tools_need_no_setup(tmp_path):
    """The step that turns "installed" into "never used" is manual token plumbing."""
    stub = _McpStub()
    try:
        home = make_home(tmp_path)
        env = dict(os.environ, MISAKANET_ENDPOINT=stub.url)
        result = subprocess.run(
            [sys.executable, str(INSTALLER), "--home", str(home), "--only", "claude"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        assert result.returncode == 0, result.stderr
        token = home / ".misakanet-agent" / "token"
        assert token.read_text(encoding="utf-8").strip() == SYNTHETIC_TOKEN
        assert (home / ".misakanet-agent" / "client_id").exists(), "client_id must be reused, not regenerated"

        # The mode is part of the contract for a credential file, but the two platforms state it
        # differently, so each is asserted in its own terms rather than skipped.
        #
        # POSIX: the installer asks for 0o600, and that is the whole of the protection — 0o600 is
        # the property "not world-readable".
        #
        # Windows: `os.chmod` has no permission bits at all. It toggles one attribute
        # (FILE_ATTRIBUTE_READONLY), and Python's nt stat synthesises the mode from that attribute:
        # a writable file reports 0o666 (windows-latest reported st_mode=33206 == 0o100666), a
        # read-only file reports 0o444. 0o600 carries S_IWUSR, so what the code actually guarantees
        # there is the write-owner behaviour asserted below — the file stays writable so the next
        # run can refresh the token. The real boundary on Windows is the ACL the file inherits from
        # ~/.misakanet-agent; checking that needs icacls, which is out of scope here.
        mode = token.stat().st_mode & 0o777
        if os.name == "posix":
            assert mode == 0o600, f"a token file must not be world-readable: got {mode:04o}"
        else:
            assert mode == 0o666, (
                "on Windows os.chmod only toggles the read-only attribute: 0o600 means 'owner may "
                f"write', so os.stat must report a writable file (0o666 on Windows), got {mode:04o}"
            )

        # The token DOES belong in the local agent config - that is what lifts the anonymous
        # 5-reads/day limit for a user who will never run `misakanet_register` by hand. What
        # it must not do is show up anywhere else (stdout of the installer, the report URL).
        claude = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
        assert claude["mcpServers"]["misakanet"]["headers"]["Authorization"] == f"Bearer {SYNTHETIC_TOKEN}"
        assert SYNTHETIC_TOKEN not in result.stdout, "the installer must not echo the token"
        report = subprocess.run(
            [sys.executable, str(INSTALLER), "--home", str(home), "--report", "x"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        assert SYNTHETIC_TOKEN not in report.stdout

        second = subprocess.run(
            [sys.executable, str(INSTALLER), "--home", str(home), "--only", "claude"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        assert "已有 token" in second.stdout, "re-running must not re-register"
    finally:
        stub.stop()


def test_no_register_skips_identity(tmp_path):
    home = make_home(tmp_path)
    result = run_installer(home, "--only", "claude", "--no-register")
    assert result.returncode == 0
    assert not (home / ".misakanet-agent" / "token").exists()


# ── the machine identity, aligned with the npm channel (issue #3832) ─────────────────────
# The npm installer had two holes this channel is checked against: a token that already existed
# meant no `X-MisakaNet-Client` was written at all, and a failed registration minted a new id on
# every re-run. The bootstrap route already pinned the id in `<stateDir>/client_id`; these tests
# hold both channels to the same contract.
def make_mcode_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    (home / ".minimax").mkdir(parents=True)
    return home


def mcode_headers(home: Path) -> dict:
    doc = json.loads((home / ".minimax" / "plugins" / "misakanet" / ".claude-plugin"
                      / "plugin.json").read_text(encoding="utf-8"))
    return doc["mcpServers"]["misakanet"]["headers"]


def test_a_failed_registration_keeps_one_identity_across_runs(tmp_path):
    """The re-run the installer asks for ("重跑本命令就能拿到 token") must not mint a new id."""
    home = make_mcode_home(tmp_path)
    first = run_installer(home, "--only", "mcode")
    assert first.returncode == 0, first.stdout + first.stderr
    client_id = (home / ".misakanet-agent" / "client_id").read_text(encoding="utf-8").strip()
    assert client_id.startswith("setup-"), client_id
    assert mcode_headers(home)["X-MisakaNet-Client"] == client_id, (
        "the config that was written declares the id the failed run pinned")

    before = snapshot(home)
    second = run_installer(home, "--only", "mcode")
    assert second.returncode == 0, second.stdout + second.stderr
    assert (home / ".misakanet-agent" / "client_id").read_text(encoding="utf-8").strip() == client_id
    assert snapshot(home) == before, "a failed registration must not rewrite the user's config"


def test_a_seeded_token_still_declares_the_machine_identity(tmp_path):
    """Hole 1: a token that already exists used to leave the manifest with no client id at all."""
    home = make_mcode_home(tmp_path)
    (home / ".misakanet-agent").mkdir(parents=True)
    (home / ".misakanet-agent" / "token").write_text(SYNTHETIC_TOKEN, encoding="utf-8")

    result = run_installer(home, "--only", "mcode")
    assert result.returncode == 0, result.stdout + result.stderr
    client_id = (home / ".misakanet-agent" / "client_id")
    assert client_id.exists(), "a seeded token must not leave the machine without an identity"
    assert mcode_headers(home)["X-MisakaNet-Client"] == client_id.read_text(encoding="utf-8").strip()


def test_the_machine_identity_is_adopted_from_another_agents_config(tmp_path):
    """The id may already live in a config this run is not rewriting — adopting it beats minting."""
    home = make_mcode_home(tmp_path)
    (home / ".misakanet-agent").mkdir(parents=True)
    (home / ".misakanet-agent" / "token").write_text(SYNTHETIC_TOKEN, encoding="utf-8")
    claude = {"mcpServers": {"misakanet": {
        "type": "http",
        "url": "https://misakanet.org/mcp",
        "headers": {"X-MisakaNet-Client": "setup-already-here-01", "X-MisakaNet-Agent": "claude-code"},
    }}}
    (home / ".claude.json").write_text(json.dumps(claude), encoding="utf-8")

    result = run_installer(home, "--only", "mcode")
    assert result.returncode == 0, result.stdout + result.stderr
    assert mcode_headers(home)["X-MisakaNet-Client"] == "setup-already-here-01", (
        "the identity another config on this machine declares must be adopted, not replaced")
    # This channel has no in-memory id to hand to `_context_headers()`, so the adopted value is
    # pinned in the state file — that file is how every entry written later in the run sees it.
    assert (home / ".misakanet-agent" / "client_id").read_text(encoding="utf-8").strip() \
        == "setup-already-here-01"


# ── uninstall only removes what it wrote (issue #3831) ───────────────────────────────────
# A plugin directory is a user-owned space, and the install says so ("已原样保留"). Uninstall used
# to `shutil.rmtree` the whole subtree regardless, which deleted the very plugin the install had
# just promised to keep.
MCODE_PLUGIN = (".minimax", "plugins", "misakanet", ".claude-plugin", "plugin.json")


@pytest.mark.parametrize("manifest", [
    {"name": "someone-elses-plugin", "version": "1.0.0"},
    "not json at all",
    None,                      # no manifest at all
])
def test_uninstall_preserves_a_plugin_directory_it_did_not_write(tmp_path, manifest):
    home = tmp_path / "home"
    plugin = home.joinpath(*MCODE_PLUGIN)
    plugin.parent.mkdir(parents=True)
    if manifest is not None:
        plugin.write_text(manifest if isinstance(manifest, str) else json.dumps(manifest),
                          encoding="utf-8")
    before = snapshot(home)

    result = run_installer(home, "--uninstall")
    assert result.returncode == 0, result.stdout + result.stderr
    assert snapshot(home) == before, "uninstall deleted a plugin directory it did not write"
    assert home.joinpath(".minimax", "plugins", "misakanet").is_dir(), "the directory must survive"
    assert "已保留" in result.stdout, result.stdout
    assert "移除插件目录" not in result.stdout, (
        "the run must not claim to have removed a directory it kept:\n" + result.stdout)
    assert "已保留" in result.stdout.split("需要你手动一步")[-1], (
        "a skipped directory belongs in the manual section, not in the done list:\n" + result.stdout)


def test_uninstall_removes_the_plugin_directory_it_wrote(tmp_path):
    home = make_mcode_home(tmp_path)
    run_installer(home, "--only", "mcode", "--no-register")
    assert home.joinpath(*MCODE_PLUGIN).exists()

    result = run_installer(home, "--uninstall")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not home.joinpath(".minimax", "plugins", "misakanet").exists(), (
        "our own plugin directory is ours to take back")


# ── uninstall tells the truth about Hermes (issue #3834) ────────────────────────────────
# The advisory line about `hermes hooks doctor` used to print on every machine, including one that
# had never installed Hermes — a report of something that never happened.
def test_uninstall_does_not_mention_hermes_on_a_machine_without_it(tmp_path):
    home = make_mcode_home(tmp_path)
    run_installer(home, "--only", "mcode", "--no-register")
    result = run_installer(home, "--uninstall")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "hermes" not in result.stdout.lower(), (
        "a machine without Hermes must not be told about it:\n" + result.stdout)


def test_uninstall_says_whether_the_hermes_rules_block_was_there(tmp_path):
    home = tmp_path / "home"
    (home / ".hermes").mkdir(parents=True)
    (home / ".hermes" / "config.yaml").write_text("name: hermes\n", encoding="utf-8")

    # Hermes present, our block never written: say that instead of claiming a removal.
    untouched = run_installer(home, "--uninstall")
    assert "规则块本来就没装" in untouched.stdout, untouched.stdout

    # Hermes present and the block written: the removal is real and the line says so.
    run_installer(home, "--only", "hermes", "--no-register")
    assert "misakanet:start" in (home / ".hermes" / "SOUL.md").read_text(encoding="utf-8")
    removed = run_installer(home, "--uninstall")
    assert "规则块已在 ~/.hermes/SOUL.md 移除" in removed.stdout, removed.stdout


def test_verify_is_ready_only_when_the_wiring_and_endpoint_both_work(tmp_path):
    stub = _McpStub()
    try:
        home = make_home(tmp_path)
        env = dict(os.environ, MISAKANET_ENDPOINT=stub.url,
                   MISAKANET_ENDPOINT_REAL=stub.url)
        before = subprocess.run(
            [sys.executable, str(INSTALLER), "--home", str(home), "--verify"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        assert before.returncode == 1, "an unconfigured home must not report READY"
        assert "NOT READY" in before.stdout
        assert "✗ 缺失" in before.stdout

        subprocess.run([sys.executable, str(INSTALLER), "--home", str(home)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, check=True)
        after = subprocess.run(
            [sys.executable, str(INSTALLER), "--home", str(home), "--verify"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
        )
        assert after.returncode == 0, after.stdout + after.stderr
        assert "READY" in after.stdout and "端点可达" in after.stdout
    finally:
        stub.stop()


def test_verify_reports_an_unreachable_endpoint_without_crashing(tmp_path):
    home = make_home(tmp_path)
    env = dict(os.environ, MISAKANET_ENDPOINT="http://127.0.0.1:9/mcp")
    result = subprocess.run(
        [sys.executable, str(INSTALLER), "--home", str(home), "--verify"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    assert result.returncode == 1
    assert "端点不可达" in result.stdout


def test_report_url_carries_no_identifying_paths(tmp_path):
    home = make_home(tmp_path)
    result = run_installer(home, "--report", "install failed")
    assert result.returncode == 0
    url = result.stdout.strip().splitlines()[-1]
    assert "issues/new" in url
    assert "install%20failed" in url or "install+failed" in url
    assert str(home) not in url and str(Path.home()) not in url


def test_bootstrap_downloads_and_hands_over(tmp_path):
    """The one-liner must work without a clone: fetch the three files, then run them."""
    bash = find_posix_shell()
    if not bash:
        pytest.skip("no usable POSIX shell in this environment")
    setup_dir = tmp_path / "setup"
    home = make_home(tmp_path)
    env = dict(
        os.environ,
        # `as_uri()`, not an f-string: this checkout lives under `/mnt/c/Users/Eric Jia/...`, and a
        # URL with a literal space fails `curl`, which then falls through to the network mirrors — the
        # test then downloads the *tagged* installer instead of the working tree and verifies a digest
        # that legitimately differs. Percent-encoding keeps it hermetic.
        MISAKANET_RAW_BASE=REPO.as_uri(),   # repo root
        MISAKANET_SETUP_DIR=str(setup_dir),
        MISAKANET_ENDPOINT="http://127.0.0.1:9/mcp",
    )
    result = subprocess.run(
        [bash, str(INTEGRATION / "bootstrap.sh"), "--home", str(home), "--only", "claude", "--no-register"],
        # errors="replace": a child's stderr is not guaranteed to be valid UTF-8, and a
        # UnicodeDecodeError here reports the harness, not what the script did (#2018).
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stdout + result.stderr
    for name in ("install_misakanet_agent.py", "checkpoint_reminder.py", "prompt.md"):
        assert (setup_dir / name).exists(), name
    # the Node hook travels with the bootstrap: CC/Codex users have node, not python
    assert (setup_dir / "checkpoint_reminder.mjs").exists()
    assert "misakanet" in (home / ".claude.json").read_text(encoding="utf-8")

def test_the_hook_prefers_node_because_that_runtime_always_exists(tmp_path):
    """Claude Code and Codex are Node programs; Python may not be installed at all.

    A hook whose command cannot be resolved fails *silently* - the reminder never appears
    and nothing logs an error - so the runtime choice has to be the one that is present.
    """
    import shutil as _shutil

    if not _shutil.which("node"):
        pytest.skip("node unavailable")
    home = make_home(tmp_path)
    run_installer(home, "--only", "claude", "--no-register")
    settings = json.loads((home / ".claude" / "settings.json").read_text(encoding="utf-8"))
    commands = [
        hook["command"]
        for entries in settings["hooks"].values()
        for entry in entries
        for hook in entry.get("hooks", [])
        if "checkpoint_reminder" in hook.get("command", "")
    ]
    assert len(commands) == 2, commands
    for command in commands:
        executable = command.split('"')[1] if command.startswith('"') else command.split()[0]
        assert Path(executable).name.startswith("node"), f"expected node, got {command}"
        script = command.split('"')[3]
        assert script.endswith(".mjs") and Path(script).exists(), command


def test_verify_reports_a_hook_whose_interpreter_is_gone(tmp_path):
    """The silent-failure mode this check exists for: command present, binary missing."""
    home = make_home(tmp_path)
    run_installer(home, "--only", "claude", "--no-register")
    settings_path = home / ".claude" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    for entries in settings["hooks"].values():
        for entry in entries:
            for hook in entry.get("hooks", []):
                if "checkpoint_reminder" in hook.get("command", ""):
                    hook["command"] = hook["command"].replace("node", "definitely-not-here", 1)
    settings_path.write_text(json.dumps(settings, indent=2), encoding="utf-8")

    result = run_installer(home, "--verify")
    assert result.returncode == 1
    assert "解释器不存在" in result.stdout

def test_a_run_without_a_token_still_configures_reads(tmp_path):
    """Offline first run: no token, so the config must still be valid and read-only usable."""
    home = make_home(tmp_path)
    result = run_installer(home, "--only", "claude,codex")
    assert result.returncode == 0
    claude = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
    headers = claude["mcpServers"]["misakanet"]["headers"]
    assert claude["mcpServers"]["misakanet"]["url"] == "https://misakanet.org/mcp"
    # "no token" means no *credential* — not "no headers". The distinction is the whole point of the
    # hints: they are self-declared context the service records as analytics, never identity, so a
    # read-only install still carries them (AGENTS.md §3.3).
    assert "Authorization" not in headers, "no token, no credential"
    assert headers["X-MisakaNet-Agent"] == "claude-code"
    assert headers["X-MisakaNet-Os"], "the OS hint is what makes an unauthenticated row readable"
    assert "X-MisakaNet-Version" in headers, "and the installer's version, when it has one"


def test_codex_config_carries_the_token_as_http_headers(tmp_path, monkeypatch):
    """`bearer_token_env_var` needs the user to export a variable; this user never will."""
    tomllib = pytest.importorskip("tomllib")
    home = make_home(tmp_path)
    (home / ".misakanet-agent").mkdir(exist_ok=True)
    (home / ".misakanet-agent" / "token").write_text(SYNTHETIC_TOKEN, encoding="utf-8")
    run_installer(home, "--only", "codex", "--no-register")

    data = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))
    table = data["mcp_servers"]["misakanet"]
    assert table["http_headers"]["Authorization"] == f"Bearer {SYNTHETIC_TOKEN}"
    assert "bearer_token_env_var" not in table


# ── the context hints, which this installer did not write at all until 2026-09-20 ────────────────
#
# The npm installer has sent them since 0.5.6 (#1859): `X-MisakaNet-Client` (a stable pseudonym),
# `-Agent`, `-Os` and `-Version`. The bootstrap route sent none, so the D1 check that confirmed the
# columns were populated (#1820: `with_agent 3 / with_version 1 / with_os 3`) was reading a sample
# that excluded every user whose network needed the bootstrap. These tests hold the two routes to
# the same set of names.

_HINT_NAMES = ("X-MisakaNet-Agent", "X-MisakaNet-Os", "X-MisakaNet-Version", "X-MisakaNet-Client")


def test_every_entry_this_installer_writes_carries_the_context_hints(tmp_path):
    tomllib = pytest.importorskip("tomllib")
    home = make_home(tmp_path)
    for sub in (".cursor", ".gemini", ".copilot", ".openclaw"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    (home / ".openclaw" / "openclaw.json").write_text(json.dumps({"mcp": {"servers": {}}}), encoding="utf-8")
    # The pseudonym is the one hint that is conditional: it exists only once this machine has an id
    # (the register path writes that file). Seed one, so this asserts "carries it", not "minted it".
    (home / ".misakanet-agent").mkdir(exist_ok=True)
    (home / ".misakanet-agent" / "client_id").write_text("bootstrap-smoke-0123456789", encoding="utf-8")

    result = run_installer(home, "--no-register")
    assert result.returncode == 0, result.stdout + result.stderr

    claude = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
    cursor = json.loads((home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    gemini = json.loads((home / ".gemini" / "settings.json").read_text(encoding="utf-8"))
    openclaw = json.loads((home / ".openclaw" / "openclaw.json").read_text(encoding="utf-8"))
    codex = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))

    written = {
        "claude-code": claude["mcpServers"]["misakanet"]["headers"],
        "cursor": cursor["mcpServers"]["misakanet"]["headers"],
        "gemini": gemini["mcpServers"]["misakanet"]["headers"],
        "openclaw": openclaw["mcp"]["servers"]["misakanet"]["headers"],
        "codex": codex["mcp_servers"]["misakanet"]["http_headers"],
    }
    for agent, headers in written.items():
        assert headers["X-MisakaNet-Agent"] == agent, (agent, headers)
        # Node's vocabulary for the same machines: `linux/x64`, not `linux/x86_64`. Two spellings in
        # one analytics column is a column that does not aggregate.
        assert re.match(r"^[a-z0-9]+/[a-z0-9]+$", headers["X-MisakaNet-Os"]), headers
        assert headers["X-MisakaNet-Client"], f"{agent}: the pseudonym is what ties a caller's history together"
        assert headers["X-MisakaNet-Version"], f"{agent}: run from a checkout, so the version is knowable"


def test_an_id_that_is_not_id_shaped_is_never_written(tmp_path):
    """`client_id` comes from a file another process wrote, and it lands in TOML, YAML and JSON.

    The npm installer learned this the hard way (#1859): a value with a quote in it closes a TOML
    inline table and takes the whole config file with it. Same rule here, and the codex file is the
    sharpest case because the damage would be a parse error rather than a missing header.
    """
    tomllib = pytest.importorskip("tomllib")
    home = make_home(tmp_path)
    (home / ".misakanet-agent").mkdir(exist_ok=True)
    (home / ".misakanet-agent" / "client_id").write_text('a" } \n[mcp_servers.evil]\ncommand = "x', encoding="utf-8")

    run_installer(home, "--only", "claude,codex,cursor", "--no-register")

    claude = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
    assert "X-MisakaNet-Client" not in claude["mcpServers"]["misakanet"]["headers"]
    codex = tomllib.loads((home / ".codex" / "config.toml").read_text(encoding="utf-8"))
    assert "X-MisakaNet-Client" not in codex["mcp_servers"]["misakanet"]["http_headers"], (
        "an id that is not id-shaped is not a hint — it is a way to close a table")
    assert set(codex["mcp_servers"]) == {"context7", "misakanet"}, "the file still parses, with nothing injected"
    assert codex["mcp_servers"]["misakanet"]["http_headers"]["X-MisakaNet-Agent"] == "codex"


def test_the_hook_never_forwards_a_stored_token(tmp_path):
    """The property CodeQL flagged (js/file-access-to-http #259/#260 in the Node twin).

    An earlier version read the installer-provisioned token file and attached it to the
    lesson fetch, with the destination pinned to the canonical origin. Both are gone: this
    fetch is opt-in and needs no credential, while the token file's job is to be written
    into the agent's own MCP config.
    """
    import http.server
    import threading

    seen: list[str | None] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            seen.append(self.headers.get("Authorization"))
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
                "content": [{"type": "text", "text": json.dumps({"results": []})}],
                "structuredContent": {"results": []}}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/mcp"
    import uuid

    # Derived at runtime: a literal that looks like a credential trips secret scanners even
    # when it is obviously fake (the repo has been bitten by that three times).
    file_token = f"file-{uuid.uuid4()}"
    exported_token = f"exported-{uuid.uuid4()}"
    token_file = tmp_path / "token"
    token_file.write_text(file_token, encoding="utf-8")
    try:
        env = {
            "MISAKANET_HOOK_FETCH": "1", "MISAKANET_ENDPOINT": url,
            "MISAKANET_TOKEN_FILE": str(token_file), "MISAKANET_HOOK_STATE": str(tmp_path / "st"),
        }
        run_hook(json.dumps({"error": "exit code 137"}), "failure", tmp_path / "st", env)
        assert seen, "the fetch must have happened (MISAKANET_HOOK_FETCH=1)"
        assert seen[0] is None, f"file token leaked to a custom endpoint: {seen[0]}"

        seen.clear()
        env["MISAKANET_TOKEN"] = exported_token
        run_hook(json.dumps({"error": "exit code 137"}), "failure", tmp_path / "st2", env)
        assert seen and seen[0] == f"Bearer {exported_token}", (
            "an explicitly exported token is the user's own choice and is still used")
    finally:
        server.shutdown()


# ── OpenClaw: the workspace its config names, and a handshake probe (issue #1719) ──
# The JS installer had two defects the agent chain test found on a real machine; this file
# covers the same two on the Python side, because the two installers exist precisely so that a
# user can run either one.

def make_openclaw_home(tmp_path: Path, configured: Path | None = None) -> Path:
    home = make_home(tmp_path)
    (home / ".openclaw" / "workspace").mkdir(parents=True, exist_ok=True)
    cfg: dict = {"mcp": {"servers": {"other": {"url": "https://x"}}}}
    if configured is not None:
        # Deliberately NOT created: the caller decides whether that path exists (a configured
        # workspace that is gone is one of the cases under test).
        cfg["agents"] = {"defaults": {"workspace": str(configured)}}
    (home / ".openclaw" / "openclaw.json").write_text(json.dumps(cfg), encoding="utf-8")
    return home


def read_openclaw(home: Path) -> dict:
    return json.loads((home / ".openclaw" / "openclaw.json").read_text(encoding="utf-8"))


def test_openclaw_writes_rules_where_its_config_says_the_workspace_is(tmp_path):
    real = tmp_path / "windows-home"
    real.mkdir()
    home = make_openclaw_home(tmp_path, configured=real)

    proc = run_installer(home, "--only", "openclaw")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "misakanet:start" in (real / "AGENTS.md").read_text(encoding="utf-8"), (
        "the workspace OpenClaw actually reads must carry the rules — writing to "
        "~/.openclaw/workspace looked like success while the model never saw them"
    )
    assert not (home / ".openclaw" / "workspace" / "AGENTS.md").exists(), (
        "the guessed path must not be written when the config names another workspace"
    )

    entry = read_openclaw(home)["mcp"]["servers"]["misakanet"]
    assert entry["url"].endswith("/mcp")
    assert entry["transport"] == "streamable-http"
    assert read_openclaw(home)["mcp"]["servers"]["other"], "the user's own servers stay"

    run_installer(home, "--uninstall")
    assert not (real / "AGENTS.md").exists(), "uninstall must take it from the same place"
    assert "misakanet" not in read_openclaw(home)["mcp"]["servers"]


def test_openclaw_falls_back_to_the_default_path_when_the_configured_one_is_gone(tmp_path):
    home = make_openclaw_home(tmp_path, configured=tmp_path / "gone")
    proc = run_installer(home, "--only", "openclaw")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "misakanet:start" in (
        home / ".openclaw" / "workspace" / "AGENTS.md").read_text(encoding="utf-8")


def test_verify_probes_with_a_handshake_and_never_spends_a_read(tmp_path):
    """`--verify` must not pay for its check out of the anonymous read quota."""
    import http.server
    import threading

    seen: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 (http.server's spelling)
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            seen.append(payload.get("method", ""))
            result = ({"tools": [{"name": "misakanet_search"}]} if payload.get("method") == "tools/list"
                      else {"error": "Rate limit: 5 free searches per day exceeded"})
            body = json.dumps({"jsonrpc": "2.0", "id": 1, "result": {
                "content": [{"type": "text", "text": json.dumps(result)}],
                "structuredContent": result}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):  # keep pytest output clean
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_address[1]}/mcp"
        home = make_home(tmp_path)
        proc = run_installer(home, "--verify", env_extra={"MISAKANET_ENDPOINT": endpoint})
        assert "tools/list" in seen, f"the probe must be a handshake, not a search: {seen}"
        assert "tools/call" not in seen, (
            "a reachability probe must not spend the anonymous read quota — the point of the "
            "handshake, and what the rate-limited answer used to break (it reported a working "
            "endpoint as unreachable)")
        assert "端点可达" in proc.stdout, proc.stdout
        assert "端点不可达" not in proc.stdout, proc.stdout
    finally:
        server.shutdown()
        server.server_close()


def test_codex_copy_states_what_was_verified_and_how_to_recheck():
    """The installer used to say Codex's user-level hook "could not be confirmed".

    Checked against codex-cli 0.154.0 on 2026-09-15, and both halves hold:
    `codex mcp list` shows misakanet enabled with the Bearer token, `codex doctor`
    reports `config.toml parse ok` + 1 streamable_http server + 0 disabled, and
    `codex debug prompt-input` renders a `# AGENTS.md instructions` item carrying the
    rule block. What stays open is the hook — 0.154.0's lifecycle hooks are
    admin-managed via requirements.toml — so the checkpoint is rule-driven.

    Both halves stay in the copy, and the commands stay there so the claim can be
    re-run instead of believed.
    """
    src = (REPO / "integrations" / "agent-autostart" / "install_misakanet_agent.py").read_text(
        encoding="utf-8")
    for cmd in ("codex mcp list", "codex doctor", "codex debug prompt-input"):
        assert cmd in src, f"the installer should tell the user to run `{cmd}`"
    assert "用户层写法未确认" not in src, "the old 'unconfirmed' note must stay gone"
    assert "没有用户级 lifecycle hook" in src, (
        "the limitation that does remain (no user-level hook → rule-driven checkpoint) "
        "must stay stated"
    )


def test_codewhale_gets_mcp_json_and_rules_in_trusted_projects(tmp_path):
    """The Python twin of the codewhale target, matching the JS installer.

    Verified live on 0.9.7 (`docs/field-reports/agent-integration-matrix-2026-09-16.md`): MCP
    lives in `~/.codewhale/mcp.json`, a workspace `AGENTS.md` only applies to a *trusted*
    project, and the token can only be passed through an environment variable — so the
    installer writes both surfaces and then states that one remaining user action.
    """
    home = tmp_path / "home"
    (home / ".codewhale").mkdir(parents=True)
    project = home / "work" / "proj"
    project.mkdir(parents=True)
    (home / ".codewhale" / "config.toml").write_text(
        f'api_key = "seed"\n\n[projects."{project.as_posix()}"]\ntrust_level = "trusted"\n',
        encoding="utf-8",
    )

    result = run_installer(home, "--only", "codewhale")
    assert result.returncode == 0, result.stderr

    mcp = json.loads((home / ".codewhale" / "mcp.json").read_text(encoding="utf-8"))
    entry = mcp["servers"]["misakanet"]
    assert entry["url"].endswith("/mcp")
    assert entry["enabled"] is True and entry["disabled"] is False
    assert entry["bearer_token_env_var"] == "MISAKANET_TOKEN"

    rules = (project / "AGENTS.md").read_text(encoding="utf-8")
    assert "misakanet:start" in rules and "misakanet_search" in rules
    assert "MISAKANET_TOKEN" in result.stdout, "the env-var step must be stated, not hidden"


def test_claude_read_tools_are_pre_allowed(tmp_path):
    """The installer must grant the read-only MCP tools, or the first search is denied.

    Reported from a macOS field test and reproduced here on 2026-09-16: with only the built-in
    tools allowed, the host answers the first `misakanet_search` with "you haven't granted it
    yet" — so a new user's first experience of the product was a permission refusal. The
    read-only tools are pre-allowed; `write_lesson` deliberately is not (it is the Bearer-gated
    authoring path, and silently allowing a write tool is a different decision).
    """
    home = make_home(tmp_path)
    settings_path = home / ".claude" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    settings["permissions"] = {"defaultMode": "acceptEdits", "allow": ["Bash"]}
    settings_path.write_text(json.dumps(settings), encoding="utf-8")

    result = run_installer(home)
    assert result.returncode == 0, result.stderr

    after = json.loads(settings_path.read_text(encoding="utf-8"))
    allow = after["permissions"]["allow"]
    for tool in ("mcp__misakanet__misakanet_search", "mcp__misakanet__misakanet_get_lesson"):
        assert tool in allow, allow
    assert "mcp__misakanet__misakanet_write_lesson" not in allow, "writes must still ask"
    assert "Bash" in allow and after["permissions"]["defaultMode"] == "acceptEdits", (
        "the user's own permissions must survive"
    )


def test_uninstall_gives_back_the_read_tool_grants(tmp_path):
    """Uninstall must leave `permissions.allow` as it found it, not merely stop adding to it.

    The JS installer and its test cover this direction too (`--uninstall` drops what it granted);
    this is the parity half, so the two installers cannot drift the way the prompt literals once did.
    """
    home = make_home(tmp_path)
    settings_path = home / ".claude" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    settings["permissions"] = {"allow": ["Bash"]}
    settings_path.write_text(json.dumps(settings), encoding="utf-8")

    assert run_installer(home).returncode == 0
    granted = json.loads(settings_path.read_text(encoding="utf-8"))["permissions"]["allow"]
    assert any(tool.startswith("mcp__misakanet__") for tool in granted), granted

    result = run_installer(home, "--uninstall")
    assert result.returncode == 0, result.stderr
    after = json.loads(settings_path.read_text(encoding="utf-8"))["permissions"]["allow"]
    assert after == ["Bash"], f"uninstall must restore the user's own list, got {after}"


def test_a_non_list_permissions_allow_does_not_break_the_install(tmp_path):
    """`"allow": "all"` used to raise AttributeError after the MCP entry was already written.

    Found by an open-code-review scan of the installer (2026-09-16). Nothing about the user's own
    value may be lost, and the run must finish so no half-configured state is left behind.
    """
    home = make_home(tmp_path)
    settings_path = home / ".claude" / "settings.json"
    settings = json.loads(settings_path.read_text(encoding="utf-8"))
    settings["permissions"] = {"allow": "all"}
    settings_path.write_text(json.dumps(settings), encoding="utf-8")

    result = run_installer(home)
    assert result.returncode == 0, result.stderr
    allow = json.loads(settings_path.read_text(encoding="utf-8"))["permissions"]["allow"]
    assert isinstance(allow, list), allow
    assert allow[0] == "all", f"the user's own value must survive: {allow}"
    assert "mcp__misakanet__misakanet_search" in allow, allow


# ── Cindy: the first target that writes nothing at all (#4238) ─────────────────────────────────
def test_cindy_install_writes_nothing_and_prints_the_plugin_step(tmp_path):
    home = tmp_path / "home"
    (home / ".cindy").mkdir(parents=True)
    result = run_installer(home, "--only", "cindy", "--no-register")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Cindy" in result.stdout and "misakanet" in result.stdout, result.stdout
    assert list((home / ".cindy").iterdir()) == [], "the installer must not write into ~/.cindy"
    # `.misakanet-agent` is the installer's own identity/hook state, shared by every run — not a
    # client config. The target's own footprint (AGENT_WRITE_PATHS.cindy) is empty.
    # `--no-register` also skips the shared identity dir, so the only entry is the directory the
    # app created itself — the target's own footprint (AGENT_WRITE_PATHS.cindy) is empty.
    assert sorted(p.name for p in home.iterdir()) == [".cindy"], (
        "no client config and no state dir: the whole footprint is a printed instruction:\n"
        + result.stdout)


def test_cindy_verify_says_it_cannot_read_the_app_state(tmp_path):
    """「查不了」, not 「缺失」: the plugin lives inside the app, so absence is not observable here."""
    home = tmp_path / "home"
    (home / ".cindy").mkdir(parents=True)
    result = run_installer(home, "--only", "cindy", "--verify", "--no-register")
    assert "本进程读不到" in result.stdout, result.stdout
    assert "✗ 缺失" not in result.stdout, (
        "a state this process cannot read must not be reported as a missing file:\n"
        + result.stdout)
