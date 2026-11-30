#!/usr/bin/env python3
"""Contract tests for the MisakaNet dsh bundle declaration (PR #1484 review).

Guards the packaging contract that the dsh.so / MCP-registry verification and
`dsh plugin` rely on:

* package.json declares ``dsh.bundle.patch`` pointing at ``cordis.patch.yml``
  and ships the patch in its npm ``files`` whitelist;
* the patch contains exactly one insert row (id ``misakanet-mcp``) whose
  config is a valid Streamable HTTP declaration (serverName matching
  ^[A-Za-z0-9_-]{1,32}$, url https://misakanet.org/mcp, failOnStartupError
  false). It used to be a stdio declaration for the repo's python server, which
  only exists in git+ checkouts: every npm install therefore mounted a
  disconnected row with no tools (issue #1734);
* the patch row and index.js's ``DEFAULT_MCP_CONFIG`` agree, so a profile gets
  the same declaration whether or not the row's config is applied;
* the row id is unique across the repo's **tracked** files (no double-insert drift) — a filesystem
  walk reads nested copies too (git worktrees, a pnpm store, a test DSH home with
  ``node_modules/misakanet/``) and goes red for reasons that are not about this contract;
* **the patch never names a protected ``@deepseek-ai/*`` component** — DSH STORE
  hard-blocks that as ``SUBMISSION_PATCH_PROTECTED`` and rates the listing
  ``route: blocked``. Our own test asserted the opposite until 2026-09-12, which
  is exactly how the violation survived (see below).
"""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import yaml

REPO = Path(__file__).resolve().parent.parent

SERVER_NAME_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _pkg() -> dict:
    return json.loads((REPO / "package.json").read_text(encoding="utf-8"))


def test_bundle_patch_declared_and_shipped():
    pkg = _pkg()
    patch_rel = pkg["dsh"]["bundle"]["patch"]
    assert patch_rel == "./cordis.patch.yml", patch_rel
    assert (REPO / "cordis.patch.yml").exists()
    assert "cordis.patch.yml" in pkg.get("files", []), "patch must ship in npm files"


def _patch_row_config() -> dict:
    patch = yaml.safe_load((REPO / "cordis.patch.yml").read_text(encoding="utf-8"))
    inserts = [row for op in patch for row in op.get("insert", [])]
    assert len(inserts) == 1, f"expected exactly one insert row, got {len(inserts)}"
    row = inserts[0]
    assert row["id"] == "misakanet-mcp"
    assert row["name"] == "misakanet", "the patch may only name our own component"
    return row["config"]


def test_patch_single_insert_row_with_streamable_http_config():
    """The declared endpoint must work from *every* install channel.

    A stdio row naming ``scripts/mcp_server.py`` only works in a repo/git+
    checkout; npm installs have no python server, so the row mounted nothing and
    users saw a plugin with no ``mcp__misakanet__*`` tools (#1734).
    """
    cfg = _patch_row_config()
    assert cfg["transport"] == "streamable-http"
    assert cfg["serverName"] == "misakanet"
    assert SERVER_NAME_RE.match(cfg["serverName"]), cfg["serverName"]
    assert cfg["url"] == "https://misakanet.org/mcp"
    assert cfg.get("failOnStartupError") is False
    assert isinstance(cfg.get("toolCallTimeoutMs"), int) and cfg["toolCallTimeoutMs"] > 0
    # The endpoint's DNS-rebinding guard expects this Origin (absent is allowed,
    # a foreign value is a 403), so the declared row should carry our own.
    assert (cfg.get("headers") or {}).get("Origin") == "https://misakanet.org"


def test_local_stdlib_server_still_ships_for_profiles_that_prefer_it():
    """The stdio option is documented as an override, so the server must exist."""
    assert (REPO / "scripts" / "mcp_server.py").exists()


