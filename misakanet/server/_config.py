"""Shared configuration and lazy search engine imports for MCP server."""
from __future__ import annotations

import math
import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_INITIAL_REPO_ROOT = REPO_ROOT

LOCAL_ONLY_ENV = "MISAKANET_SERVER_LOCAL_ONLY"
TIMEOUT_ENV = "MISAKANET_SERVER_TIMEOUT"
DEFAULT_REMOTE_TIMEOUT = 30.0


def local_only() -> bool:
    """Return True when the operator forced this server to stay offline/local."""
    raw = (os.environ.get(LOCAL_ONLY_ENV) or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def remote_timeout() -> float:
    """Timeout for hosted-endpoint fallback calls (default 30s)."""
    raw = os.environ.get(TIMEOUT_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_REMOTE_TIMEOUT
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_REMOTE_TIMEOUT
    if not math.isfinite(value) or value <= 0:
        return DEFAULT_REMOTE_TIMEOUT
    return value


def _has_lesson_markdown(path: Path) -> bool:
    try:
        return path.is_dir() and any(p.is_file() for p in path.rglob("*.md"))
    except OSError:
        return False


def snapshot_corpus_root() -> Path | None:
    """Root of a materialized D1 corpus snapshot when ``MISAKANET_D1_CORPUS_DIR`` names one."""
    snap = os.environ.get("MISAKANET_D1_CORPUS_DIR")
    if not snap:
        return None
    root = Path(snap)
    return root if _has_lesson_markdown(root / "lessons") else None


def local_corpus_root(root: Path | None = None) -> Path:
    """Root that owns the local ``lessons/`` tree used by the stdio handlers.

    Prefer a checkout's legacy ``lessons/`` tree, then a verified D1 snapshot named by
    ``MISAKANET_D1_CORPUS_DIR`` (only for the real repo/package root, so monkeypatched test
    fixtures keep their own semantics). Falls back to ``root`` when neither is present.
    """
    candidate = Path(root if root is not None else REPO_ROOT)
    if _has_lesson_markdown(candidate / "lessons"):
        return candidate
    if (candidate / "data" / "lessons.json").is_file():
        return candidate
    try:
        if candidate.resolve() == _INITIAL_REPO_ROOT.resolve():
            snap = snapshot_corpus_root()
            if snap is not None:
                return snap
    except OSError:
        pass
    return candidate


def has_local_corpus() -> bool:
    """Whether the current repo root carries searchable local lesson data.

    Read-only: never creates directories or files. A bare ``lessons/`` directory
    with no markdown (or a bare ``data/`` directory) does not count — an
    installed wheel has no corpus, and treating an empty directory as one would
    make every search return a misleading ``no_match`` instead of falling back
    to the hosted endpoint.
    """
    root = REPO_ROOT
    try:
        if _has_lesson_markdown(root / "lessons"):
            return True
        if (root / "data" / "lessons.json").is_file():
            return True
        # Stage 5 removed the tracked Git corpus; a materialized D1 snapshot supplied through the
        # documented env var is a local corpus for that process (tests/offline fixtures use it).
        # Only honor it for the real repo root so monkeypatched fixture roots keep their semantics.
        if Path(root).resolve() == _INITIAL_REPO_ROOT.resolve():
            return snapshot_corpus_root() is not None
        return False
    except OSError:
        return False


def _init_search():
    """Lazy-init search backends. Returns (HAS_SAG, SAG_DB, HAS_BM25, sag_search)."""

    sag_search = None
    SAG_DB = REPO_ROOT / "data" / "sag.db"  # noqa: N806
    HAS_SAG = False  # noqa: N806

    try:
        from scripts.build_sag_index import search as _sag_search
        sag_search = _sag_search
        HAS_SAG = SAG_DB.exists()  # noqa: N806
    except ImportError:
        pass

    HAS_BM25 = False  # noqa: N806
    try:
        from misakanet.search.engine import (  # noqa: F401
            LESSONS,
            _load_docs_cached,
            _search_cached,
        )
        HAS_BM25 = True  # noqa: N806
    except ImportError:
        pass

    return HAS_SAG, SAG_DB, HAS_BM25, sag_search


def get_server_version() -> str:
    """Return the installed or checkout package version for MCP metadata."""
    import re
    from importlib import metadata

    try:
        return metadata.version("misakanet")
    except metadata.PackageNotFoundError:
        pyproject = REPO_ROOT / "pyproject.toml"
        if pyproject.exists():
            match = re.search(
                r'^version\s*=\s*["\']([^"\']+)["\']',
                pyproject.read_text(encoding="utf-8", errors="replace"),
                re.MULTILINE,
            )
            if match:
                return match.group(1)
    return "0.0.0"
