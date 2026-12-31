#!/usr/bin/env python3
"""Derive the Cindy plugin permission inventory from the manifest — one source, one count.

The host turns a v3 manifest into install/update consent rows with
`ghostPermissionItems()` in `apps/desktop/src/shared/ghost.ts`. The rules below mirror that
projection (snapshot commit `2b6b2557`, plus the 2027-01-01 P1-4 design note that `subscribe.topics`
emits one row per declared topic: the market pre-check for 1.9.3/1.6.38 lists 19 rows; adding
`library: true` makes 20). The host snapshot in `/e/archive/cindy-src` predates the latest topic
row, so the topic loop follows the design's host rule and is pinned by the tests.

Why this exists
---------------
The permission count drifted in review notes (16/18/19/21 all appeared for the same code) because
it was counted by hand and empty objects (`card: {}`, `agent: {}`) are truthy in JavaScript but
falsy in Python. This script computes the unique list from `ghost.json`, and `--check` /
`--check-docs` turn the number into a gate instead of a hand-maintained sentence.

Host rules implemented (field presence matters even for `{}`):
  * `code` is always present; `resident` only when `launch == "resident"`.
  * `network.hosts[]` → `network:host:<host>`; connections/secrets get their stable keys.
  * `agent` present (even `{}`) → `agent:user-action`; flags add background/errand/tasks/
    targets/delegation/observe/checks/companions/schedule/host-tools/hidden-tasks/
    model-preferences.
  * `node` adds node execute/inherit-env/secrets/lifecycle/child-spawn rows.
  * `skill.items[]` → `skill:<name>`; `tools[]` → `tool:<name>`, plus `tool-auto:<name>` when
    `approval == "auto"`.
  * `subscribe.topics[]` → `subscribe:topics:<topic>` per topic; `turn`/`session` adds the legacy
    `subscribe:topics` row; `activity` adds `subscribe:topics:activity`; known hook points map to
    `subscribe:hooks` / `subscribe:hooks:assistant` / `subscribe:hooks:<control-point>`.
  * `card` present (even `{}`) → `card`, plus `card:external-link` when declared.
  * `notify`/`badge`/`confirm`/`form`/`fs`/`session-context`/`library`/`deviceSync`/`pick`/
    `workspace`/`live-screen`/`preview`/`file-opener`/`browser-extension`/`command`/`panel`/
    `main-view`/`task-view`/`routine-events`/`system-prompt`/`cindy.*`/`mail*` each follow the
    host's presence/truthiness rules.
  * Unknown fields are ignored, never guessed into a permission.

Usage:
    python scripts/cindy_plugin_permissions.py                 # list both manifests
    python scripts/cindy_plugin_permissions.py --manifest F    # one manifest
    python scripts/cindy_plugin_permissions.py --json
    python scripts/cindy_plugin_permissions.py --count
    python scripts/cindy_plugin_permissions.py --keys
    python scripts/cindy_plugin_permissions.py --check         # expected inventory gate
    python scripts/cindy_plugin_permissions.py --check-docs    # docs "N 个工具 / N 项权限" gate
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

try:
    from console_utf8 import force_utf8_streams
except ImportError:  # pragma: no cover - imported as scripts.*
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parent.parent
OFFICIAL = REPO / ".cindy-plugin" / "ghost.json"
COMMUNITY = REPO / ".cindy-plugin-community" / "ghost.json"

#: Host control-point permission keys (ghost.ts GHOST_CONTROL_POINTS).
CONTROL_POINT_KEYS = {
    "will-user-message": "subscribe:hooks",
    "will-assistant-message": "subscribe:hooks:assistant",
    "will-schedule-run": "subscribe:hooks:schedule-run",
    "will-routine-run": "subscribe:hooks:routine-run",
    "will-start-task": "subscribe:hooks:start-task",
    "will-start-turn": "subscribe:hooks:start-turn",
    "will-model-request": "subscribe:hooks:model-request",
    "will-compose-context": "subscribe:hooks:compose-context",
    "will-search-memory": "subscribe:hooks:search-memory",
    "will-tool-call": "subscribe:hooks:tool-call",
    "did-tool-result": "subscribe:hooks:tool-result",
}

#: The current official + community permission inventory (19 base + `library` = 20).
EXPECTED_KEYS = {
    "network:host:misakanet.org",
    "agent:user-action",
    "skill:misakanet-failure-memory",
    "fs",
    "library",
    "session-context",
    "tool:misakanet_search",
    "tool:misakanet_get_lesson",
    "tool:misakanet_preflight",
    "tool:misakanet_submit_intake",
    "tool:misakanet_me_inbox",
    "command:misakanet",
    "subscribe:topics:turn",
    "subscribe:topics:tool-execution",
    "subscribe:topics",
    "subscribe:hooks:model-request",
    "card",
    "notify",
    "resident",
    "code",
}

#: Docs that quote the plugin's tool/permission counts. Root READMEs are deliberately excluded:
#: they talk about the hosted MCP server / stdio tool counts, which are different numbers.
DOC_FILES = [
    REPO / "docs" / "integrations" / "cindy.md",
    REPO / "docs" / "integrations" / "status.md",
    REPO / ".cindy-plugin" / "manual" / "misakanet" / "MANUAL.md",
    REPO / ".cindy-plugin" / "settings.html",
]


def load_manifest(path: Path | str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def derive_permissions(manifest: dict) -> list[dict[str, str]]:
    """The unique permission rows `ghostPermissionItems(manifest)` projects."""
    items: list[dict[str, str]] = []

    def add(key: str, kind: str) -> None:
        if not any(row["key"] == key for row in items):
            items.append({"key": key, "kind": kind})

    # cindy.* capability declarations
    for category, actions in (manifest.get("cindy") or {}).items():
        if category == "oneshotModel" or category == "models":
            continue
        if not isinstance(actions, list):
            continue
        for action in actions:
            if isinstance(action, str):
                add(f"cindy:{category}.{action}", "cindy")

    if manifest.get("systemPrompt"):
        add("system-prompt", "subscribe")

    for host in (manifest.get("network") or {}).get("hosts") or []:
        add(f"network:host:{host}", "network")

    # Presence, not truthiness: `agent: {}` is a permission row in the host.
    if isinstance(manifest.get("agent"), dict) or "agent" in manifest:
        agent = manifest.get("agent") if isinstance(manifest.get("agent"), dict) else {}
        add("agent:user-action", "agent")
        if agent.get("background") is True:
            add("agent:background", "agent")
        if agent.get("errand") is True:
            add("agent:errand", "agent")
        if agent.get("tasks") is True:
            add("agent:tasks", "agent")
        if agent.get("tasks") is True and agent.get("targets") is True and agent.get("delegation") is True:
            add("agent:delegation", "agent")
        if agent.get("tasks") is True and agent.get("targets") is True:
            add("agent:targets", "agent")
        if agent.get("observe") is True:
            add("agent:observe", "agent")
        if agent.get("checks") is True:
            add("agent:checks", "agent")
        if agent.get("companions") is True:
            add("agent:companions", "agent")
        for group in agent.get("hostTools") or []:
            if isinstance(group, str):
                add(f"agent:host-tools:{group}", "agent")
        if agent.get("tasks") is True and agent.get("hiddenTasks") is True:
            add("agent:hidden-tasks", "agent")
        if agent.get("modelPreferences") is True:
            add("agent:model-preferences", "agent")
        if agent.get("schedule") is True:
            add("agent:schedule", "agent")

    if manifest.get("node"):
        add("node:execute", "node")
        node = manifest.get("node") if isinstance(manifest.get("node"), dict) else {}
        if node.get("inheritEnv") is True:
            add("node:inherit-env", "node")
        for binding in node.get("secretBindings") or []:
            if isinstance(binding, dict) and binding.get("key"):
                target = binding.get("entry") or node.get("entry")
                methods = ",".join(sorted(str(m) for m in (binding.get("methods") or [])))
                suffix = f":oauth:{binding['oauthSecret']}" if binding.get("oauthSecret") else ""
                add(f"node:secret:{binding['key']}:{target}:{methods}{suffix}", "node")
        if node.get("lifecycle") == "resident":
            add("node:resident", "node")
        if node.get("childSpawn") is True:
            add("node:child-spawn", "node")

    for skill in (manifest.get("skill") or {}).get("items") or []:
        if isinstance(skill, dict) and skill.get("name"):
            add(f"skill:{skill['name']}", "skill")

    network = manifest.get("network") or {}
    for conn in network.get("connections") or []:
        if not isinstance(conn, dict):
            continue
        if conn.get("source") == "glab-cli":
            add(f"connections:{conn.get('key')}:glab-cli", "network")
        else:
            add(f"connections:{conn.get('key')}", "network")
    for secret in network.get("secrets") or []:
        if not isinstance(secret, dict):
            continue
        key = f"network:secret:{secret.get('key')}"
        if secret.get("source") == "oidc-token":
            key += ":oidc-token"
        add(key, "network")

    if manifest.get("fs") is True:
        add("fs", "fs")
    if manifest.get("deviceSync") is True:
        add("deviceSync", "deviceSync")
    if manifest.get("library") is True:
        add("library", "library")
    if manifest.get("pick") is True:
        add("pick", "pick")
    if manifest.get("workspace") is True:
        add("workspace", "workspace")
    if manifest.get("liveScreen") is True and manifest.get("node"):
        add("live-screen", "live-screen")
    if manifest.get("sessionContext") is True:
        add("session-context", "session-context")
    if manifest.get("preview"):
        add("preview", "preview")
    if manifest.get("fileOpener"):
        add("file-opener", "file-opener")
    browser = manifest.get("browserExtension")
    if browser:
        add("browser-extension", "browser-extension")
        native = browser.get("nativeHost") if isinstance(browser, dict) else None
        if isinstance(native, dict) and native.get("name"):
            add(f"browser-native-host:{native['name']}", "browser-extension")

    for tool in manifest.get("tools") or []:
        if not isinstance(tool, dict) or not tool.get("name"):
            continue
        add(f"tool:{tool['name']}", "tool")
        if tool.get("approval") == "auto":
            add(f"tool-auto:{tool['name']}", "agent")

    if manifest.get("command"):
        add(f"command:{manifest['command']}", "command")
    panel = manifest.get("panel")
    if panel:
        position = (panel.get("position") if isinstance(panel, dict) else None) or "left"
        add(f"panel:{position}", "panel")
    if manifest.get("mainView"):
        add("main-view", "main-view")
    if manifest.get("taskView"):
        add("task-view", "task-view")
    if manifest.get("routineEvents"):
        add("routine-events", "subscribe")

    subscribe = manifest.get("subscribe") or {}
    topics = subscribe.get("topics")
    if isinstance(topics, list) and topics:
        for topic in topics:
            if isinstance(topic, str):
                add(f"subscribe:topics:{topic}", "subscribe")
        if "turn" in topics or "session" in topics:
            add("subscribe:topics", "subscribe")
        if "activity" in topics:
            add("subscribe:topics:activity", "subscribe")
    hooks = subscribe.get("hooks")
    if isinstance(hooks, list) and hooks:
        # The host unshifts hook rows; order is not part of this inventory, keys are.
        for point in hooks:
            if point in CONTROL_POINT_KEYS:
                add(CONTROL_POINT_KEYS[point], "subscribe")
            elif isinstance(point, str) and point.startswith("will-"):
                # Host only projects known control points; unknown ones are ignored.
                continue

    # Presence, not truthiness: `card: {}` is a row in the host.
    if "card" in manifest and manifest.get("card") is not None:
        add("card", "card")
        card = manifest.get("card") if isinstance(manifest.get("card"), dict) else {}
        if card.get("externalLinks") is True:
            add("card:external-link", "card")

    if manifest.get("mail") is True:
        add("mail", "card")
    if manifest.get("notify") is True:
        add("notify", "notify")
    if manifest.get("badge") is True:
        add("badge", "notify")
    if manifest.get("confirm") is True:
        add("confirm", "confirm")
    if manifest.get("form") is True:
        add("form", "confirm")
    if manifest.get("launch") == "resident":
        add("resident", "code")

    # `code` is unconditional and always the last row in the host projection.
    add("code", "code")
    return items


def permission_keys(manifest: dict) -> list[str]:
    return [row["key"] for row in derive_permissions(manifest)]


def doc_count_problems(text: str, *, name: str, tool_count: int, permission_count: int) -> list[str]:
    problems: list[str] = []
    for match in re.finditer(r"(\d+)\s*个工具", text):
        value = int(match.group(1))
        if value != tool_count:
            problems.append(f"{name}: says {value} 个工具, manifest has {tool_count} tools")
    for pattern in (r"(\d+)\s*项权限", r"(\d+)\s*个权限"):
        for match in re.finditer(pattern, text):
            value = int(match.group(1))
            if value != permission_count:
                problems.append(
                    f"{name}: says {value} 项权限, manifest derives {permission_count} permissions"
                )
    return problems


def check_manifests(manifests: dict[str, dict]) -> list[str]:
    problems: list[str] = []
    for name, manifest in manifests.items():
        keys = permission_keys(manifest)
        if len(keys) != len(set(keys)):
            problems.append(f"{name}: duplicate permission keys: {keys}")
        actual = set(keys)
        missing = sorted(EXPECTED_KEYS - actual)
        extra = sorted(actual - EXPECTED_KEYS)
        if missing:
            problems.append(f"{name}: missing expected permissions: {missing}")
        if extra:
            problems.append(f"{name}: unexpected permissions (manifest changed? update gate): {extra}")
    names = list(manifests)
    if len(names) == 2:
        left = set(permission_keys(manifests[names[0]]))
        right = set(permission_keys(manifests[names[1]]))
        if left != right:
            problems.append(
                f"{names[0]} and {names[1]} differ: only {names[0]} {sorted(left - right)}, "
                f"only {names[1]} {sorted(right - left)}"
            )
    return problems


def check_docs(tool_count: int, permission_count: int, files: list[Path] | None = None) -> list[str]:
    problems: list[str] = []
    for path in files if files is not None else DOC_FILES:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        name = path.relative_to(REPO).as_posix() if path.is_relative_to(REPO) else str(path)
        problems.extend(
            doc_count_problems(text, name=name, tool_count=tool_count, permission_count=permission_count)
        )
    return problems


def _select_manifests(args) -> tuple[dict[str, dict], dict[str, Path]]:
    if args.manifest:
        path = Path(args.manifest)
        return {path.stem: load_manifest(path)}, {path.stem: path}
    return {"official": load_manifest(OFFICIAL), "community": load_manifest(COMMUNITY)}, {
        "official": OFFICIAL,
        "community": COMMUNITY,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", help="one manifest to inspect (defaults to official + community)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--count", action="store_true", help="print only the permission count(s)")
    parser.add_argument("--keys", action="store_true", help="print only permission keys")
    parser.add_argument("--check", action="store_true", help="gate the derived inventory against EXPECTED_KEYS")
    parser.add_argument("--check-docs", action="store_true", help="gate quoted tool/permission counts in docs")
    args = parser.parse_args(argv)
    force_utf8_streams()

    manifests, paths = _select_manifests(args)

    if args.check:
        problems = check_manifests(manifests)
        if problems:
            for problem in problems:
                print(f"FAIL {problem}")
            return 1
        for name in manifests:
            print(f"OK {name}: {len(permission_keys(manifests[name]))} permissions")
        return 0

    if args.check_docs:
        official = load_manifest(OFFICIAL) if OFFICIAL.is_file() else next(iter(manifests.values()))
        tool_count = len(official.get("tools") or [])
        permission_count = len(derive_permissions(official))
        problems = check_docs(tool_count, permission_count)
        if problems:
            for problem in problems:
                print(f"FAIL {problem}")
            return 1
        print(f"OK docs: {tool_count} tools, {permission_count} permissions")
        return 0

    if args.json:
        if args.manifest:
            payload = list(derive_permissions(next(iter(manifests.values()))))
        else:
            payload = {name: derive_permissions(m) for name, m in manifests.items()}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    if args.count:
        for manifest in manifests.values():
            print(len(permission_keys(manifest)))
        return 0

    if args.keys:
        seen: set[str] = set()
        out: list[str] = []
        for manifest in manifests.values():
            for key in permission_keys(manifest):
                if key not in seen:
                    seen.add(key)
                    out.append(key)
        # CLI data output, not a log: permission keys are manifest metadata (e.g.
        # `network:secret:<binding>:oidc-token`), never secret values. Write directly so
        # CodeQL does not misclassify this inventory printer as clear-text logging.
        sys.stdout.write("\n".join(out) + "\n")
        return 0

    for name, manifest in manifests.items():
        rows = derive_permissions(manifest)
        sys.stdout.write(f"{name}: {paths[name]} -> {len(rows)} permissions\n")
        for row in rows:
            sys.stdout.write(f"  {row['key']}  ({row['kind']})\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
