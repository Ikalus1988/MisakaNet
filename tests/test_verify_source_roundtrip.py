#!/usr/bin/env python3
"""Tests for scripts/verify_source_roundtrip.py, the lesson_source schema, and backup coverage."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import scripts.sync_lessons_to_d1 as sync
import scripts.verify_source_roundtrip as verify

REPO = Path(__file__).resolve().parent.parent


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _row(path: Path, repo_root: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    fm_raw, body, has_fm = sync.split_source(text)
    return {
        "path": path.relative_to(repo_root).as_posix(),
        "id": path.stem,
        "content_full": body,
        "frontmatter_raw": fm_raw,
        "has_frontmatter": 1 if has_fm else 0,
        "source_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


YAML = "---\ndomain: testing\ntitle: \"Y\"\n---\n# Y\n\n## Problem\np\n"
PLAIN = "# No frontmatter\n\n## Problem\np\n"


def _fixture(tmp_path, monkeypatch):
    root = tmp_path / "lessons"
    core = _write(root, "core/yaml.md", YAML)
    _write(root, "core/plain.md", PLAIN)
    mirror = _write(root, "en/yaml.md", YAML.replace("title: \"Y\"", "title: \"Mirror\""))
    _write(root, "templates/skip.md", "template")
    _write(root, "README.md", "readme")
    monkeypatch.setattr(sync, "REPO", tmp_path)
    monkeypatch.setattr(verify, "REPO", tmp_path)
    monkeypatch.setattr(verify, "LESSONS_DIR", root)
    rows = {_row(p, tmp_path)["path"]: _row(p, tmp_path) for p in (core, mirror)}
    return root, rows


def test_all_sources_roundtrip_including_mirrors(tmp_path, monkeypatch):
    root, rows = _fixture(tmp_path, monkeypatch)
    # plain.md has no row yet -> missing
    report = verify.verify(root, tmp_path, rows)
    assert report["categories"]["missing_in_d1"] == ["lessons/core/plain.md"]
    assert report["summary"]["blocking"] == 1

    plain = root / "core" / "plain.md"
    rows[plain.relative_to(tmp_path).as_posix()] = _row(plain, tmp_path)
    report = verify.verify(root, tmp_path, rows)
    assert report["summary"]["blocking"] == 0
    assert report["summary"]["verified"] == 3
    assert report["summary"]["candidate_files"] == 3, "mirrors count; templates/README do not"
    assert report["categories"]["extra_in_d1"] == []


def test_reconstruct_rules_are_exact(tmp_path):
    fm_raw, body, has_fm = sync.split_source(YAML)
    assert has_fm and "---\n" + fm_raw + "\n---" + body == YAML
    assert verify.reconstruct({"has_frontmatter": 1, "frontmatter_raw": fm_raw,
                               "content_full": body}) == YAML
    fm_raw, body, has_fm = sync.split_source(PLAIN)
    assert not has_fm
    assert verify.reconstruct({"has_frontmatter": 0, "frontmatter_raw": "",
                               "content_full": body}) == PLAIN


def test_mismatch_categories(tmp_path, monkeypatch):
    root, rows = _fixture(tmp_path, monkeypatch)
    plain = root / "core" / "plain.md"
    rows[plain.relative_to(tmp_path).as_posix()] = _row(plain, tmp_path)

    bad_sha = "lessons/core/yaml.md"
    rows[bad_sha]["source_sha256"] = "0" * 64
    bad_roundtrip = "lessons/core/plain.md"
    rows[bad_roundtrip]["content_full"] = rows[bad_roundtrip]["content_full"] + "tampered"
    bad_id = "lessons/en/yaml.md"
    rows[bad_id]["id"] = "wrong-id"
    rows["lessons/core/ghost.md"] = {"path": "lessons/core/ghost.md", "id": "ghost"}

    report = verify.verify(root, tmp_path, rows)
    cats = report["categories"]
    assert cats["sha_mismatch"] == [bad_sha]
    assert cats["roundtrip_mismatch"] == [bad_roundtrip]
    assert cats["id_mismatch"] == [bad_id]
    assert cats["extra_in_d1"] == ["lessons/core/ghost.md"]
    assert report["summary"]["blocking"] == 3
    assert json.dumps(report, sort_keys=True) == json.dumps(
        verify.verify(root, tmp_path, rows), sort_keys=True), "report must be deterministic"


def test_cli_exit_codes_and_report(tmp_path, monkeypatch, capsys):
    root, rows = _fixture(tmp_path, monkeypatch)
    plain = root / "core" / "plain.md"
    rows[plain.relative_to(tmp_path).as_posix()] = _row(plain, tmp_path)
    monkeypatch.setattr(verify, "fetch_d1_sources", lambda db: rows)
    out = tmp_path / "report.json"
    monkeypatch.setattr(sys, "argv", ["verify_source_roundtrip.py", "--report", str(out)])
    assert verify.main() == 0
    assert json.loads(out.read_text(encoding="utf-8"))["summary"]["verified"] == 3

    monkeypatch.setattr(verify, "fetch_d1_sources", lambda db: None)
    monkeypatch.setattr(sys, "argv", ["verify_source_roundtrip.py"])
    assert verify.main() == 2
    assert "could not read D1 lesson_source" in capsys.readouterr().err


def test_fetch_d1_sources_chunks_and_fails_closed(monkeypatch):
    paths = [f"lessons/core/l{i:03d}.md" for i in range(201)]
    calls = []

    def fake_query(db, sql, **kwargs):
        calls.append(sql)
        if sql == "SELECT path FROM lesson_source":
            return [{"path": p} for p in paths]
        quoted = sql.split("WHERE path IN (", 1)[1].rstrip(")")
        keys = [x.strip().strip("'") for x in quoted.split(",")]
        return [{"path": k} for k in keys]

    monkeypatch.setattr(verify, "d1_query", fake_query)
    rows = verify.fetch_d1_sources("db")
    assert set(rows) == set(paths)
    assert len(calls) == 3, "1 path query + 2 chunks (200 + 1)"

    monkeypatch.setattr(verify, "d1_query", lambda db, sql, **kw: None)
    assert verify.fetch_d1_sources("db") is None


def test_schema_and_backup_cover_lesson_source(tmp_path, monkeypatch):
    schema = (REPO / "workers" / "d1" / "schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS lesson_source" in schema
    for col in ("path", "id", "content_full", "frontmatter_raw", "has_frontmatter",
                "source_sha256", "archived_at"):
        assert col in schema
    assert "PRIMARY KEY" in schema.split("CREATE TABLE IF NOT EXISTS lesson_source", 1)[1]
    assert "ALTER TABLE" not in schema.split("CREATE TABLE IF NOT EXISTS lesson_source", 1)[1].split(");", 1)[0]

    backup = (REPO / ".github" / "workflows" / "d1-backup.yml").read_text(encoding="utf-8")
    assert "lesson_source" in backup and 'TABLES="' in backup, (
        "d1-backup.yml must export lesson_source or the raw archive is never backed up")
