"""Shared test configuration.

Test runs must not write into the checkout's data files. The stdio MCP
handlers no longer write a gap log or contribution queue, but repo scripts
still have a queue and the published index is redirected for the same reason:
`tests/test_no_test_writes_repo_data.py` pins the redirection and asserts real
writes leave the repository copies untouched.
"""
import os
import sys
import tempfile
from pathlib import Path

import pytest

# Fix Windows console encoding for emoji output
if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass


# Set at *import* time, before any test module imports the handlers: both modules resolve their path into
# a module-level constant when they are imported, so an env var set by a fixture would be too late.
# `setdefault` keeps an explicit override from the environment (a debugging run, or a test that wants a
# path of its own) working.
TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="misakanet-test-data-"))
os.environ.setdefault("MISAKANET_CONTRIBUTION_QUEUE", str(TEST_DATA_DIR / "contribution_queue.jsonl"))
# Third instance of the same defect, and the most expensive one (2026-09-26). The writers above are
# logs; this one is the *published index*: `tests/test_frontmatter_writers_agree.py` stubs `git push`
# to report success, and the success branch of `queue_lesson.write_lesson` rebuilds `data/lessons.json`
# from `lessons/`. So a suite run rewrote the checkout's index and every managed count surface
# (then 24 files: the READMEs, ARCHITECTURE, the site's meta tags, the issue templates — today three,
# see `sync_lesson_count.py`; plus docs/_lessons_count.txt) — and
# `test_lesson_page_generator` then failed against the rewritten file, on PRs that merely added a
# lesson. Redirected at *import* time, before any test module can import the generator.
os.environ.setdefault("MISAKANET_LESSONS_INDEX", str(TEST_DATA_DIR / "lessons.json"))

# Stage 3: the site/data generators read a verified D1 ``lesson_source`` snapshot and refuse an
# unmarked corpus directory. Build a synthetic snapshot fixture once per test session (never the
# repository's Git ``lessons/`` tree) so the offline suite exercises the production code path
# (manifest + digest verification) and still passes in a checkout where ``lessons/`` is absent;
# tests that need their own snapshot pass ``--corpus-dir``/``MISAKANET_D1_CORPUS_DIR``.
_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))
from d1_snapshot_fixture import build_session_full_snapshot  # noqa: E402

TEST_D1_SNAPSHOT_DIR = Path(tempfile.mkdtemp(prefix="misakanet-test-d1-snapshot-"))
build_session_full_snapshot(TEST_D1_SNAPSHOT_DIR)
os.environ.setdefault("MISAKANET_D1_CORPUS_DIR", str(TEST_D1_SNAPSHOT_DIR))

# ── the checkout is not a fixture ───────────────────────────────────────────────────────────────
# The redirection above is a fix; this is the *gate* that keeps it a fix. A future test that reaches a
# real writer gets named here, in one line, instead of surfacing as drift in whatever test happens to
# read the same file later. Only cheap stat stamps are taken (26 paths, no reads), and a path counts as
# changed only if it moved *during this session*, so a dirty working tree is not reported.
def _published_surface_stamps() -> dict[str, tuple[int, int] | None]:
    """Size and mtime of every published surface a test must never rewrite."""
    from scripts import sync_lesson_count as slc

    repo = Path(__file__).resolve().parents[1]
    paths = {site.path
             for name, value in vars(slc).items()
             if (name == "SITES" or name.endswith("_SITES")) and isinstance(value, tuple)
             for site in value}
    paths.add(str(slc.COUNT_FILE))
    paths.add("data/lessons.json")
    stamps: dict[str, tuple[int, int] | None] = {}
    for rel in sorted(paths):
        try:
            stat = (repo / rel).stat()
        except OSError:
            stamps[rel] = None
        else:
            stamps[rel] = (stat.st_size, stat.st_mtime_ns)
    return stamps


# ── live-corpus integration tests are explicit opt-in ───────────────────────────────────────
# Tests that assert relations against the checked-in real corpus (``lessons/``) or the tracked
# content-derived artifacts (``data/lessons.json``, ``docs/lessons/**`` …) are marked
# ``@pytest.mark.live_corpus``. They do not run in the default offline suite; opt in with
# ``MISAKANET_LIVE_CORPUS=1 pytest tests/...`` on a checkout that still carries the corpus.
LIVE_CORPUS = os.environ.get("MISAKANET_LIVE_CORPUS") == "1"


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "live_corpus: requires the checked-in real lessons/ corpus and tracked derived artifacts; "
        "opt in with MISAKANET_LIVE_CORPUS=1",
    )


def pytest_collection_modifyitems(config, items):
    if LIVE_CORPUS:
        return
    skip = pytest.mark.skip(
        reason="live-corpus integration test — opt in with MISAKANET_LIVE_CORPUS=1"
    )
    for item in items:
        if "live_corpus" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def _the_checkout_is_not_a_test_fixture(request):
    before = _published_surface_stamps()
    yield
    after = _published_surface_stamps()
    changed = sorted(rel for rel in before if before[rel] != after.get(rel))
    assert not changed, (
        f"{request.node.nodeid} rewrote published files in the checkout: {changed}.\n"
        "A test that edits the repository is not isolated: the damage lands in whichever test reads "
        "that file next, which is how a lesson-adding PR came to fail with 'generated pages drifted "
        "from data/lessons.json'. Give the writer a redirected path (env override, tmp_path) or stub "
        "the call — do not snapshot-and-restore, which hides the write."
    )