def test_patch_row_matches_the_entry_defaults():
    """Row and DEFAULT_MCP_CONFIG must not drift.

    index.js merges the row's config over its own defaults, so the two describe
    the same upstream server; a change to one without the other silently splits
    the declaration between "listed as a bundle" and "mounted with a row".
    """
    import subprocess

    out = subprocess.run(
        ["node", "-e", "import('./index.js').then(m => process.stdout.write(JSON.stringify(m.DEFAULT_MCP_CONFIG)))"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
    )
    assert out.returncode == 0, f"node could not import index.js: {out.stderr[-400:]}"
    default = json.loads(out.stdout)
    assert default == _patch_row_config(), (
        "cordis.patch.yml's row config and index.js DEFAULT_MCP_CONFIG disagree:\n"
        f"  patch:   {_patch_row_config()}\n  default: {default}"
    )


def _tracked_files(root: Path, pattern: str) -> list[Path]:
    """Git-tracked files under `root` matching `pattern` (any depth).

    ``rglob`` was the wrong tool for "across the repo": a checkout nests inside itself all the
    time — git worktrees under ``.tools/``, a pnpm store, a test DSH home holding
    ``node_modules/misakanet/`` — and a filesystem walk reads *those* copies as if they were the
    repository. On 2026-09-22 that turned this gate red on a clean tree (five worktrees in the
    ignored ``.tools/`` each carried a copy), which is a gate failing for a reason that has nothing
    to do with the contract it guards.
    """
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", pattern],
        capture_output=True,
        text=True,
        encoding="utf-8", errors="replace",
        check=True,
    ).stdout
    return [root / name for name in out.split("\0") if name]


def _row_id_hits(root: Path, paths: list[Path]) -> list[str]:
    hits = []
    for p in paths:
        try:
            doc = yaml.safe_load(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        for op in doc or []:
            for row in op.get("insert", []):
                if row.get("id") == "misakanet-mcp":
                    hits.append(str(p.relative_to(root)))
    return hits


def test_row_id_unique_across_repo():
    assert _row_id_hits(REPO, _tracked_files(REPO, "*.patch.yml")) == ["cordis.patch.yml"]


def test_the_row_id_scan_ignores_nested_untracked_checkouts(tmp_path):
    """Guard-the-guard: a nested untracked copy must not be able to make the gate red.

    Reproduces the shape that broke it: a worktree-like directory inside the repo carrying its own
    ``cordis.patch.yml`` with the same row id, left untracked.
    """
    patch = (
        "- insert:\n"
        "    - id: misakanet-mcp\n"
        "      name: 'misakanet'\n"
        "      config:\n"
        "        transport: streamable-http\n"
    )
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "cordis.patch.yml").write_text(patch, encoding="utf-8")
    nested = tmp_path / ".tools" / "pr-triage" / "pr-1"
    nested.mkdir(parents=True)
    (nested / "cordis.patch.yml").write_text(patch, encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "cordis.patch.yml"], check=True)

    tracked = _tracked_files(tmp_path, "*.patch.yml")
    assert tracked == [tmp_path / "cordis.patch.yml"], tracked
    assert _row_id_hits(tmp_path, tracked) == ["cordis.patch.yml"]


# The exact rules from AI-Scarlett/DSH-Store scripts/check-plugin-submission.mjs
# (function patchEntryIds). Reproduced here so we cannot re-break them silently:
# the listing went to `route: blocked` for two weeks because nothing in this repo
# knew about them — the previous version of this very test asserted the pattern
# that DSH STORE rejects.
PROTECTED_COMPONENT_NAME_RE = re.compile(r"\bname:\s*['\"]?@deepseek-ai/", re.IGNORECASE)
DISABLE_OFFICIAL_RE = re.compile(r"@deepseek-ai/")
DISABLED_TRUE_RE = re.compile(r"disabled:\s*true", re.IGNORECASE)


def test_patch_never_impersonates_the_protected_namespace():
    raw = (REPO / "cordis.patch.yml").read_text(encoding="utf-8")
    assert not PROTECTED_COMPONENT_NAME_RE.search(raw), (
        "DSH STORE rejects a bundle patch that names a @deepseek-ai/* component "
        "(SUBMISSION_PATCH_PROTECTED -> route: blocked). Mount the official "
        "component from index.js instead of naming it in the patch."
    )
    assert not (DISABLE_OFFICIAL_RE.search(raw) and DISABLED_TRUE_RE.search(raw)), (
        "DSH STORE rejects a bundle patch that appears to disable an official component"
    )


