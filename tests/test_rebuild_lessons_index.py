#!/usr/bin/env python3
"""Tests for scripts/rebuild_lessons_index.py (D1 snapshot input)."""
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "rebuild_lessons_index.py"
sys.path.insert(0, str(REPO / "tests"))

from d1_snapshot_fixture import write_repo_snapshot  # noqa: E402


@pytest.fixture(scope="module")
def snapshot_dir(tmp_path_factory) -> Path:
    return write_repo_snapshot(tmp_path_factory.mktemp("snapshot"))


def run(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def test_check_passes_after_rebuild(snapshot_dir, tmp_path):
    """--check returns 0 right after a rebuild."""
    index = tmp_path / "index.md"
    r = run("--snapshot-dir", str(snapshot_dir), "--index", str(index))
    assert r.returncode == 0, r.stderr
    r = run("--snapshot-dir", str(snapshot_dir), "--index", str(index), "--check")
    assert r.returncode == 0, f"expected 0, got {r.returncode}\n{r.stderr}"


def test_check_fails_on_stale_index(snapshot_dir, tmp_path):
    """--check returns 1 when the index drifts from the snapshot."""
    index = tmp_path / "index.md"
    assert run("--snapshot-dir", str(snapshot_dir), "--index", str(index)).returncode == 0
    original = index.read_text(encoding="utf-8")
    try:
        index.write_text(original + "\n- [Fake](core/nonexistent.md) | test | | \n", encoding="utf-8")
        r = run("--snapshot-dir", str(snapshot_dir), "--index", str(index), "--check")
        assert r.returncode == 1, f"expected 1, got {r.returncode}"
        assert "out of sync" in r.stderr
    finally:
        index.write_text(original, encoding="utf-8")


def test_deterministic_output(snapshot_dir, tmp_path):
    """Two consecutive rebuilds produce byte-identical output."""
    index = tmp_path / "index.md"
    assert run("--snapshot-dir", str(snapshot_dir), "--index", str(index)).returncode == 0
    md5_1 = index.read_bytes()
    assert run("--snapshot-dir", str(snapshot_dir), "--index", str(index)).returncode == 0
    md5_2 = index.read_bytes()
    assert md5_1 == md5_2, "output is not deterministic"


def test_all_corpus_files_covered(snapshot_dir, tmp_path):
    """Every .md lesson file (except skips) appears in the rebuilt index."""
    index = tmp_path / "index.md"
    assert run("--snapshot-dir", str(snapshot_dir), "--index", str(index)).returncode == 0
    index_content = index.read_text(encoding="utf-8")
    skip = {"README.md", "index.md", "TEMPLATE.md", "CONTRIBUTING.md"}
    for subdir in ("core", "contrib", "en"):
        d = REPO / "lessons" / subdir
        if not d.is_dir():
            continue
        for md in sorted(d.glob("*.md")):
            if md.name in skip:
                continue
            # `as_posix()`: the index stores these as URL paths, generated the same way on every
            # platform (2026-12-05 — `str(Path)` produced `core\x.md` on Windows).
            rel = md.relative_to(REPO / "lessons").as_posix()
            assert rel in index_content, f"missing from index: {rel}"


def test_it_requires_a_d1_snapshot_not_git_lessons(tmp_path):
    """Without a snapshot directory and without live D1, the script must not fall back to Git."""
    index = tmp_path / "index.md"
    env = {"PATH": __import__("os").environ.get("PATH", "")}
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "--index", str(index)],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
    )
    assert r.returncode != 0, r.stdout
    assert "D1 snapshot load failed" in r.stderr, r.stderr
    assert not index.exists()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"  {name} ... ", end="", flush=True)
            try:
                fn()
                print("PASS")
            except Exception as e:
                print(f"FAIL: {e}")
