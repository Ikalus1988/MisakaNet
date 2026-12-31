#!/usr/bin/env python3
"""A layer 的存活边界：它跟着**实例键**走，不跟着人走。这个脚本给它一条真机判据。

为什么需要这个东西
------------------
2026-12-02 01:00 前后，本机的 A 层（这台电脑上「我上次怎么修的」的经验）
**在几分钟内整份消失**：`owners/<id>/ghost-fs/_ns__local__misakanet/memory/local.json`
里有 10 个项目分片、28 条经验；再看时 `ghost-fs/` 是空目录，回收站 0 项。

日志对得上：

    00:03:37  ghost uninstalled { id: '_ns/local/misakanet' }
    00:03:49  ghost installed   { id: 'misakanet', version: '1.5.35' }

**机制**：插件的数据根是 `root:'data'`，宿主把它映射到
`owners/<owner>/ghost-fs/<instanceKey>/`。实例键是「哪个通道装的、装的哪一份」的函数——
从本地构建装是 `_ns__local__misakanet`，从市场装是 `_root__misakanet`。卸载删掉那个实例的
私有目录；重装成另一个实例键就是**另一个目录**，旧数据不会搬过去。

插件**没有权限**阻止这件事：它只能写宿主给的 `data` 根。所以能做的只有两件——说清边界、
留一条可复核的判据。这就是这个脚本。

判据（真机可执行，不需要卸载自己）
----------------------------------
    # 1) 卸载/换实例**之前**：给当前 A 层拍一张快照
    python3 scripts/ci/cindy_a_layer_boundary.py --snapshot a-layer-before.json

    # 2) 卸载、重装之后：核对那张快照指向的文件还在不在、内容还对不对
    python3 scripts/ci/cindy_a_layer_boundary.py --verify a-layer-before.json
    → exit 0 : 目录与内容都还在（边界**没有**被触发）
    → exit 2 : 那个文件已经不在了（边界被触发：这一次卸载/重装吃掉了 A 层）
    → exit 3 : 文件在但内容变了（被重置或换了实例的目录，同样是一次丢失）

它只读：不改任何文件、不调宿主、不联网。`--verify` 的退出码就是判据本身，所以它可以被
`&&` / CI / 人工复核直接使用。

为什么不把它做成仓库里的门禁
----------------------------
这台机器上的 `owners/` 不在仓库里，也不在 CI 里。一个「在本机路径存在时才断言」的测试，
在没有那个路径的环境里会 skip——而 skip 的门禁会读成覆盖，这正是 `benchmarks/` 那类
「看着有门、实际没验」的形状。所以它留成一个人能跑、退出码有意义的脚本。

真实用法与已知限制
------------------
* **只覆盖 A 层的数据文件**。`checkpoint.json`（轮次计数、失败记录、沉淀草稿）也是同一机制，
  同样会没，但它不是用户自己产出的东西，丢了只是从头计数。
* **不覆盖「同一实例键内」的损坏**。同目录下写坏一个文件是另一类缺陷，由插件自己的
  degraded 逻辑处理（`memory/local.json` 读到半写内容时先不写盘）。
* 快照里存的是**路径 + 条目数 + sha256**，不存经验正文：一张判据文件不该顺手复制用户的
  私有内容。

用法：
    python3 scripts/ci/cindy_a_layer_boundary.py                 # 只读查看：现在哪个实例键有 A 层
    python3 scripts/ci/cindy_a_layer_boundary.py --snapshot F    # 拍快照
    python3 scripts/ci/cindy_a_layer_boundary.py --verify F      # 核对（退出码即结论）
    python3 scripts/ci/cindy_a_layer_boundary.py --owner <dir>   # 指定 owner 目录（默认自动找）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

MEMORY_REL = Path("memory") / "local.json"
GHOST_FS = "ghost-fs"
INSTANCE_STATE = Path("ghost-install-state") / "plugin-instances.v2.json"


def default_owner_roots() -> list[Path]:
    """Every `owners/<id>` directory under the default Cindy data dir."""
    base = Path.home() / "AppData" / "Roaming" / "Cindy" / "owners"
    if base.is_dir():
        return sorted(p for p in base.iterdir() if p.is_dir())
    # Non-Windows shapes are not where this defect was measured; say so instead of guessing.
    return []


def active_instances(owner: Path) -> dict[str, dict]:
    """instanceKey → record, from the host's own install-state file (read-only)."""
    path = owner / INSTANCE_STATE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    instances = data.get("instances")
    return instances if isinstance(instances, dict) else {}


def a_layer_dirs(owner: Path) -> list[dict]:
    """Every `ghost-fs/<instanceKey>` that carries an A-layer file, with its shape."""
    out = []
    root = owner / GHOST_FS
    if not root.is_dir():
        return out
    for instance_dir in sorted(root.iterdir()):
        if not instance_dir.is_dir():
            continue
        memory = instance_dir / MEMORY_REL
        row = {"instance": instance_dir.name, "path": str(memory), "exists": memory.is_file()}
        if row["exists"]:
            try:
                parsed = json.loads(memory.read_text(encoding="utf-8"))
            except Exception as exc:  # a half-written file is an observation, not a crash
                row["unreadable"] = f"{type(exc).__name__}"
                parsed = None
            if isinstance(parsed, dict):
                scopes = parsed.get("scopes")
                entries = 0
                if isinstance(scopes, dict):
                    for bucket in scopes.values():
                        if isinstance(bucket, dict) and isinstance(bucket.get("entries"), list):
                            entries += len(bucket["entries"])
                row["scopes"] = len(scopes) if isinstance(scopes, dict) else 0
                row["entries"] = entries
                row["dropped"] = int(parsed.get("dropped") or 0)
            row["sha256"] = hashlib.sha256(memory.read_bytes()).hexdigest()
        out.append(row)
    return out


