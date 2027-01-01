#!/usr/bin/env python3
"""Manual backup/restore for the plugin's local A layer (`memory/local.json`) — zero plugin deps.

With the Library backend (`library: true`), the authoritative A layer lives at
`owners/<owner>/libraries/<instanceKey>/memory/local.json` (the old
`owners/<owner>/ghost-fs/<instanceKey>/memory/local.json` is only a read-only migration backup).
When the Library instance directory is absent, the script falls back to the legacy ghost-fs path
(old hosts / no Library). It survives uninstalling/reinstalling the **same instance key**, but
local/market channels are still separate instance storage keys. Settings page export/import covers
the normal cross-instance move; this script is the offline fallback: snapshot before switching
channels, restore after, or recover when the plugin isn't running.

Formats: the exported file wraps the existing `memory/local.json` payload in
`{format: "misakanet-a-layer", version: 1, exportedAt, source, payload}` — the same shape the
settings page produces. `--import` also accepts a bare `memory/local.json` for hand backups.

Exit codes:
  0  success
  2  missing input / owner / instance directory (e.g. target channel has never installed the plugin)
  3  invalid content, overwrite refused, or conflict

Run `--import` after exiting Cindy so the running plugin cannot race your write.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

try:
    from console_utf8 import force_utf8_streams
except ImportError:  # pragma: no cover
    from scripts.console_utf8 import force_utf8_streams  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parent.parent
MEMORY_REL = Path("memory") / "local.json"
GHOST_FS = "ghost-fs"
LIBRARIES = "libraries"
INSTANCE_STATE = Path("ghost-install-state") / "plugin-instances.v2.json"
FORMAT = "misakanet-a-layer"
MAX_BYTES = 512 * 1024
MAX_ENTRIES = 2000
MAX_SCOPES = 200
MAX_VARIANTS = 3
MAX_TOTAL_ENTRIES = 120
MAX_TOTAL_SCOPES = 20
SCOPE_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

OK = 0
MISSING = 2
INVALID = 3


class TransferError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def default_owner_roots() -> list[Path]:
    base = Path.home() / "AppData" / "Roaming" / "Cindy" / "owners"
    if base.is_dir():
        return sorted(p for p in base.iterdir() if p.is_dir())
    return []


def active_instances(owner: Path) -> dict[str, dict]:
    path = owner / INSTANCE_STATE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    instances = data.get("instances")
    return instances if isinstance(instances, dict) else {}


def resolve_memory_location(owner: Path, instance: str) -> tuple[str, Path, Path] | None:
    """Return (backend, instance_dir, memory_file), preferring Library when its instance exists."""
    library_dir = owner / LIBRARIES / instance
    if library_dir.is_dir():
        return "library", library_dir, library_dir / MEMORY_REL
    legacy_dir = owner / GHOST_FS / instance
    if legacy_dir.is_dir():
        return "data", legacy_dir, legacy_dir / MEMORY_REL
    return None


def choose_owner_and_instance(owner_arg: str | None, instance_arg: str | None) -> tuple[Path, str]:
    owners = [Path(owner_arg).expanduser()] if owner_arg else default_owner_roots()
    owners = [p for p in owners if p.is_dir()]
    if not owners:
        raise TransferError(MISSING, "找不到 Cindy owner 目录（可用 --owner 指定）")

    if instance_arg:
        if owner_arg:
            return owners[0], instance_arg
        for owner in owners:
            if (owner / LIBRARIES / instance_arg).is_dir():
                return owner, instance_arg
            if (owner / GHOST_FS / instance_arg).is_dir():
                return owner, instance_arg
            if instance_arg in active_instances(owner):
                return owner, instance_arg
        return owners[0], instance_arg

    for owner in owners:
        instances = active_instances(owner)
        active = [
            key for key, record in sorted(instances.items())
            if isinstance(record, dict) and record.get("active") is True
        ]
        if active:
            return owner, active[0]
    raise TransferError(MISSING, "plugin-instances.v2.json 里没有 active 实例（可用 --owner/--instance 指定）")


def plugin_version() -> str | None:
    try:
        manifest = json.loads((REPO / ".cindy-plugin" / "ghost.json").read_text(encoding="utf-8"))
        version = manifest.get("version")
        return version if isinstance(version, str) else None
    except Exception:
        return None


def normalize_payload(value) -> dict:
    source = value if isinstance(value, dict) else {}
    scopes = source.get("scopes") if isinstance(source.get("scopes"), dict) else {}
    return {
        "version": 1,
        "updatedAt": int(source.get("updatedAt") or 0),
        "clearedAt": int(source.get("clearedAt") or 0),
        "dropped": int(source.get("dropped") or 0),
        "scopes": scopes,
    }


def payload_counts(payload: dict) -> tuple[int, int]:
    scopes = payload.get("scopes") if isinstance(payload.get("scopes"), dict) else {}
    entries = 0
    for scope in scopes.values():
        if isinstance(scope, dict) and isinstance(scope.get("entries"), list):
            entries += len(scope["entries"])
    return len(scopes), entries


def unwrap_and_validate(raw_bytes: bytes) -> tuple[dict, dict]:
    if len(raw_bytes) > MAX_BYTES:
        raise TransferError(INVALID, "文件超过 512KB 上限")
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise TransferError(INVALID, f"不是合法 UTF-8 JSON：{type(exc).__name__}")
    if not isinstance(parsed, dict):
        raise TransferError(INVALID, "顶层必须是 JSON 对象")
    wrapper: dict = {}
    payload = parsed
    if "format" in parsed:
        if parsed.get("format") != FORMAT:
            raise TransferError(INVALID, f"format 不是 {FORMAT}")
        if parsed.get("version") != 1:
            raise TransferError(INVALID, "只支持 version 1 的导出文件")
        if not isinstance(parsed.get("payload"), dict):
            raise TransferError(INVALID, "导出文件缺少 payload 对象")
        wrapper = parsed
        payload = parsed["payload"]
    scopes = payload.get("scopes")
    if not isinstance(scopes, dict):
        raise TransferError(INVALID, "payload 缺少 scopes 对象")
    if len(scopes) > MAX_SCOPES:
        raise TransferError(INVALID, "项目分片数超过上限")
    total = 0
    for key, scope in scopes.items():
        if not isinstance(key, str) or not SCOPE_KEY_RE.match(key):
            raise TransferError(INVALID, f"非法项目分片 key：{key!r}")
        if not isinstance(scope, dict):
            raise TransferError(INVALID, "项目分片形状非法")
        entries = scope.get("entries", [])
        if not isinstance(entries, list):
            raise TransferError(INVALID, "项目分片缺少 entries 数组")
        if scope.get("dir") is not None and (not isinstance(scope.get("dir"), str) or len(scope["dir"]) > 500):
            raise TransferError(INVALID, "项目目录字段非法")
        for entry in entries:
            if not isinstance(entry, dict):
                raise TransferError(INVALID, "条目必须是对象")
            for field, limit in (
                ("error_sig", 400), ("working_approach", 400),
                ("anti_pattern", 400), ("verify_cmd", 200),
            ):
                value = entry.get(field)
                if value is not None and (not isinstance(value, str) or len(value) > limit):
                    raise TransferError(INVALID, f"条目字段 {field} 非法或超过上限")
            if entry.get("target_scope") is not None and not isinstance(entry.get("target_scope"), list):
                raise TransferError(INVALID, "target_scope 必须是数组")
            if entry.get("variants") is not None and not isinstance(entry.get("variants"), list):
                raise TransferError(INVALID, "variants 必须是数组")
        total += len(entries)
    if total > MAX_ENTRIES:
        raise TransferError(INVALID, "条目数超过 2000 上限")
    normalized = normalize_payload(payload)
    if wrapper:
        source = wrapper.get("source")
        wrapper = {
            "format": FORMAT,
            "version": 1,
            "exportedAt": int(wrapper.get("exportedAt") or 0),
            "source": source if isinstance(source, dict) else {},
            "payload": normalized,
        }
    return wrapper, normalized


def entry_key(entry: dict) -> str:
    entry_id = entry.get("id")
    if isinstance(entry_id, str) and entry_id:
        return "id:" + entry_id
    return "sig:" + str(entry.get("error_sig") or "")


def clone_json(value):
    return json.loads(json.dumps(value, ensure_ascii=False))


def merge_variants(left, right) -> list:
    merged = []
    seen = set()
    for items in (left, right):
        if not isinstance(items, list):
            continue
        for variant in items:
            if not isinstance(variant, dict):
                continue
            key = (
                str(variant.get("working_approach") or ""),
                str(variant.get("session") or ""),
                str(variant.get("at") if variant.get("at") is not None else ""),
            )
            if key in seen:
                continue
            seen.add(key)
            merged.append(clone_json(variant))
    return merged[-MAX_VARIANTS:]


def memory_count(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def memory_timestamp(value) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    return int(number) if number > 0 and number != float("inf") else 0


def merge_entries(left: dict, right: dict) -> dict:
    left_at = int(left.get("updatedAt") or 0)
    right_at = int(right.get("updatedAt") or 0)
    base, other = (right, left) if right_at > left_at else (left, right)
    out = clone_json(base)
    if not out.get("id") and other.get("id"):
        out["id"] = other["id"]
    out["updatedAt"] = max(left_at, right_at)
    # 反馈计数/时间戳与 hits 一样取较大值（避免把同一份证据相加）；旧条目缺字段按 0 读。
    for field in ("hits", "injected", "adopted"):
        out[field] = max(memory_count(left.get(field)), memory_count(right.get(field)))
    for field in ("lastHitAt", "lastInjectedAt", "lastAdoptedAt"):
        out[field] = max(memory_timestamp(left.get(field)), memory_timestamp(right.get(field)))
    variants = merge_variants(left.get("variants"), right.get("variants"))
    if variants:
        out["variants"] = variants
    else:
        out.pop("variants", None)
    return out


def prune_payload(payload: dict) -> dict:
    scopes = payload.get("scopes") if isinstance(payload.get("scopes"), dict) else {}
    total = 0
    for key in list(scopes.keys()):
        scope = scopes[key]
        entries = scope.get("entries") if isinstance(scope.get("entries"), list) else []
        if len(entries) > MAX_TOTAL_ENTRIES:
            entries = sorted(entries, key=lambda e: int(e.get("updatedAt") or 0), reverse=True)[:MAX_TOTAL_ENTRIES]
            scope["entries"] = entries
        if not entries:
            scopes.pop(key, None)
            continue
        total += len(entries)
    while total > MAX_TOTAL_ENTRIES and len(scopes) > 1:
        oldest_key = None
        oldest_at = None
        for key, scope in scopes.items():
            entries = scope.get("entries") or []
            newest = max((int(e.get("updatedAt") or 0) for e in entries), default=0)
            if oldest_at is None or newest < oldest_at:
                oldest_at = newest
                oldest_key = key
        if oldest_key is None:
            break
        total -= len(scopes[oldest_key].get("entries") or [])
        scopes.pop(oldest_key, None)
    while len(scopes) > MAX_TOTAL_SCOPES:
        oldest_key = None
        oldest_at = None
        for key, scope in scopes.items():
            stamp = int(scope.get("updatedAt") or 0)
            if oldest_at is None or stamp < oldest_at:
                oldest_at = stamp
                oldest_key = key
        if oldest_key is None:
            break
        scopes.pop(oldest_key, None)
    payload["scopes"] = scopes
    return payload


def merge_payloads(primary: dict, secondary: dict) -> dict:
    a = normalize_payload(primary)
    b = normalize_payload(secondary)
    cleared = max(a["clearedAt"], b["clearedAt"])
    result = {
        "version": 1,
        "updatedAt": max(a["updatedAt"], b["updatedAt"]),
        "clearedAt": cleared,
        "dropped": max(a["dropped"], b["dropped"]),
        "scopes": {},
    }
    scope_keys: list[str] = []
    seen = set()
    for source in (a, b):
        for key in source["scopes"]:
            if key not in seen:
                seen.add(key)
                scope_keys.append(key)
    for key in scope_keys:
        sa = a["scopes"].get(key) if isinstance(a["scopes"].get(key), dict) else {}
        sb = b["scopes"].get(key) if isinstance(b["scopes"].get(key), dict) else {}
        merged: dict[str, dict] = {}
        for source in (sa, sb):
            entries = source.get("entries") if isinstance(source.get("entries"), list) else []
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                stamp = int(entry.get("updatedAt") or 0)
                if cleared > 0 and stamp <= cleared:
                    continue
                key_e = entry_key(entry)
                if key_e in merged:
                    merged[key_e] = merge_entries(merged[key_e], entry)
                else:
                    merged[key_e] = clone_json(entry)
        entries = sorted(
            merged.values(), key=lambda e: int(e.get("updatedAt") or 0), reverse=True
        )
        if not entries:
            continue
        newer = sb if int(sb.get("updatedAt") or 0) > int(sa.get("updatedAt") or 0) else sa
        directory = (
            (newer.get("dir") if isinstance(newer.get("dir"), str) else "")
            or (sa.get("dir") if isinstance(sa.get("dir"), str) else "")
            or (sb.get("dir") if isinstance(sb.get("dir"), str) else "")
        )
        updated = max(
            [int(sa.get("updatedAt") or 0), int(sb.get("updatedAt") or 0)]
            + [int(e.get("updatedAt") or 0) for e in entries]
        )
        result["scopes"][key] = {"dir": directory, "updatedAt": updated, "entries": entries}
    return prune_payload(result)


def backup_path_for(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    candidate = path.with_name(path.name + f".bak-{stamp}")
    counter = 1
    while candidate.exists():
        candidate = path.with_name(path.name + f".bak-{stamp}-{counter}")
        counter += 1
    return candidate


def export_action(args) -> int:
    owner, instance = choose_owner_and_instance(args.owner, args.instance)
    location = resolve_memory_location(owner, instance)
    if location is None:
        raise TransferError(
            MISSING,
            f"A 层实例目录不存在：实例 {instance}（已查 {owner / LIBRARIES / instance} 与 {owner / GHOST_FS / instance}）",
        )
    backend, _, source = location
    if not source.is_file():
        raise TransferError(
            MISSING,
            f"A 层文件不存在：{source}（实例 {instance}，权威后端 {backend} 还没有本地经验）",
        )
    target = Path(args.export).expanduser()
    if target.exists() and not args.force:
        raise TransferError(INVALID, f"导出目标已存在：{target}（加 --force 才覆盖，并会保留 .bak）")
    try:
        raw = source.read_bytes()
        payload = json.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise TransferError(INVALID, f"读取源文件失败或 JSON 非法：{type(exc).__name__}")
    normalized = normalize_payload(payload)
    wrapper = {
        "format": FORMAT,
        "version": 1,
        "exportedAt": int(time.time() * 1000),
        "source": {
            "pluginVersion": plugin_version(),
            "channel": "official",
            "storage": backend,
            "owner": str(owner),
            "instance": instance,
        },
        "payload": normalized,
    }
    if target.exists():
        backup = backup_path_for(target)
        shutil.copy2(target, backup)
        print(f"已备份旧导出目标：{backup}")
    target.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(wrapper, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    target.write_bytes(data)
    if os.name != "nt":
        os.chmod(target, 0o600)
    else:
        print("提示：该文件包含私有排障内容，请放在仅本人可读的目录（Windows 未设置 POSIX 0600）。")
    scopes, entries = payload_counts(normalized)
    sha = hashlib.sha256(data).hexdigest()
    print(f"已导出实例 {instance} -> {target}")
    print(f"scopes={scopes} entries={entries} bytes={len(data)} sha256={sha}")
    return OK


def verify_action(args) -> int:
    path = Path(args.verify).expanduser()
    if not path.is_file():
        raise TransferError(MISSING, f"文件不存在：{path}")
    raw = path.read_bytes()
    wrapper, payload = unwrap_and_validate(raw)
    scopes, entries = payload_counts(payload)
    sha = hashlib.sha256(raw).hexdigest()
    print(f"文件：{path}")
    print(f"format={wrapper.get('format', 'bare local.json')} version={wrapper.get('version', payload.get('version', 1))}")
    print(f"sha256={sha}")
    print(f"scopes={scopes} entries={entries} dropped={payload.get('dropped', 0)} clearedAt={payload.get('clearedAt', 0)}")
    print("verify: OK")
    return OK


def import_action(args) -> int:
    path = Path(args.import_path).expanduser()
    if not path.is_file():
        raise TransferError(MISSING, f"导入文件不存在：{path}")
    _, imported = unwrap_and_validate(path.read_bytes())
    owner, instance = choose_owner_and_instance(args.owner, args.instance)
    location = resolve_memory_location(owner, instance)
    if location is None:
        raise TransferError(
            MISSING,
            f"目标实例目录不存在：实例 {instance}（已查 {owner / LIBRARIES / instance} 与 {owner / GHOST_FS / instance}）。"
            "请先在目标通道安装一次插件，再重试导入。",
        )
    backend, _, target = location
    mode = args.mode
    print(
        f"目标：owner={owner} instance={instance} storage={backend} file={target} "
        f"mode={mode} dry_run={bool(args.dry_run)}"
    )
    if not args.dry_run:
        print("提醒：写入前请先退出 Cindy，避免运行中的插件与你竞态写同一文件。")
    existing = None
    if target.is_file():
        if mode == "merge":
            try:
                existing = normalize_payload(json.loads(target.read_text(encoding="utf-8")))
            except Exception as exc:
                raise TransferError(INVALID, f"目标 A 层文件非法，拒绝覆盖：{target}（{type(exc).__name__}）")
        else:
            try:
                existing = normalize_payload(json.loads(target.read_text(encoding="utf-8")))
            except Exception:
                existing = None
    if mode == "merge":
        result_payload = merge_payloads(existing or normalize_payload({}), imported)
        before_scopes, before_entries = payload_counts(existing or normalize_payload({}))
        after_scopes, after_entries = payload_counts(result_payload)
        print(
            f"merge: scopes {before_scopes}->{after_scopes}, entries {before_entries}->{after_entries}, "
            f"clearedAt={result_payload['clearedAt']}"
        )
    else:
        result_payload = prune_payload(normalize_payload(imported))
        scopes, entries = payload_counts(result_payload)
        print(f"replace: scopes={scopes}, entries={entries}, clearedAt={result_payload['clearedAt']}")
    if args.dry_run:
        print("dry-run: 未写入任何文件")
        return OK
    if mode == "replace" and target.is_file():
        backup = backup_path_for(target)
        shutil.copy2(target, backup)
        print(f"已备份原文件：{backup}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已写入：{target}")
    return OK


def main(argv: list[str] | None = None) -> int:
    force_utf8_streams()
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--export", metavar="FILE", dest="export", help="导出指定/active 实例的 A 层")
    group.add_argument("--import", metavar="FILE", dest="import_path", help="导入到指定/active 实例")
    group.add_argument("--verify", metavar="FILE", dest="verify", help="只读核对导出文件")
    parser.add_argument("--owner", help="Cindy owner 目录（默认自动找）")
    parser.add_argument("--instance", help="实例键，如 _ns__local__misakanet / _root__misakanet")
    parser.add_argument("--to-active", action="store_true", help="导入到当前 active 实例（默认行为）")
    parser.add_argument("--mode", choices=["merge", "replace"], default="merge", help="导入模式（默认 merge）")
    parser.add_argument("--dry-run", action="store_true", help="只预览，不写文件")
    parser.add_argument("--force", action="store_true", help="--export 覆盖已有目标（先留 .bak）")
    args = parser.parse_args(argv)
    try:
        if args.export:
            return export_action(args)
        if args.verify:
            return verify_action(args)
        if args.instance and args.to_active:
            raise TransferError(INVALID, "--instance 与 --to-active 不能同时给")
        return import_action(args)
    except TransferError as exc:
        force_utf8_streams()
        print(f"ERROR({exc.code}): {exc.message}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":
    sys.exit(main())
