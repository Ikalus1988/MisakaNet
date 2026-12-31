#!/usr/bin/env python3
"""Read-only local doctor for the optional bundled Pi extension.

The Cindy plugin sandbox cannot see the host's Pi package configuration, so the plugin itself
cannot honestly display "installed / not installed". This script is the outside-the-product
equivalent: run it by hand (or in support) to classify the local machine.

It reads only:
  <profile>/pi-package-home/settings.json
  <profile>/pi-package-home/cindy-package-state.json
  <profile>/pi-package-home/run-tmp/*/settings.json   (or <profile>/run-tmp/*/settings.json)

Verdicts / exit codes:
  0  OK                  a valid package source is configured (e.g. npm:misakanet or existing dir)
  2  STALE_LOCAL_SOURCE  a configured/approved local path no longer exists (usually an old worktree)
  3  NOT_INSTALLED       no package source is configured (or the profile has no Pi settings yet)

Default profile directory: %APPDATA%/Cindy on Windows, ~/.config/Cindy elsewhere.
Use --profile-dir to point at a temporary profile in tests; never touches the real directory then.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

try:
    from console_utf8 import force_utf8_streams
except ImportError:  # pragma: no cover - imported as scripts.*
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

OK = 0
STALE = 2
NOT_INSTALLED = 3


def default_profile_dir() -> Path:
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / "Cindy"
    return Path.home() / ".config" / "Cindy"


def package_sources(entry) -> list[str]:
    if isinstance(entry, str):
        return [entry]
    if isinstance(entry, dict):
        for key in ("source", "name", "package"):
            value = entry.get(key)
            if isinstance(value, str):
                return [value]
    return []


def is_local_source(source: str) -> bool:
    if not source:
        return False
    lowered = source.lower()
    if lowered.startswith(("npm:", "http://", "https://", "git+", "ssh://")):
        return False
    return True


def resolve_local(source: str, package_home: Path) -> Path:
    path = Path(source).expanduser()
    if not path.is_absolute():
        path = package_home / path
    try:
        return path.resolve()
    except OSError:
        return path


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def inspect(profile_dir: Path) -> dict:
    package_home = profile_dir / "pi-package-home"
    settings_path = package_home / "settings.json"
    state_path = package_home / "cindy-package-state.json"
    settings = read_json(settings_path)
    state = read_json(state_path)

    raw_packages = []
    if isinstance(settings, dict):
        packages = settings.get("packages")
        if isinstance(packages, list):
            for item in packages:
                raw_packages.extend(package_sources(item))

    sources = []
    stale = []
    valid = []
    for raw in raw_packages:
        if is_local_source(raw):
            resolved = resolve_local(raw, package_home)
            exists = resolved.exists()
            row = {"raw": raw, "resolved": str(resolved), "kind": "local", "exists": exists}
            sources.append(row)
            (valid if exists else stale).append(row)
        else:
            row = {"raw": raw, "resolved": raw, "kind": "npm" if raw.lower().startswith("npm:") else "remote", "exists": True}
            sources.append(row)
            valid.append(row)

    approved_sources = []
    if isinstance(state, dict):
        approved = state.get("approvedExtensionSources")
        if isinstance(approved, list):
            approved_sources = [item for item in approved if isinstance(item, str)]
    stale_approved = []
    for raw in approved_sources:
        if is_local_source(raw):
            resolved = resolve_local(raw, package_home)
            if not resolved.exists():
                stale_approved.append({"raw": raw, "resolved": str(resolved)})

    # run-tmp settings: historical Pi runner snapshots; packaged extension shows up as packages value.
    run_roots = [package_home / "run-tmp", profile_dir / "run-tmp"]
    run_tmp_files = []
    run_tmp_with_packages = 0
    for root in run_roots:
        if not root.is_dir():
            continue
        for path in sorted(root.glob("*/settings.json")):
            doc = read_json(path)
            packages = doc.get("packages") if isinstance(doc, dict) else None
            has_packages = bool(packages)
            if has_packages:
                run_tmp_with_packages += 1
            run_tmp_files.append({"path": str(path), "packages": has_packages})

    if valid:
        verdict = "OK"
        code = OK
    elif stale or stale_approved:
        verdict = "STALE_LOCAL_SOURCE"
        code = STALE
    else:
        verdict = "NOT_INSTALLED"
        code = NOT_INSTALLED

    return {
        "profile_dir": str(profile_dir),
        "settings_path": str(settings_path),
        "settings_exists": settings_path.is_file(),
        "state_path": str(state_path),
        "state_exists": state_path.is_file(),
        "sources": sources,
        "stale": stale,
        "stale_approved": stale_approved,
        "run_tmp_files": run_tmp_files,
        "run_tmp_with_packages": run_tmp_with_packages,
        "verdict": verdict,
        "exit_code": code,
    }


def render(report: dict) -> str:
    lines = [
        f"profile: {report['profile_dir']}",
        f"settings.json: {'found' if report['settings_exists'] else 'missing'} ({report['settings_path']})",
        f"cindy-package-state.json: {'found' if report['state_exists'] else 'missing'} ({report['state_path']})",
        "configured package sources:",
    ]
    if report["sources"]:
        for row in report["sources"]:
            status = "missing" if not row["exists"] else "ok"
            lines.append(f"  - [{status}] {row['raw']} -> {row['resolved']}")
    else:
        lines.append("  (none)")
    if report["stale_approved"]:
        lines.append("stale approved sources:")
        for row in report["stale_approved"]:
            lines.append(f"  - {row['raw']} -> {row['resolved']} (missing)")
    lines.append(
        f"run-tmp settings: {len(report['run_tmp_files'])} file(s), "
        f"{report['run_tmp_with_packages']} with packages"
    )
    lines.append(f"verdict: {report['verdict']}")
    if report["verdict"] == "OK":
        lines.append("next: 在 Pi 会话里执行 /misakanet <任意查询>，能返回检索结果即已加载。")
    elif report["verdict"] == "STALE_LOCAL_SOURCE":
        lines.append(
            "next: 到 设置 → Pi 扩展 → 管理扩展 移除失效的本地路径条目，再粘贴 npm:misakanet；"
            "然后在 Pi 会话执行 /misakanet 自检。"
        )
    else:
        lines.append(
            "next: 到 设置 → Pi 扩展 → 管理扩展 粘贴 npm:misakanet（当前宿主不会自动代装）；"
            "不装也能用插件工具与技能，装好后在 Pi 会话执行 /misakanet 自检。"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--profile-dir", help="Cindy profile directory (default: %%APPDATA%%/Cindy)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    force_utf8_streams()
    profile = Path(args.profile_dir).expanduser() if args.profile_dir else default_profile_dir()
    report = inspect(profile)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render(report))
    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
