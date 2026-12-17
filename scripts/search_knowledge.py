#!/usr/bin/env python3
"""Thin wrapper for the repo-root search_knowledge.py CLI (same flags, same output)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) in sys.path:
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT))


def _load_root_cli():
    # Load by explicit path with a private module name. A plain
    # ``from search_knowledge import main`` resolves to *this* file when a caller
    # (e.g. tests/test_query_alias_wiring.py on Linux) puts ``scripts/`` before the
    # repo root on sys.path, creating a circular import.
    module_name = "_misakanet_root_search_knowledge_cli"
    existing = sys.modules.get(module_name)
    if existing is not None:
        return existing
    path = ROOT / "search_knowledge.py"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


_ROOT_CLI = _load_root_cli()
main = _ROOT_CLI.main

if __name__ == "__main__":
    main()
else:
    # Importing this file as ``search_knowledge`` (tests put scripts/ before the repo
    # root on sys.path) must expose the root CLI module itself, including its helpers
    # such as _scoring_query and its module globals, not a stripped wrapper.
    sys.modules[__name__] = _ROOT_CLI