def test_entry_mounts_the_official_client_instead_of_naming_it():
    """The behaviour did not disappear — it moved into our own component.

    index.js resolves @deepseek-ai/dsh-mcp-client at runtime and mounts it, so the
    patch can stay free of protected names without losing the MCP row.
    """
    entry = (REPO / "index.js").read_text(encoding="utf-8")
    assert "await import('@deepseek-ai/dsh-mcp-client')" in entry, "index.js must mount the client"
    assert "ctx.plugin(" in entry, "index.js must mount it as a child plugin"
    assert "failOnStartupError" in entry, "degradation must stay configurable"
    pkg = _pkg()
    assert pkg.get("peerDependencies", {}).get("@deepseek-ai/dsh-mcp-client"), (
        "the client must be an optional peer dependency, never a bundled copy "
        "(DSH STORE: do not duplicate-install official components)"
    )
    assert pkg["peerDependenciesMeta"]["@deepseek-ai/dsh-mcp-client"].get("optional") is True


if __name__ == "__main__":
    sys.exit(0)

# ── the host half must never be the reason a profile will not boot ────────────

NODE = "node"
APPLY_PATH = REPO / "index.js"


def _apply_script(ctx_source: str, config_source: str) -> str:
    """The node program `_run_apply` executes. Separate so a test can read it instead of guessing."""
    return f"""
const m = await import({APPLY_PATH.as_uri()!r});
try {{
  await m.apply({ctx_source}, {config_source});
  console.log('RETURNED');
}} catch (error) {{
  console.log('THREW: ' + error.message);
}}
"""


