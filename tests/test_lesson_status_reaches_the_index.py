#!/usr/bin/env python3
"""Every lesson's `status` must be a value the *index* understands, not just the gate.

Why this exists (2026-12-03)
----------------------------
Search Console reported "Excluded by noindex tag" as a new reason for a set of pages, and 2 of the 40
affected pages should never have been in that set:

    /lessons/archive-open-failure/          -> 压缩包打不开？先别急，试这 3 步
    /lessons/fanuc-backup-extract-guide/   -> FANUC 备份打不开？先别急，试这 3 步

Both are user-facing rescue cards in `lessons/user-rescue/`. Neither carried a `status:` field. The
indexer filled the gap with a default, and the default was **`"active"`**:

    status = meta.get("status", "active")            # scripts/update_lessons_json.py

`active` is not `PUBLISHED_STATUS`, so the generator did exactly what it was told: `noindex, follow`,
a "Draft — not published" banner, and *"This lesson is `active` and may be incomplete or wrong"* on a
Chinese-language rescue card written for people searching "压缩包打不开". The pages were also listed
normally on `/topics/devops/` and `/topics/fanuc/`, so the entry point and the landing page disagreed
about what the page is.

The defect is not the two files. It is that **two defaults disagreed about what a missing `status`
means**, and nothing compared them:

    scripts/build_lesson_pages.py  is_published_status(None)       -> published   (pinned by a test)
    scripts/update_lessons_json.py meta.get("status", "active")    -> active      (pinned by nothing)

`scripts/lesson_gate.py` cannot catch this: `VALID_STATUS` contains `active`, so a lesson that says
`active` passes the gate and is then treated as non-published by the index. The vocabulary test
(`test_lesson_status_vocabulary.py`) asks whether the writer and the gate agree, not whether the
indexer's *default* agrees with the generator's.

**What is asserted here is behaviour, not source text.** An earlier version of this file scanned
`update_lessons_json.py` with a regex for the default expression; that pinned the spelling rather
than the result, so moving the default into a shared constant (the better fix) would have turned it
red, while a second assignment added later would not have been noticed at all.

**What this file covers, and how each layer is covered, stated plainly.** Three layers, because each
one is blind to a different failure:

* `test_main_writes_every_status_spelling_correctly_end_to_end` runs the real `main()` over six
  synthetic lessons on disk and reads what it wrote. This is the layer that catches `main()` no
  longer calling `status_for_frontmatter()`, or overwriting `status` after calling it. That gap was
  measured, not imagined: with this test absent, reverting `main()`'s one wiring line to
  `meta.get("status", "published")` left every other assertion in this file green, because the
  committed corpus contains none of the spellings they drive.
* the parametrized tests drive `status_for_frontmatter()` directly over the frontmatter shapes that
  matter. They are cheap, they name each shape, and they fail with the shape in the message — but
  they cannot see whether `main()` uses the answer.
* the corpus and two-copy assertions read what is committed, which is the only layer that notices
  "the generators produce X, the repository stores Y".

`tests/test_lesson_source_contract.py::test_the_generators_are_a_no_op_on_an_unchanged_corpus` looks
like it covers the first layer, and it does not: it asserts the committed output already matches what
the generators produce, which is true under *both* implementations on a corpus that contains neither
an empty nor a synonym `status`. It proves the generators are idempotent, not that `main()` calls
this function.

The counter-argument this deliberately rejects: "an unrecognised status must be labelled, not passed
off as reviewed" (`test_draft_lesson_pages_marked.py` keeps that for values actually *written* into a
lesson). That rule is about a lesson that *says* something unusual. This one is about a lesson that
says nothing — writing a banner on it is not caution, it is inventing a status the author never gave.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
# `append`, not `insert(0)`: `scripts/` contains files named like top-level modules
# (`reputation.py`, `lesson_gate.py`, `normalize_metadata.py`), and putting that directory first in
# the search path lets any of them shadow a stdlib or site-packages name for this process. The three
# modules this file imports from `scripts/` (`build_lesson_pages`, `lesson_gate`, and
# `normalize_metadata` — the last two inside tests, deliberately, so a missing one reports as one
# failure rather than a collection error) exist nowhere else, so low precedence is enough. Same
# reasoning as `update_lessons_json.py`, which appends the same directory.
sys.path.append(str(REPO / "scripts"))

from build_lesson_pages import PUBLISHED_STATUS, is_published_status  # noqa: E402

INDEXER = REPO / "scripts" / "update_lessons_json.py"
CORPUS = REPO / "data" / "lessons.json"
#: `normalize_metadata.STATUS_MAP = {"active": "published"}` — a deprecated *synonym*, not a state.
#: The indexer normalises it away, so it must never appear in `data/lessons.json`.
PUBLISHED_SYNONYMS = {"active"}

#: What the corpus is allowed to contain: the published value, plus the statuses that mean "not
#: finished". Spelled as an **allow-list of stored values**, deliberately narrower than
#: `VALID_STATUS` — the gate accepts `active` (so a contributor can write it and a legacy file can
#: keep it), but the index must never *store* it, because storing it is the defect this file exists
#: for. An earlier version derived this as `VALID_STATUS - published`, which silently allowed
#: `active` back in: measurement on that version put `status: "active"` into `data/lessons.json` and
#: the test stayed green, because its allow-list had grown to exactly `VALID_STATUS`.
#:
#: The synonym set is spelled here rather than imported from the indexer so this file can still be
#: collected on a tree that lacks the indexer's version of it;
#: `test_the_synonym_set_matches_the_one_normalize_metadata_defines` keeps the two from drifting.
STORABLE_NON_PUBLISHED = {"draft", "archived", "stale", "superseded"}
STORABLE = {PUBLISHED_STATUS} | STORABLE_NON_PUBLISHED


def test_the_storable_allow_list_is_the_gate_vocabulary_minus_the_synonyms():
    """The allow-list above is hand-written, so it has to be reconciled with the real vocabulary.

    Two things could rot it, and both are silent: the gate grows a status this list does not know
    about (so a legitimate value would fail the corpus assertion), or the gate *retires* one this list
    still allows (so the corpus could hold a value the gate now rejects). Neither is caught by the
    corpus assertions themselves — they only ever see the values that happen to be in the corpus.
    """
    from lesson_gate import VALID_STATUS  # noqa: PLC0415

    expected = set(VALID_STATUS) - PUBLISHED_SYNONYMS
    assert STORABLE == expected, (
        f"this file allows {sorted(STORABLE)} into data/lessons.json, but lesson_gate.VALID_STATUS "
        f"minus the published synonyms is {sorted(expected)}. One of the two has to change: a status "
        f"the gate accepts but this list omits would fail the corpus assertion on a valid lesson, "
        f"and one this list allows but the gate rejects is a value the index should not store."
    )
    assert PUBLISHED_STATUS in VALID_STATUS, (
        f"{PUBLISHED_STATUS!r} is not in lesson_gate.VALID_STATUS — the two vocabularies have drifted"
    )


_INDEXER = None


def _load_indexer():
    """`scripts/update_lessons_json.py`, imported once.

    Loaded by its path under an explicit module name, so this import does not also depend on
    `scripts/` being importable as a package — the file is a script, and `import update_lessons_json`
    would silently pick up a different copy if one ever existed on the path.

    Cached: `exec_module` re-runs the module body (which builds `REPO`, reads
    `MISAKANET_LESSONS_INDEX` and imports `misakanet.evidence`) on every call, and this is called
    once per parametrised case.
    """
    global _INDEXER
    if _INDEXER is None:
        spec = importlib.util.spec_from_file_location("update_lessons_json", INDEXER)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _INDEXER = module
    return _INDEXER


def lessons() -> list[dict]:
    """The committed corpus, with the non-empty check attached to the reader itself.

    It lives here rather than in one test because an empty corpus makes *every* assertion about it
    vacuous, and `pytest -k` runs one test at a time: a guard that lives in the two-copy test does
    nothing for `test_no_lesson_reaches_the_index_with_an_invented_status` when that one is selected
    on its own.
    """
    rows = json.loads(CORPUS.read_text(encoding="utf-8"))
    assert rows, (
        "data/lessons.json is empty, so every assertion that reads it here would pass without "
        "having compared anything. Regenerate with scripts/update_lessons_json.py."
    )
    return rows


# ── the behaviour the defect was about: what a *missing* field becomes ────────────────────────
#
# Each case is a frontmatter body that could appear in a real lesson. The assertion is not "the
# indexer's source says X" but "a lesson shaped like this reaches the index as published", which is
# the property a page and a sitemap entry both depend on.
# Each case is a full lesson head. The `---` fences are not decoration: `parse_frontmatter` returns
# `{}` without them, so a case written without fences would test "frontmatter is missing" while
# claiming to test "status is missing" — which is exactly the distinction this file is about.
MISSING_OR_EMPTY_STATUS = {
    "no status key at all": "domain: devops\ntitle: A card with no status\n",
    "status: (empty string)": 'domain: devops\ntitle: A card with an empty status\nstatus: ""\n',
    "status: (bare, parses to null)": "domain: devops\ntitle: A card with a null status\nstatus:\n",
    "status: active (a published synonym)": "domain: devops\ntitle: A card marked active\nstatus: active\n",
    "status: null": "domain: devops\ntitle: A card with null\nstatus: null\n",
    "status: ~": "domain: devops\ntitle: A card with a tilde\nstatus: ~\n",
    "status '  ' (whitespace)": "domain: devops\ntitle: A card with spaces\nstatus: '  '\n",
    "status: PUBLISHED (upper case)": "domain: devops\ntitle: A card shouting\nstatus: PUBLISHED\n",
}


def _lesson_text(frontmatter_body: str) -> str:
    return "---\n" + frontmatter_body + "---\n\n# A lesson\n"


@pytest.mark.parametrize("label,frontmatter", sorted(MISSING_OR_EMPTY_STATUS.items()))
def test_a_lesson_that_does_not_say_draft_is_indexed_as_published(label, frontmatter):
    """The rescue-card failure, stated as behaviour.

    `active` is included on purpose: `normalize_metadata.STATUS_MAP` maps it to `published`, so it is
    a synonym that has never meant "draft", and the corpus contains zero lessons that write it. An
    empty or null value is included because the default argument of `dict.get` does not fire on
    either — `status: ""` was indexed as `""` in the version this test was written against.
    """
    indexer = _load_indexer()
    status = indexer.status_for_frontmatter(_lesson_text(frontmatter))
    assert status == PUBLISHED_STATUS, (
        f"{label}: the indexer wrote status={status!r}. The page generator treats a missing status "
        f"as {PUBLISHED_STATUS!r} ({is_published_status(status)!r} here), so anything else means the "
        f"same absence produces a `noindex` page and a sitemap-visible published one."
    )
    assert is_published_status(status), (
        f"{label}: status={status!r} does not satisfy is_published_status(), so the page would carry "
        f"the 'Draft — not published' banner while the index calls it {status!r}."
    )


@pytest.mark.parametrize("status", sorted(STORABLE_NON_PUBLISHED))
def test_an_explicit_non_published_status_survives_the_indexer(status):
    """The other direction: the fix must not normalise a real draft into a published lesson.

    This is the guard against the cheapest wrong fix — "always write published" — which would have
    made the two cards correct and every draft in the corpus indexable.
    """
    indexer = _load_indexer()
    frontmatter = _lesson_text(f'domain: devops\ntitle: A lesson\nstatus: "{status}"\n')
    assert indexer.status_for_frontmatter(frontmatter) == status


#: Values PyYAML parses out of a `status:` line as something that is **not a string**. The index
#: must neither crash on them nor publish them; see `update_lessons_json.status_for_frontmatter` for
#: why pass-through is the chosen behaviour and which layer actually rejects them.
NON_STRING_STATUS = {
    "status: [] (list)": ("domain: devops\ntitle: A card with a list\nstatus: []\n", "[]"),
    "status: {} (map)": ("domain: devops\ntitle: A card with a map\nstatus: {}\n", "{}"),
    "status: 123 (int)": ("domain: devops\ntitle: A card with an int\nstatus: 123\n", "123"),
    "status: false (bool)": ("domain: devops\ntitle: A card with false\nstatus: false\n", "false"),
    "status: true (bool)": ("domain: devops\ntitle: A card with true\nstatus: true\n", "true"),
}


@pytest.mark.parametrize("label,case", sorted(NON_STRING_STATUS.items()))
def test_a_non_string_status_neither_crashes_the_index_nor_gets_published(label, case):
    """`status: []` must not take the daily regeneration down, and must not publish the page.

    PyYAML hands back a `list`/`dict`/`int`/`bool` for these, and the index turns each into its
    textual form. Neither outcome is pretty, and neither is silent: the value is not
    `PUBLISHED_STATUS`, so `build_lesson_pages` renders the page `noindex` with a banner naming it,
    and the corpus assertion below fails if such a value is ever regenerated into
    `data/lessons.json`. What must not happen is a `TypeError` inside the indexer — that would fail
    the whole daily run over one malformed file — or a coerced `published`, which would put a broken
    lesson into the sitemap and the MCP index.
    """
    indexer = _load_indexer()
    frontmatter, expected = case
    status = indexer.status_for_frontmatter(_lesson_text(frontmatter))
    assert status == expected, (
        f"{label}: the indexer wrote {status!r}, expected the textual form {expected!r}"
    )
    assert not is_published_status(status), (
        f"{label}: {status!r} is treated as published, so a lesson whose `status:` is not even a "
        f"string would be indexed, sitemapped and advertised as finished"
    )


# ── the committed corpus ──────────────────────────────────────────────────────────────────────
@pytest.mark.live_corpus
def test_no_lesson_reaches_the_index_with_an_invented_status():
    """Every status in the corpus is either published or a status that means 'not finished'.

    `active` is the specific value that used to appear here via the default. If it comes back, it is
    because something started restating the vocabulary again instead of importing it.
    """
    # Read the stored value as-is. `row.get("status") or PUBLISHED_STATUS` used to sit here and it
    # was the bug Neon found: an empty string, a null and a missing key all became `published`
    # before the comparison, so the three shapes this file is *about* were the three it could not
    # see. A stored status is a claim about a page; washing it before checking is the opposite of
    # checking it.
    offenders = [
        (row.get("id"), row.get("status"))
        for row in lessons()
        if row.get("status") not in STORABLE
    ]
    assert not offenders, (
        f"{len(offenders)} lesson(s) reach data/lessons.json with a status outside "
        f"{sorted(STORABLE)}: {offenders[:10]}. `active` is a deprecated synonym the index normalises "
        f"away, and an empty/null status means the index never assigned one — both render the page "
        f"`noindex` + 'Draft — not published' while /topics/ still links it. Regenerate with "
        f"scripts/update_lessons_json.py after giving the lesson an explicit `status:`."
    )


def test_the_synonym_set_matches_the_one_normalize_metadata_defines():
    """The synonym list has a real source of truth: `normalize_metadata.STATUS_MAP`.

    Both the indexer and this file could agree with each other and still be wrong, which is what an
    earlier version of this test did — it compared two hand-written `{"active"}` sets against each
    other, so a change in the actual mapping would have kept both sides green. This checks against
    the mapping the rest of the pipeline normalises by, and asserts the indexer's copy matches it in
    both directions rather than only in the keys it happens to declare.
    """
    from normalize_metadata import STATUS_MAP  # noqa: PLC0415

    indexer = _load_indexer()
    assert indexer.PUBLISHED_SYNONYMS == STATUS_MAP, (
        f"the indexer normalises {indexer.PUBLISHED_SYNONYMS}, normalize_metadata.STATUS_MAP says "
        f"{STATUS_MAP}. One of the two has to change; leaving them different is how a lesson ends "
        f"up published by one reader and a draft by another."
    )
    assert set(STATUS_MAP) == PUBLISHED_SYNONYMS, (
        f"this file assumes the published synonyms are {sorted(PUBLISHED_SYNONYMS)}, "
        f"normalize_metadata.STATUS_MAP says {sorted(STATUS_MAP)}"
    )
    assert set(STATUS_MAP.values()) == {PUBLISHED_STATUS}, (
        f"a synonym must map to {PUBLISHED_STATUS!r}, got {STATUS_MAP}"
    )


#: One lesson body per `status` spelling that must survive a full `main()` run. Same shapes as
#: `MISSING_OR_EMPTY_STATUS`, but written to real files: this is the half that proves `main()` uses
#: the decision, which the unit tests above cannot see.
E2E_LESSONS = {
    "no-status": ("domain: devops\ntitle: A card with no status\n", PUBLISHED_STATUS),
    "empty-status": ('domain: devops\ntitle: A card with an empty status\nstatus: ""\n',
                     PUBLISHED_STATUS),
    "null-status": ("domain: devops\ntitle: A card with null\nstatus:\n", PUBLISHED_STATUS),
    "active-status": ("domain: devops\ntitle: A card marked active\nstatus: active\n",
                      PUBLISHED_STATUS),
    "draft-status": ("domain: devops\ntitle: A real draft\nstatus: draft\n", "draft"),
    "list-status": ("domain: devops\ntitle: A card with a list\nstatus: []\n", "[]"),
}


def test_main_writes_every_status_spelling_correctly_end_to_end(tmp_path):
    """Run the real `main()` over real files and read what it wrote.

    **This is the test that was missing, and its absence was measured.** The tests above drive
    `status_for_frontmatter()` directly, so reverting `main()`'s one-line wiring back to
    `status = meta.get("status", "published")` left all of them green — checked by doing exactly that
    and re-running: every other test passed. The corpus assertion could not catch it either, because the committed
    corpus contains none of these spellings, so the two implementations agree on it.

    Why not rely on `test_lesson_source_contract.py::test_the_generators_are_a_no_op_on_an_unchanged_
    corpus` instead: that test asserts the committed output already matches what the generators
    produce. It runs the same two implementations over the same clean corpus, so it is green under
    both — for the same reason. It proves the generators are idempotent, not that `main()` calls this
    function.

    The redirect is `MISAKANET_LESSONS_INDEX`'s sibling: `LESSONS_DIR` and `OUTPUT` are rebound on the
    loaded module, which is why this test imports it by value rather than through `main()`'s
    command-line shape. `PUBLISHED_INDEX` is pointed at a path that does not exist so `main()` skips
    the count-surface refresh and the site mirror — those write tracked files.
    """
    indexer = _load_indexer()
    lessons_root = tmp_path / "lessons" / "contrib"
    lessons_root.mkdir(parents=True)
    for lesson_id, (frontmatter, _expected) in E2E_LESSONS.items():
        (lessons_root / f"{lesson_id}.md").write_text(
            "---\n" + frontmatter + "---\n\n# A lesson\n\n## Problem\n\nbody\n",
            encoding="utf-8",
        )

    output = tmp_path / "lessons.json"
    original = indexer.LESSONS_DIR, indexer.OUTPUT, indexer.PUBLISHED_INDEX
    indexer.LESSONS_DIR = tmp_path / "lessons"
    indexer.OUTPUT = output
    indexer.PUBLISHED_INDEX = tmp_path / "not-the-published-index.json"
    try:
        indexer.main()
    finally:
        indexer.LESSONS_DIR, indexer.OUTPUT, indexer.PUBLISHED_INDEX = original

    written = {row["id"]: row["status"] for row in json.loads(output.read_text(encoding="utf-8"))}
    expected = {lesson_id: status for lesson_id, (_fm, status) in E2E_LESSONS.items()}
    assert written == expected, (
        f"main() wrote {written}, expected {expected}. A mismatch here means the value `main()` "
        f"actually stores differs from what `status_for_frontmatter()` returns — the failure the "
        f"unit tests above cannot see."
    )


@pytest.mark.live_corpus
def test_the_two_corpus_copies_agree_on_every_status():
    """`docs/data/lessons.json` is what the site reads; `data/lessons.json` is what CI reads.

    Asserting only one of them would let them diverge, which is the same class of defect as this
    whole file: one fact, restated in two places, checked in one.

    Both id sets are compared, not just the overlapping rows. An earlier version iterated the site
    copy and looked each id up in the main copy, so a site copy that was *missing* rows — or empty —
    passed without a single comparison being made. That is the same shape of hole as the bug this
    file is about: the check ran, and it could not fail.
    """
    site_rows = json.loads((REPO / "docs" / "data" / "lessons.json").read_text(encoding="utf-8"))
    main_rows = lessons()
    site = {row.get("id"): row.get("status") for row in site_rows}
    main = {row.get("id"): row.get("status") for row in main_rows}

    # The raw lists, not the dicts. `assert len(site) == len(main)` after proving
    # `set(site) == set(main)` is a tautology — two dicts with the same key set always have the same
    # length — so it could never fail. These two can: they catch a corpus copy that lost rows, and
    # the duplicate `id` that the dict comprehension above would silently collapse (last row wins),
    # which is the one way two different corpora can look identical through that projection.
    #
    # `main_rows` non-emptiness is not checked here: `lessons()` already asserts it on every read, so
    # a guard at this line would be unreachable. Only the site copy needs one.
    assert site_rows, "docs/data/lessons.json is empty — the site would serve an empty corpus"
    for label, rows, projection in (
        ("data/lessons.json", main_rows, main),
        ("docs/data/lessons.json", site_rows, site),
    ):
        assert len(rows) == len(projection), (
            f"{label} has {len(rows)} rows but only {len(projection)} distinct ids — a duplicate id "
            f"is collapsed by every id-keyed view of the corpus, and this test is one of them"
        )

    only_in_site = sorted(set(site) - set(main))
    only_in_main = sorted(set(main) - set(site))
    assert not only_in_site and not only_in_main, (
        f"the two corpus copies do not contain the same lessons: only in docs/data/lessons.json "
        f"{only_in_site[:5]}, only in data/lessons.json {only_in_main[:5]}. Regenerate with "
        f"scripts/update_lessons_json.py."
    )

    drifted = [(lesson_id, site[lesson_id], main[lesson_id])
               for lesson_id in main
               if site.get(lesson_id) != main.get(lesson_id)]
    assert not drifted, (
        f"{len(drifted)} lesson(s) have a different status in docs/data/lessons.json than in "
        f"data/lessons.json: {drifted[:5]}. Regenerate with scripts/update_lessons_json.py."
    )


if __name__ == "__main__":  # so `python tests/<this file>` runs the assertions instead of exiting 0
    raise SystemExit(pytest.main([__file__, "-q"]))
