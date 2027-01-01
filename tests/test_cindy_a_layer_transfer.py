#!/usr/bin/env python3
"""Offline A-layer transfer script: roundtrip, merge rules, overwrite refusal, verify, dry-run.

The script is the fallback for moving the local A layer between local and market instance keys
(and for taking a snapshot before uninstalling). It must never silently overwrite a file or let
clearedAt-old data resurrect — the same invariants the plugin's settings import enforces.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "cindy_a_layer_transfer.py"

ACTIVE = "_ns__local__misakanet"
OTHER = "_root__misakanet"


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def entry(entry_id: str, updated: int, approach: str | None = None) -> dict:
    approach = approach or f"fix {entry_id}"
    return {
        "id": entry_id,
        "error_sig": f"pytest failed {entry_id}",
        "target_scope": ["C:/proj/app.py"],
        "working_approach": approach,
        "anti_pattern": f"old {entry_id}",
        "verify_cmd": "pytest -q",
        "createdAt": updated,
        "updatedAt": updated,
        "hits": 0,
        "variants": [{
            "working_approach": approach,
            "anti_pattern": f"old {entry_id}",
            "verify_cmd": "pytest -q",
            "target_scope": ["C:/proj/app.py"],
            "at": updated,
            "session": "s-" + entry_id,
        }],
    }


def payload(entries: list[dict], *, cleared_at: int = 0, updated_at: int | None = None) -> dict:
    updated_at = updated_at if updated_at is not None else max((e["updatedAt"] for e in entries), default=0)
    return {
        "version": 1,
        "updatedAt": updated_at,
        "clearedAt": cleared_at,
        "dropped": 0,
        "scopes": {
            "s1": {
                "dir": "C:/proj",
                "updatedAt": updated_at,
                "entries": entries,
            }
        },
    }


def make_owner(root: Path, *, instances: dict[str, dict | None] | None = None, active: str = ACTIVE) -> Path:
    owner = root / "owner"
    state = owner / "ghost-install-state" / "plugin-instances.v2.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    instances = instances if instances is not None else {ACTIVE: payload([entry("a", 1000)])}
    records = {}
    for key in instances:
        instance_dir = owner / "ghost-fs" / key
        instance_dir.mkdir(parents=True, exist_ok=True)
        records[key] = {"instanceKey": key, "active": key == active}
        doc = instances.get(key)
        if doc is not None:
            memory = instance_dir / "memory" / "local.json"
            memory.parent.mkdir(parents=True, exist_ok=True)
            memory.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    state.write_text(json.dumps({"schemaVersion": 2, "instances": records}, ensure_ascii=False), encoding="utf-8")
    return owner


def memory_path(owner: Path, instance: str, storage: str = "ghost-fs") -> Path:
    return owner / storage / instance / "memory" / "local.json"


def add_library_memory(owner: Path, instance: str, doc: dict | None) -> Path:
    instance_dir = owner / "libraries" / instance
    instance_dir.mkdir(parents=True, exist_ok=True)
    path = instance_dir / "memory" / "local.json"
    if doc is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return path


def read_memory(owner: Path, instance: str, storage: str = "ghost-fs") -> dict:
    return json.loads(memory_path(owner, instance, storage).read_text(encoding="utf-8"))


def test_export_verify_roundtrip_into_another_instance(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("a", 1000)]), OTHER: None})
    exported = tmp_path / "a-layer.json"
    result = run("--owner", str(owner), "--export", str(exported))
    assert result.returncode == 0, result.stdout + result.stderr
    doc = json.loads(exported.read_text(encoding="utf-8"))
    assert doc["format"] == "misakanet-a-layer"
    assert doc["version"] == 1
    assert doc["payload"]["scopes"]["s1"]["entries"][0]["id"] == "a"

    verify = run("--verify", str(exported))
    assert verify.returncode == 0, verify.stdout + verify.stderr
    assert "verify: OK" in verify.stdout
    assert "sha256=" in verify.stdout
    assert "entries=1" in verify.stdout

    imported = run(
        "--owner", str(owner), "--instance", OTHER, "--import", str(exported), "--mode", "merge"
    )
    assert imported.returncode == 0, imported.stdout + imported.stderr
    assert "请先退出 Cindy" in imported.stdout
    assert read_memory(owner, OTHER)["scopes"]["s1"]["entries"][0]["id"] == "a"


def test_bare_local_json_is_accepted_for_import(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("a", 1000)]), OTHER: None})
    bare = tmp_path / "local.json"
    bare.write_text(json.dumps(payload([entry("bare", 2000)]), ensure_ascii=False), encoding="utf-8")
    result = run("--owner", str(owner), "--instance", OTHER, "--import", str(bare), "--mode", "merge")
    assert result.returncode == 0, result.stdout + result.stderr
    assert read_memory(owner, OTHER)["scopes"]["s1"]["entries"][0]["id"] == "bare"


def test_merge_keeps_newer_local_data_and_adds_imported_entries(tmp_path: Path):
    target_doc = payload([entry("local-new", 2000), entry("shared", 1800, "local fix")])
    owner = make_owner(tmp_path, instances={ACTIVE: target_doc, OTHER: None})
    exported_old = payload([entry("shared", 1200, "old fix"), entry("imported", 1500)])
    export_file = tmp_path / "old.json"
    export_file.write_text(json.dumps(exported_old, ensure_ascii=False), encoding="utf-8")
    result = run("--owner", str(owner), "--import", str(export_file), "--mode", "merge")
    assert result.returncode == 0, result.stdout + result.stderr
    merged = read_memory(owner, ACTIVE)
    entries = {e["id"]: e for e in merged["scopes"]["s1"]["entries"]}
    assert set(entries) == {"local-new", "shared", "imported"}
    assert entries["shared"]["updatedAt"] == 1800
    assert entries["shared"]["working_approach"] == "local fix"
    # local-new was not wiped by the merge
    assert entries["local-new"]["updatedAt"] == 2000


def test_cleared_at_watermark_blocks_old_entries_from_resurrecting(tmp_path: Path):
    target_doc = payload([entry("keep", 4000)], cleared_at=3000, updated_at=4000)
    owner = make_owner(tmp_path, instances={ACTIVE: target_doc})
    old_file = tmp_path / "old.json"
    old_file.write_text(json.dumps(payload([entry("old", 2000)], cleared_at=0), ensure_ascii=False), encoding="utf-8")
    result = run("--owner", str(owner), "--import", str(old_file), "--mode", "merge")
    assert result.returncode == 0, result.stdout + result.stderr
    merged = read_memory(owner, ACTIVE)
    assert merged["clearedAt"] == 3000
    ids = [e["id"] for e in merged["scopes"]["s1"]["entries"]]
    assert ids == ["keep"], f"old cleared entry must not come back: {ids}"


def test_target_instance_must_exist_before_import(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("a", 1000)])})
    import_file = tmp_path / "in.json"
    import_file.write_text(json.dumps(payload([entry("b", 2000)]), ensure_ascii=False), encoding="utf-8")
    result = run("--owner", str(owner), "--instance", "_root__misakanet", "--import", str(import_file))
    assert result.returncode == 2
    assert "先在目标通道安装一次插件" in result.stderr


def test_export_refuses_overwrite_without_force_and_keeps_backup_with_force(tmp_path: Path):
    owner = make_owner(tmp_path)
    out = tmp_path / "snapshot.json"
    out.write_text("existing", encoding="utf-8")
    refused = run("--owner", str(owner), "--export", str(out))
    assert refused.returncode == 3
    assert "--force" in refused.stderr
    assert out.read_text(encoding="utf-8") == "existing", "refused export must not touch the file"

    forced = run("--owner", str(owner), "--export", str(out), "--force")
    assert forced.returncode == 0, forced.stdout + forced.stderr
    assert json.loads(out.read_text(encoding="utf-8"))["format"] == "misakanet-a-layer"
    backups = list(tmp_path.glob("snapshot.json.bak-*"))
    assert backups, "force overwrite must leave a .bak copy"
    assert backups[0].read_text(encoding="utf-8") == "existing"


def test_replace_backs_up_and_dry_run_writes_nothing(tmp_path: Path):
    original = payload([entry("old", 1000)])
    owner = make_owner(tmp_path, instances={ACTIVE: original})
    replacement = tmp_path / "new.json"
    replacement.write_text(json.dumps(payload([entry("new", 3000)]), ensure_ascii=False), encoding="utf-8")

    dry = run("--owner", str(owner), "--import", str(replacement), "--mode", "replace", "--dry-run")
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert "dry-run" in dry.stdout
    assert read_memory(owner, ACTIVE)["scopes"]["s1"]["entries"][0]["id"] == "old"
    assert not list((owner / "ghost-fs" / ACTIVE / "memory").glob("local.json.bak-*"))

    real = run("--owner", str(owner), "--import", str(replacement), "--mode", "replace")
    assert real.returncode == 0, real.stdout + real.stderr
    assert read_memory(owner, ACTIVE)["scopes"]["s1"]["entries"][0]["id"] == "new"
    backups = list((owner / "ghost-fs" / ACTIVE / "memory").glob("local.json.bak-*"))
    assert backups, "replace must back up the old file first"
    assert json.loads(backups[0].read_text(encoding="utf-8"))["scopes"]["s1"]["entries"][0]["id"] == "old"


def test_verify_reports_missing_and_invalid_with_distinct_codes(tmp_path: Path):
    missing = run("--verify", str(tmp_path / "missing.json"))
    assert missing.returncode == 2
    bad = tmp_path / "bad.json"
    bad.write_text('{"format":"something-else"}', encoding="utf-8")
    invalid = run("--verify", str(bad))
    assert invalid.returncode == 3
    assert "ERROR(3)" in invalid.stderr


def test_export_missing_a_layer_is_exit_2(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: None})
    result = run("--owner", str(owner), "--export", str(tmp_path / "out.json"))
    assert result.returncode == 2
    assert "A 层文件不存在" in result.stderr


def test_export_prefers_library_over_stale_ghost_fs_backup(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("legacy", 1000)])})
    add_library_memory(owner, ACTIVE, payload([entry("library", 3000)]))
    exported = tmp_path / "authoritative.json"
    result = run("--owner", str(owner), "--export", str(exported))
    assert result.returncode == 0, result.stdout + result.stderr
    doc = json.loads(exported.read_text(encoding="utf-8"))
    assert doc["source"]["storage"] == "library"
    assert doc["payload"]["scopes"]["s1"]["entries"][0]["id"] == "library"


def test_library_without_memory_file_does_not_fall_back_to_legacy_snapshot(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("legacy", 1000)])})
    add_library_memory(owner, ACTIVE, None)
    exported = tmp_path / "out.json"
    result = run("--owner", str(owner), "--export", str(exported))
    assert result.returncode == 2
    assert "A 层文件不存在" in result.stderr
    assert "libraries" in result.stderr
    assert not exported.exists(), "must not export a stale ghost-fs snapshot when Library exists"


def test_import_writes_library_and_leaves_ghost_fs_backup_untouched(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("legacy", 1000)])})
    add_library_memory(owner, ACTIVE, payload([entry("local-new", 2000)]))
    legacy_path = memory_path(owner, ACTIVE)
    legacy_before = legacy_path.read_bytes()
    incoming = tmp_path / "incoming.json"
    incoming.write_text(json.dumps(payload([entry("imported", 1500)]), ensure_ascii=False), encoding="utf-8")

    result = run("--owner", str(owner), "--import", str(incoming), "--mode", "merge")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "storage=library" in result.stdout
    merged = read_memory(owner, ACTIVE, "libraries")
    ids = {e["id"] for e in merged["scopes"]["s1"]["entries"]}
    assert ids == {"local-new", "imported"}
    assert legacy_path.read_bytes() == legacy_before, "legacy ghost-fs is a read-only backup"
    assert not list((owner / "ghost-fs" / ACTIVE / "memory").glob("local.json.bak-*"))


def test_import_with_library_instance_but_empty_memory_targets_library_not_legacy(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("legacy", 1000)])})
    add_library_memory(owner, ACTIVE, None)
    legacy_path = memory_path(owner, ACTIVE)
    legacy_before = legacy_path.read_bytes()
    incoming = tmp_path / "incoming.json"
    incoming.write_text(json.dumps(payload([entry("fresh", 2500)]), ensure_ascii=False), encoding="utf-8")

    result = run("--owner", str(owner), "--import", str(incoming), "--mode", "merge")
    assert result.returncode == 0, result.stdout + result.stderr
    assert read_memory(owner, ACTIVE, "libraries")["scopes"]["s1"]["entries"][0]["id"] == "fresh"
    assert legacy_path.read_bytes() == legacy_before


def test_import_can_create_library_memory_when_only_library_instance_exists(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("active", 1000)])})
    add_library_memory(owner, OTHER, None)
    incoming = tmp_path / "incoming.json"
    incoming.write_text(json.dumps(payload([entry("market", 2200)]), ensure_ascii=False), encoding="utf-8")

    result = run("--owner", str(owner), "--instance", OTHER, "--import", str(incoming))
    assert result.returncode == 0, result.stdout + result.stderr
    assert read_memory(owner, OTHER, "libraries")["scopes"]["s1"]["entries"][0]["id"] == "market"
    assert not (owner / "ghost-fs" / OTHER).exists()


def test_replace_backs_up_next_to_authoritative_library_file(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("legacy", 1000)])})
    library_path = add_library_memory(owner, ACTIVE, payload([entry("old-library", 1000)]))
    legacy_path = memory_path(owner, ACTIVE)
    legacy_before = legacy_path.read_bytes()
    replacement = tmp_path / "replacement.json"
    replacement.write_text(json.dumps(payload([entry("replacement", 3000)]), ensure_ascii=False), encoding="utf-8")

    dry = run("--owner", str(owner), "--import", str(replacement), "--mode", "replace", "--dry-run")
    assert dry.returncode == 0, dry.stdout + dry.stderr
    assert "dry-run" in dry.stdout
    assert read_memory(owner, ACTIVE, "libraries")["scopes"]["s1"]["entries"][0]["id"] == "old-library"
    assert not list(library_path.parent.glob("local.json.bak-*"))
    assert not list(legacy_path.parent.glob("local.json.bak-*"))

    real = run("--owner", str(owner), "--import", str(replacement), "--mode", "replace")
    assert real.returncode == 0, real.stdout + real.stderr
    assert read_memory(owner, ACTIVE, "libraries")["scopes"]["s1"]["entries"][0]["id"] == "replacement"
    backups = list(library_path.parent.glob("local.json.bak-*"))
    assert backups, "replace must back up the authoritative library file first"
    assert json.loads(backups[0].read_text(encoding="utf-8"))["scopes"]["s1"]["entries"][0]["id"] == "old-library"
    assert legacy_path.read_bytes() == legacy_before
    assert not list(legacy_path.parent.glob("local.json.bak-*"))


def test_library_missing_falls_back_to_legacy_ghost_fs(tmp_path: Path):
    owner = make_owner(tmp_path, instances={ACTIVE: payload([entry("legacy-fallback", 1000)]), OTHER: None})
    add_library_memory(owner, OTHER, payload([entry("other-library", 4000)]))
    exported = tmp_path / "fallback.json"
    result = run("--owner", str(owner), "--export", str(exported))
    assert result.returncode == 0, result.stdout + result.stderr
    doc = json.loads(exported.read_text(encoding="utf-8"))
    assert doc["source"]["storage"] == "data"
    assert doc["payload"]["scopes"]["s1"]["entries"][0]["id"] == "legacy-fallback"

    incoming = tmp_path / "incoming.json"
    incoming.write_text(json.dumps(payload([entry("imported", 2000)]), ensure_ascii=False), encoding="utf-8")
    imported = run("--owner", str(owner), "--import", str(incoming), "--mode", "merge")
    assert imported.returncode == 0, imported.stdout + imported.stderr
    assert "storage=data" in imported.stdout
    ids = {e["id"] for e in read_memory(owner, ACTIVE)["scopes"]["s1"]["entries"]}
    assert ids == {"legacy-fallback", "imported"}
    assert not (owner / "libraries" / ACTIVE).exists()


def test_feedback_counters_survive_export_import_merge_and_missing_fields(tmp_path: Path):
    local_same = dict(
        entry("same", 2000, "local fix"),
        hits=3, lastHitAt=1900, injected=2, lastInjectedAt=1950,
        adopted=1, lastAdoptedAt=1850,
    )
    legacy = entry("legacy", 1000)  # older entries simply lack the feedback fields
    owner = make_owner(tmp_path, instances={ACTIVE: payload([local_same, legacy])})
    exported = tmp_path / "feedback-export.json"
    out = run("--owner", str(owner), "--export", str(exported))
    assert out.returncode == 0, out.stdout + out.stderr
    exported_doc = json.loads(exported.read_text(encoding="utf-8"))
    exported_entries = {e["id"]: e for e in exported_doc["payload"]["scopes"]["s1"]["entries"]}
    assert exported_entries["same"]["injected"] == 2
    assert exported_entries["same"]["adopted"] == 1
    assert exported_entries["same"]["lastAdoptedAt"] == 1850

    incoming = tmp_path / "incoming-feedback.json"
    imported_same = dict(
        entry("same", 1500, "imported old fix"),
        hits=5, lastHitAt=1700, injected=4, lastInjectedAt=2100,
        adopted=4, lastAdoptedAt=1750,
    )
    incoming.write_text(json.dumps({"version": 1, "updatedAt": 2100, "clearedAt": 0, "dropped": 0,
                                    "scopes": {"s1": {"dir": "C:/proj", "updatedAt": 2100,
                                                      "entries": [imported_same]}}}),
                        encoding="utf-8")
    merged = run("--owner", str(owner), "--import", str(incoming), "--mode", "merge")
    assert merged.returncode == 0, merged.stdout + merged.stderr
    entries = {e["id"]: e for e in read_memory(owner, ACTIVE)["scopes"]["s1"]["entries"]}
    same = entries["same"]
    assert same["hits"] == 5
    assert same["lastHitAt"] == 1900
    assert same["injected"] == 4
    assert same["lastInjectedAt"] == 2100
    assert same["adopted"] == 4
    assert same["lastAdoptedAt"] == 1850
    assert entries["legacy"].get("injected") is None, "old entries remain readable without fake counters"