def _run_apply(ctx_source: str, config_source: str) -> tuple[int, str]:
    """Call index.js's apply() in node with a synthetic ctx; return (exit code, output).

    Behavioural, not textual: what matters is whether the host's activation can throw, and only running
    it answers that. The repo already runs node from Python elsewhere (`tests/test_agent_autostart.py`),
    with the same `shutil.which` skip.

    The module is imported by **`file://` URL**, not by path: node's ESM loader rejects a bare Windows path
    with `ERR_UNSUPPORTED_ESM_URL_SCHEME` ("On Windows, absolute paths must be valid file:// URLs"). Passing
    the path red the whole 2.40.0 release run on windows-latest (3.11/3.12/3.13) while ubuntu stayed green —
    the exact shape of defect a cross-platform gate exists to catch.
    """
    script = _apply_script(ctx_source, config_source)
    done = subprocess.run([NODE, "--input-type=module", "-e", script],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    return done.returncode, (done.stdout + done.stderr).strip()


def test_a_host_without_plugin_support_does_not_fail_activation():
    """A failed activation can abort the whole host: `dsh: startup failed: N required plugins did not
    activate` — `dsh web` then refuses to start, and every unrelated plugin in that profile goes with it.

    The first version of `apply()` threw unconditionally when the context had no `plugin()` (the throw sat
    *before* the try/catch). For a feature whose worst case should be "the MCP tools are missing", that is
    the wrong failure: the skill and the rest of the profile have nothing to do with our mount. Measured
    by actually calling it, because that is the only way to know.

    Seen failing: putting a throw *before* the guard (the original shape) reds it. A throw placed *inside*
    the guard does not — the guard swallows it, which is the point — so the red fixture is a throw that
    escapes, not any change to the body.
    """
    if shutil.which(NODE) is None:
        pytest.skip("node is what runs the host half")
    code, out = _run_apply("{ logger: { warn: () => {} } }", "{}")
    assert code == 0, out
    assert "RETURNED" in out, f"activation must not throw on a host without plugin(): {out}"
    assert "THREW" not in out, out


def _run_apply_counting_warns() -> tuple[int, str, int]:
    """`apply()` with a warn spy, returning (exit code, output, warn count).

    Separate from `_run_apply` because this test's whole subject is *what the host was told*,
    and the existing helper deliberately discards the ctx it builds.
    """
    script = _apply_script(
        "{ logger: { warn: (m) => { globalThis.__warns = (globalThis.__warns || 0) + 1; console.log('WARN:' + m); } }, plugin: () => {} }",
        "{}",
    )
    script += "console.log('WARNCOUNT:' + (globalThis.__warns || 0));\n"
    done = subprocess.run([NODE, "--input-type=module", "-e", script],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    out = (done.stdout + done.stderr).strip()
    count = 0
    for line in out.splitlines():
        if line.startswith("WARNCOUNT:"):
            count = int(line.split(":", 1)[1])
    return done.returncode, out, count


def test_an_unresolvable_client_is_reported_not_silently_swallowed():
    """A profile that *should* have MCP tools, and does not, has to say so in the host log.

    `apply()` guards three failure paths. Two of them already report through
    `ctx.logger.warn` (a host without `plugin()`, and the outer catch). The third — the
    dynamic `import('@deepseek-ai/dsh-mcp-client')` failing, which is the *expected* path on a
    skill-only npm install — used to `return` with nothing logged at all.

    Silence is the wrong default here even though "absence is not failure" is the right rule
    for **boot**: the browser half (`lib/client.js`) mounts regardless, so the outcome is a
    rendered MisakaNet panel whose tools never reach the agent. Measured 2026-10-08 with the
    client genuinely unresolvable: `apply()` returned and `logger.warn` was called **0 times**.

    That is what intake #2759 reported as "the sidebar is decorative because MCP tools never
    reach the agent", with zero network requests to misakanet.org and nothing in the host log
    to distinguish an intentionally absent plugin from a broken one.

    Not throwing is still correct — a failed activation can take the whole `dsh web` host
    down. This pins only that the silence is *broken*, not that the mount is.
    """
    if shutil.which(NODE) is None:
        pytest.skip("node is what runs the host half")
    # Skip where the client IS resolvable: then apply() succeeds and this path is not taken.
    probe = subprocess.run(
        [NODE, "--input-type=module", "-e",
         "try { await import('@deepseek-ai/dsh-mcp-client'); console.log('RESOLVED'); } catch { console.log('ABSENT'); }"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if "ABSENT" not in probe.stdout:
        pytest.skip("this environment resolves @deepseek-ai/dsh-mcp-client, so the path is not taken")

    code, out, warns = _run_apply_counting_warns()
    assert code == 0, out
    assert "RETURNED" in out, f"a missing client must not take the host down: {out}"
    assert warns > 0, (
        "an unresolvable @deepseek-ai/dsh-mcp-client returned with nothing logged — the panel "
        f"still mounts, so the operator has no way to tell 'not installed' from 'broken': {out}"
    )


def test_the_opt_in_still_gets_its_error():
    """`failOnStartupError` is a real choice, and hardening must not silently delete it.

    It asks the MCP client to treat a failed initial connection or tool sync as fatal; the same flag on
    our wrapper decides whether a wiring failure is reported. Default quiet, opt-in loud.
    """
    if shutil.which(NODE) is None:
        pytest.skip("node is what runs the host half")
    code, out = _run_apply("{}", "{ failOnStartupError: true }")
    assert code == 0, out
    assert "THREW" in out, f"the opt-in must still surface the failure: {out}"


def test_the_host_half_harness_hands_node_a_file_url():
    """The Windows shape, provable on Linux.

    `PureWindowsPath.as_uri()` gives the URL node needs for a Windows path, so this rule can be pinned
    without a Windows runner — which matters, because the runner that found it was the 2.40.0 release
    build, three Python versions at once, long after the merge that introduced it.

    The assertion reads the script node is actually handed. Asserting on this file's own text instead
    matched the words in this docstring and proved nothing (the first version did exactly that).
    """
    from pathlib import PureWindowsPath

    assert PureWindowsPath("C:/Users/dev/index.js").as_uri() == "file:///C:/Users/dev/index.js"
    script = _apply_script("{}", "{}")
    assert f"await import('{APPLY_PATH.as_uri()}')" in script, script[:200]
    # The broken form specifically: a bare path as the import argument. (`str(APPLY_PATH)` alone is not a
    # usable check — it is a substring of the file URL that replaced it.)
    assert f"await import('{APPLY_PATH}')" not in script, (
        "the script carries a bare path; node's ESM loader rejects that on Windows "
        "(ERR_UNSUPPORTED_ESM_URL_SCHEME)")
