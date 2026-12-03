#!/usr/bin/env python3
"""Every lesson's `status` must be a value the *index* understands, not just the gate.

Why this exists (2026-12-03)
----------------------------
Search Console reported "Excluded by noindex tag" as a new reason for a set of pages, and 2 of the 40
affected pages should never have been in that set:

    /lessons/archive-open-failure/          -> 压缩包打不开？先别急，试这 3 步
    /lessons/fanuc-backup-extract-guide/   -> FANUC 备份打不开？先别急，试这 3 步

Both are user-facing rescue cards in `lessons/user-rescue/`. Neither carries a `status:` field. The
indexer filled the gap with a default, and the default was **`"active"`**:

    status = meta.get("status", "active")            # scripts/update_lessons_json.py

`active` is not `PUBLISHED_STATUS`, so the generator did exactly what it was told: `noindex, follow`,
a "Draft — not published" banner, and *"This lesson is `active` and may be incomplete or wrong"* on a
Chinese-language rescue card written for people searching "压缩包打不开". The pages were also listed
normally on `/topics/devops/` and `/topics/fanuc/`, so the entry point and the landing page disagreed.

The defect is not the two files. It is that **two defaults disagreed about what a missing `status`
means**, and nothing compared them:

    scripts/build_lesson_pages.py  is_published_status(None)       -> published   (pinned by a test)
    scripts/update_lessons_json.py meta.get("status", "active")    -> active      (pinned by nothing)

`scripts/lesson_gate.py` cannot catch this: `VALID_STATUS` contains `active`, so a lesson that says
`active` passes the gate and is then treated as non-published by the index. The vocabulary test
(`test_lesson_status_vocabulary.py`) asks whether the writer and the gate agree, not whether the
indexer's *default* agrees with the generator's.

So the rule this pins is the one that was missing: **the gap-filling default must be the value the
generator treats as published**. Anything else silently demotes a lesson the author never marked.

The counter-argument this deliberately rejects: "an unrecognised status must be labelled, not passed
off as reviewed" (`test_draft_lesson_pages_marked.py` keeps that for values actually *written* into a
lesson). That rule is about a lesson that *says* something unusual. This one is about a lesson that
says nothing — writing a banner on it is not caution, it is inventing a status the author never gave.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

from build_lesson_pages import PUBLISHED_STATUS, is_published_status  # noqa: E402

CORPUS = REPO / "data" / "lessons.json"
INDEXER = REPO / "scripts" / "update_lessons_json.py"
#: Statuses that mean "not finished", and therefore legitimately carry `noindex`. Anything else
#: reaching `data/lessons.json` is a value the pipeline invented rather than one an author wrote.
NON_PUBLISHED = {"draft", "archived", "superseded", "stale"}


def lessons() -> list[dict]:
    return json.loads(CORPUS.read_text(encoding="utf-8"))


def test_the_indexers_default_is_the_status_the_generator_calls_published():
    """The two defaults must be the same value. This is the defect, stated directly."""
    source = INDEXER.read_text(encoding="utf-8")
    match = re.search(r'status\s*=\s*meta\.get\(\s*"status"\s*,\s*"([^"]+)"\s*\)', source)
    assert match, (
        "could not find the indexer's status default in scripts/update_lessons_json.py — if the "
        "expression changed shape, update this test rather than deleting it"
    )
    default = match.group(1)
    assert default == PUBLISHED_STATUS, (
        f"the indexer defaults a missing `status` to {default!r}, but the page generator treats "
        f"{PUBLISHED_STATUS!r} as published. A lesson with no status field is therefore written to "
        f"data/lessons.json as {default!r} and rendered noindex with a 'Draft — not published' "
        f"banner, without its author ever saying so. Measured 2026-12-03 on the two user-rescue "
        f"cards in lessons/user-rescue/."
    )
    assert is_published_status(default), (
        f"the indexer's default {default!r} does not satisfy is_published_status(), so the banner "
        f"and the sitemap would disagree for every lesson missing the field"
    )


def test_no_lesson_reaches_the_index_with_an_invented_status():
    """Every status in the corpus is either published or a status that means 'not finished'.

    `active` is the specific value that used to appear here via the default. It is deliberately not
    in `NON_PUBLISHED`: it is a synonym for published (`normalize_metadata.STATUS_MAP` maps it that
    way), so a lesson carrying it is not a draft — it is a lesson whose field shape was never
    normalised, and treating it as a draft is the same false signal in the other direction.
    """
    offenders = [
        (row.get("id"), row.get("status"))
        for row in lessons()
        if (row.get("status") or PUBLISHED_STATUS).strip().lower()
        not in ({PUBLISHED_STATUS} | NON_PUBLISHED)
    ]
    assert not offenders, (
        f"{len(offenders)} lesson(s) reach data/lessons.json with a status that is neither "
        f"{PUBLISHED_STATUS!r} nor one of {sorted(NON_PUBLISHED)}: {offenders[:10]}. Each one is "
        f"rendered noindex + 'Draft — not published' while the page is still linked from /topics/. "
        f"Add an explicit `status:` to the lesson, or fix whatever is inventing this value."
    )
