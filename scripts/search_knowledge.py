#!/usr/bin/env python3
"""Thin wrapper for the repo-root search_knowledge.py CLI (same flags, same output)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from search_knowledge import main  # noqa: E402

if __name__ == "__main__":
    main()
