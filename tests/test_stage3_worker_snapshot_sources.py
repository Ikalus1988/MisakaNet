#!/usr/bin/env python3
"""Stage 3 G4: worker fallback reads must target the D1-projected R2 host, not Git raw paths."""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HANDLERS = REPO / "workers" / "lib" / "handlers.js"
WORKER = REPO / "workers" / "register-proxy-sw.js"


def test_public_data_base_is_the_public_r2_host():
    text = HANDLERS.read_text(encoding="utf-8")
    m = re.search(r'const\s+PUBLIC_DATA_BASE\s*=\s*"([^"]+)"', text)
    assert m, "PUBLIC_DATA_BASE constant missing"
    assert m.group(1) == "https://data.misakanet.org/data"


def test_snapshot_urls_derive_from_the_public_data_base_without_git_raw():
    text = WORKER.read_text(encoding="utf-8")
    m = re.search(r"const SNAPSHOT_URLS = \{(?P<body>.*?)\n\};", text, re.S)
    assert m, "SNAPSHOT_URLS block missing"
    body = m.group("body")
    assert "${PUBLIC_DATA_BASE}/lessons-lite.json" in body
    assert "${PUBLIC_DATA_BASE}/lessons.json" in body
    assert "raw.githubusercontent.com" not in body