def snapshot(owner: Path) -> dict:
    instances = active_instances(owner)
    # Only files that exist right now are worth recording: an instance that has no A layer cannot
    # lose one, and recording it would make every later verify report a loss that never happened
    # (measured on the first run of this script: gas-bridge has no A layer and was reported GONE).
    rows = [row for row in a_layer_dirs(owner) if row.get("exists") and row.get("sha256")]
    # The active instance key is the one the running plugin writes to. Everything else on disk
    # belongs to an instance the host is no longer running — which is exactly the state a
    # reinstall leaves behind.
    active = sorted(k for k, v in instances.items() if isinstance(v, dict) and v.get("active"))
    return {
        "owner": str(owner),
        "active_instances": active,
        "a_layer": rows,
        "note": (
            "A layer is per instance key: owners/<id>/ghost-fs/<instanceKey>/memory/local.json. "
            "Uninstalling an instance deletes that directory; reinstalling under a different key "
            "is a different directory, so nothing carries over."
        ),
    }


def cmd_show(owners: list[Path]) -> int:
    printed = False
    for owner in owners:
        rows = a_layer_dirs(owner)
        if not rows:
            continue
        printed = True
        active = set(sorted(k for k, v in active_instances(owner).items()
                            if isinstance(v, dict) and v.get("active")))
        print(f"== {owner} ==")
        for row in rows:
            mark = "active" if row["instance"] in active else "inactive"
            if not row["exists"]:
                print(f"  [{mark}] {row['instance']:28} no A layer")
                continue
            extra = row.get("unreadable") and f" unreadable={row['unreadable']}" or ""
            print(f"  [{mark}] {row['instance']:28} scopes={row.get('scopes')} "
                  f"entries={row.get('entries')} dropped={row.get('dropped')}{extra}")
            print(f"           {row['path']}")
    if not printed:
        print("no A layer found under the default Cindy owners directory", file=sys.stderr)
        print("pass --owner <dir> if this machine keeps its Cindy data elsewhere", file=sys.stderr)
        return 1
    return 0


def cmd_snapshot(owners: list[Path], out: Path) -> int:
    if not owners:
        print("no owner directory found; pass --owner <dir>", file=sys.stderr)
        return 1
    payload = [snap for snap in (snapshot(o) for o in owners if a_layer_dirs(o)) if snap["a_layer"]]
    if not payload:
        print("no A-layer file exists anywhere yet, nothing to snapshot", file=sys.stderr)
        return 1
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    total = sum(len(s["a_layer"]) for s in payload)
    print(f"snapshot written to {out} ({total} instance director{'y' if total == 1 else 'ies'})")
    return 0


def cmd_verify(path: Path) -> int:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"cannot read snapshot {path}: {exc}", file=sys.stderr)
        return 1
    lost: list[str] = []
    changed: list[str] = []
    kept: list[str] = []
    for snap in payload:
        for row in snap.get("a_layer", []):
            target = Path(row["path"])
            if not target.is_file():
                lost.append(row["path"])
                continue
            now = hashlib.sha256(target.read_bytes()).hexdigest()
            if now != row.get("sha256"):
                changed.append(row["path"])
            else:
                kept.append(row["path"])

    print(f"still there, unchanged : {len(kept)}")
    print(f"GONE (boundary fired)  : {len(lost)}")
    for item in lost:
        print(f"  - {item}")
    print(f"changed content        : {len(changed)}")
    for item in changed:
        print(f"  - {item}")
    if lost:
        print("\nThat A layer did not survive an uninstall / reinstall — expected, not a bug: "
              "it is keyed by instance, and the instance key is part of the path.")
        return 2
    if changed:
        print("\nThe file exists but its content is not what the snapshot recorded.")
        return 3
    print("\nThe boundary was not exercised: every recorded A-layer file is still byte-identical.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--owner", action="append", default=None,
                    help="an owners/<id> directory (repeatable); default: auto-detect")
    ap.add_argument("--snapshot", type=Path, default=None, help="write a snapshot to this path")
    ap.add_argument("--verify", type=Path, default=None, help="verify a snapshot written earlier")
    ap.add_argument("--json", action="store_true", help="print the state as JSON")
    args = ap.parse_args()

    owners = [Path(p) for p in args.owner] if args.owner else default_owner_roots()
    if args.verify:
        return cmd_verify(args.verify)
    if args.snapshot:
        return cmd_snapshot(owners, args.snapshot)
    if args.json:
        print(json.dumps([snapshot(o) for o in owners], ensure_ascii=False, indent=2))
        return 0
    return cmd_show(owners)


if __name__ == "__main__":
    sys.exit(main())
