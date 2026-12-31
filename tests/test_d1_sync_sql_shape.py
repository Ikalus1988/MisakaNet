#!/usr/bin/env python3
"""The SQL handed to `wrangler d1 execute --file` has to be executable exactly as written.

What failed run 36950668957 (2026-10-02 01:26:42, the `automation` environment going red) was **not**
this file's shape. An independent review settled it with the repository's own logs: the run 26 seconds
earlier printed the *identical* `leftover buffer from sql.ingest: "-- FTS index rebuilt for 435
lessons"` warning and exited 0, so that warning is not a failure sign. The fatal line is
`✘ [ERROR] Not currently importing anything.`, a **server-side** string that wrangler's
`pollUntilComplete` throws when an import-status poll answers `success: false`.

The data had landed anyway. That run's own `INSERT INTO lesson_sync_log` is what the served
`/api/search-index` still reports as `syncStamp 2026-10-02 01:26:37`, and the FTS rows sampled through
the endpoint were complete — which is why the mitigation in `scripts/sync_lessons_to_d1.py` is a
bounded retry around an idempotent SQL, not a change to the SQL's tail.

These two rules are still worth having, and neither claims to be the root cause:

* the generated SQL ends with a complete statement, and does not open with a comment — a generated file
  with no comments in it is one less ambiguity when the tool debates "leftover buffer";
* the note about the FTS rebuild reaches a human on stderr, so moving it out of the SQL did not lose
  the information.

The retry has its own tests below, because "an import whose poll failed has usually already applied" is
a claim about behaviour, not a comment.
"""
from __future__ import annotations

import hashlib
import pathlib
import re
import subprocess
import sys

import pytest

import scripts.sync_lessons_to_d1 as sync

pytestmark = pytest.mark.live_corpus
from scripts.sync_lessons_to_d1 import REPO, collect_lessons, upsert_sql


def sql_lines() -> list[str]:
    return [line for line in upsert_sql(collect_lessons()).splitlines() if line.strip()]


def test_the_sql_ends_with_a_terminated_statement():
    """A dangling comment at the end is what the import choked on."""
    last = sql_lines()[-1]
    assert last.rstrip().endswith(";"), (
        f"the generated SQL ends with {last[:80]!r}, which is not a statement — wrangler's import "
        "reports the remainder as a leftover buffer and exits 1")
    assert not last.lstrip().startswith("--"), "the last line is a comment, not a statement"



def test_neither_note_reaches_the_sql():
    """Assert the two shapes this script produces — **not** "no line starts with `--`".

    398 lines of the generated SQL start with `--`: lesson bodies are embedded in quoted strings, and a
    markdown rule, an arrow (`-->`) or a commented-out `WHERE` clause at the start of a line inside one
    looks exactly like a comment to a line scan. A general rule would redden correct output, which is
    the same mistake as the first version's `"FTS index rebuilt" not in stdout` check.
    """
    sql = upsert_sql(collect_lessons())
    assert not re.search(r"^-- \d+ lessons parsed at ", sql, re.M), "the leading note is back in the SQL"
    assert not re.search(r"^-- FTS index rebuilt for \d+ lessons$", sql, re.M), (
        "the trailing note is back in the SQL")


def test_the_prune_shape_ci_runs_also_ends_with_a_statement():
    """A forced prune (`--sql --prune --force-prune`) prepends a DELETE — the assertion runs that path.

    CI stopped passing `--prune` automatically on 2026-12-27 (Stage 0 guard); prune is now a manual,
    explicitly forced operation, so this keeps asserting the SQL shape that manual path emits.

    The first version rebuilt the prune prefix in the test with the same expression `main()` uses, so it
    asserted against a string it had assembled itself: appending a trailing comment to the real
    `sql = prune_sql + sql` left the suite green (an independent review measured 21 passed, 0 red). A
    subprocess of the real CLI cannot drift from what CI hands wrangler.
    """
    proc = subprocess.run([sys.executable, "scripts/sync_lessons_to_d1.py", "--sql", "--prune",
                           "--force-prune"],
                          cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert proc.returncode == 0, proc.stderr[-400:]
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert lines[-1].rstrip().endswith(";"), f"the prune shape ends with {lines[-1][:80]!r}"
    assert lines[0].startswith("DELETE FROM lessons"), f"the prune shape opens with {lines[0][:60]!r}"
    assert not re.search(r"^-- \\d+ lessons parsed at ", proc.stdout, re.M)
    assert not re.search(r"^-- FTS index rebuilt for \\d+ lessons$", proc.stdout, re.M)


#: The string from the incident (run 36950668957) and something that must never be retried.
TRANSIENT = "\u2718 [ERROR] Not currently importing anything.\n"
FATAL = '\u2718 [ERROR] near "FROM": syntax error\n'


def _fake_wrangler(monkeypatch, results: list[tuple[int, str]]):
    """Intercept only wrangler; let `git rev-parse` reach the real subprocess.

    `results` is consumed one entry per attempt; the last entry repeats if the loop asks for more.
    """
    calls = []

    class Done:
        def __init__(self, rc, text):
            self.returncode, self.stdout, self.stderr = rc, "", text

    real_run = subprocess.run

    def fake_run(cmd, **kwargs):
        if cmd and cmd[0] == "wrangler":
            calls.append(list(cmd))
            rc, text = results[min(len(calls), len(results)) - 1]
            return Done(rc, text)
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(sync.subprocess, "run", fake_run)
    monkeypatch.setattr(sync.time, "sleep", lambda seconds: None)
    return calls


def _run_execute(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--db", "db", "--execute"])
    return sync.main()


def test_a_transient_import_failure_is_retried(monkeypatch):
    """`Not currently importing anything.` is a poll response; the SQL is idempotent, so try again."""
    calls = _fake_wrangler(monkeypatch, [(1, TRANSIENT), (0, "")])
    assert _run_execute(monkeypatch) == 0, "a single transient failure must not redden the sync"
    assert len(calls) == 2, f"expected one retry, saw {len(calls)} attempts"


def test_giving_up_after_the_bound_still_fails(monkeypatch):
    """Bounded, not endless: three attempts, then the exit code is the tool's."""
    calls = _fake_wrangler(monkeypatch, [(1, TRANSIENT)])
    assert _run_execute(monkeypatch) != 0, "a permanently failing import must fail the job"
    assert len(calls) == 3, f"expected exactly three attempts, saw {len(calls)}"


def test_a_failure_that_is_not_transient_is_not_retried(monkeypatch):
    """This is the test that protects the predicate.

    Every attempt re-uploads the whole corpus and re-opens the window where D1 is unavailable to serve
    queries, so retrying a credential error or a SQL syntax error triples the damage *and* delays the
    red light. An unrecognised failure is not evidence of a hiccup.
    """
    calls = _fake_wrangler(monkeypatch, [(1, FATAL)])
    assert _run_execute(monkeypatch) != 0
    assert len(calls) == 1, f"a deterministic failure was retried {len(calls)} times"


@pytest.mark.parametrize("output,attempts_expected", [
    # --- in-transit, must be retried (three attempts total) -----------------------------------------
    ("\u2718 [ERROR] Not currently importing anything.\n", 3),
    ("\u2718 [ERROR] D1 reset before execute completed!\n", 3),
    ("\u2718 [ERROR] TypeError: fetch failed\n", 3),
    ("\u2718 [ERROR] read ECONNRESET\n", 3),
    ("Failed to fetch https://api.cloudflare.com/x - 500: Internal Server Error;\n", 3),
    ("Failed to fetch https://api.cloudflare.com/x - 502: Bad Gateway;\n", 3),
    ("Failed to fetch https://api.cloudflare.com/x - 503: Service Unavailable;\n", 3),
    ("Failed to fetch https://api.cloudflare.com/x - 504: Gateway Timeout;\n", 3),
    ("\u2718 [ERROR] File could not be uploaded. Please retry.\n", 3),
    ("\u2718 [ERROR] File did not upload successfully. Please retry.\n", 3),
    ("\u2718 [ERROR] File contents did not upload successfully. Please retry.\n", 3),
    # --- deterministic, must fail on the first attempt ----------------------------------------------
    ('\u2718 [ERROR] near "FROM": syntax error\n', 1),
    ("\u2718 [ERROR] Authentication error: 403\n", 1),
    ("\u2718 [ERROR] File could not be uploaded: etag mismatch\n", 1),
])
def test_the_predicate_matches_wrangler_real_renderings(monkeypatch, output, attempts_expected):
    """One row per string an independent review fed through its own harness.

    The first version spelled the 5xx entries "502 Bad Gateway" (space); cfetch prints
    `- 502: Bad Gateway` (colon), so those three matched nothing, 500 was missing, and the three upload
    errors that literally say "Please retry" were absent. This table is that harness, kept.
    """
    calls = _fake_wrangler(monkeypatch, [(1, output)])
    assert _run_execute(monkeypatch) != 0
    assert len(calls) == attempts_expected, (
        f"{output.strip()!r} was attempted {len(calls)} times, expected {attempts_expected}")


def test_a_hung_import_fails_cleanly_without_retrying(monkeypatch):
    """A timeout is fatal and reported, not retried.

    `subprocess.run(timeout=…)` kills the wrangler *client*, but a D1 import runs server-side and
    asynchronously — the client is polling it — so killing it does not cancel the import it started. A
    second attempt could begin while the first is still writing, which is the concurrent-import hazard
    the workflow's `concurrency` group prevents between runs but not inside one. The first version let
    `TimeoutExpired` escape `main()` as a traceback; this fails with a message a human can act on.
    """
    calls = []

    class Done:
        def __init__(self, rc):
            self.returncode, self.stdout, self.stderr = rc, "", ""

    real_run = subprocess.run

    def fake_run(cmd, **kwargs):
        if cmd and cmd[0] == "wrangler":
            calls.append(list(cmd))
            raise subprocess.TimeoutExpired(cmd, 240, output="", stderr="")
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(sync.subprocess, "run", fake_run)
    monkeypatch.setattr(sync.time, "sleep", lambda seconds: None)
    assert _run_execute(monkeypatch) != 0, "a hung import must fail the job"
    assert len(calls) == 1, f"a timed-out import was retried {len(calls)} times"


@pytest.mark.parametrize("extra", [["--execute"], ["--execute", "--prune", "--force-prune"]])
def test_the_file_handed_to_wrangler_is_the_clean_sql(monkeypatch, extra):
    """Assert the artifact CI actually uses, not the one `--sql` prints.

    `--sql` returns before `--execute` is reached, so a rule that reads stdout shares nothing with the
    temp file wrangler is handed. An independent review exploited exactly that: appending
    `'-- execute-only suffix\\n'` to the written file left the suite green (36 passed) while the file that
    reaches wrangler ended in a comment. Same family as the two earlier rounds — the assertion has to
    cover the real artifact.
    """
    captured = {}

    class Done:
        returncode, stdout, stderr = 0, "", ""

    real_run = subprocess.run

    def fake_run(cmd, **kwargs):
        if cmd and cmd[0] == "wrangler":
            captured["sql"] = pathlib.Path(cmd[cmd.index("--file") + 1]).read_text(encoding="utf-8")
            return Done()
        return real_run(cmd, **kwargs)

    monkeypatch.setattr(sync.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--db", "db", *extra])
    assert sync.main() == 0
    sql = captured["sql"]
    lines = [line for line in sql.splitlines() if line.strip()]
    assert lines[-1].rstrip().endswith(";"), f"the executed file ends with {lines[-1][:80]!r}"
    # Mirror of the rule at the top of this file: a comment can end with `;` too, and then a file that
    # ends in a dangling comment passes a "terminated statement" check (an independent review built
    # exactly that: `-- sync done;` left the executed file ending in a comment with the suite green).
    assert not lines[-1].lstrip().startswith("--"), "the executed file ends in a comment"
    assert not re.search(r"^-- \\d+ lessons parsed at ", sql, re.M), "a note is in the executed file"
    assert not re.search(r"^-- FTS index rebuilt for \\d+ lessons$", sql, re.M), (
        "the trailing note is in the executed file")
    if "--prune" in extra:
        assert lines[0].startswith("DELETE FROM lessons")


def _install_fake_corpus(monkeypatch, tmp_path, ids):
    """Replace the real corpus with a tiny fast one so guard tests need not parse 1,374 files."""
    corpus = tmp_path / "lessons"
    corpus.mkdir()
    monkeypatch.setattr(sync, "LESSONS_DIR", corpus)
    monkeypatch.setattr(sync, "collect_lessons",
                        lambda: [{"id": i, "title": i, "checksum": f"c-{i}"} for i in ids])


def test_sync_refuses_when_the_lessons_dir_is_missing(monkeypatch, tmp_path, capsys):
    """Removing lessons/ must stop the sync instead of parsing zero lessons and pruning D1 bare."""
    monkeypatch.setattr(sync, "LESSONS_DIR", tmp_path / "missing")
    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--sql"])
    assert sync.main() == 3
    assert capsys.readouterr().out == "", "a missing corpus must not emit any SQL"


def test_sync_refuses_an_empty_corpus(monkeypatch, tmp_path, capsys):
    """An empty directory (missing submodules, partial checkout) is not a valid sync."""
    _install_fake_corpus(monkeypatch, tmp_path, [])
    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--sql"])
    assert sync.main() == 3
    assert capsys.readouterr().out == "", "an empty corpus must not emit any SQL"


def test_prune_refuses_when_the_d1_baseline_is_unreadable(monkeypatch, tmp_path):
    """Prune is fail-closed: no baseline means no delete (and no wrangler call)."""
    _install_fake_corpus(monkeypatch, tmp_path, ["a"])
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: None)
    calls = _fake_wrangler(monkeypatch, [(0, "")])
    monkeypatch.setattr(sys, "argv",
                        ["sync_lessons_to_d1.py", "--db", "db", "--execute", "--prune"])
    assert sync.main() == 4
    assert calls == [], "refused prune must not reach wrangler"


def test_prune_refuses_a_wipe_sized_delete(monkeypatch, tmp_path):
    """A prune that would delete more than MAX_PRUNE_RATIO of D1 is refused."""
    _install_fake_corpus(monkeypatch, tmp_path, ["a"])
    baseline = {**{f"old-{i}": "x" for i in range(10)}, "a": "x"}
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: baseline)
    calls = _fake_wrangler(monkeypatch, [(0, "")])
    monkeypatch.setattr(sys, "argv",
                        ["sync_lessons_to_d1.py", "--db", "db", "--execute", "--prune"])
    assert sync.main() == 4
    assert calls == [], "a wipe-sized prune must not reach wrangler"


def test_prune_refuses_an_empty_d1_baseline(monkeypatch, tmp_path):
    """A `{}` baseline is refused like an unreadable one (fail-closed; nothing to prune anyway)."""
    _install_fake_corpus(monkeypatch, tmp_path, ["a"])
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: {})
    calls = _fake_wrangler(monkeypatch, [(0, "")])
    monkeypatch.setattr(sys, "argv",
                        ["sync_lessons_to_d1.py", "--db", "db", "--execute", "--prune"])
    assert sync.main() == 4
    assert calls == [], "an empty baseline must not reach wrangler"


def test_prune_allows_exactly_ten_percent(monkeypatch, tmp_path):
    """Boundary: 10/100 = 10.0% is allowed (guard is `> MAX_PRUNE_RATIO`)."""
    ids = [f"lesson-{i}" for i in range(90)]
    _install_fake_corpus(monkeypatch, tmp_path, ids)
    baseline = {i: "x" for i in ids}
    baseline.update({f"stale-{i}": "x" for i in range(10)})
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: baseline)
    calls = _fake_wrangler(monkeypatch, [(0, "")])
    monkeypatch.setattr(sys, "argv",
                        ["sync_lessons_to_d1.py", "--db", "db", "--execute", "--prune"])
    assert sync.main() == 0
    assert len(calls) == 1


def test_prune_refuses_eleven_percent(monkeypatch, tmp_path):
    """Boundary: 11/100 = 11% is refused."""
    ids = [f"lesson-{i}" for i in range(89)]
    _install_fake_corpus(monkeypatch, tmp_path, ids)
    baseline = {i: "x" for i in ids}
    baseline.update({f"stale-{i}": "x" for i in range(11)})
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: baseline)
    calls = _fake_wrangler(monkeypatch, [(0, "")])
    monkeypatch.setattr(sys, "argv",
                        ["sync_lessons_to_d1.py", "--db", "db", "--execute", "--prune"])
    assert sync.main() == 4
    assert calls == [], "an 11% prune must not reach wrangler"


def test_prune_deletes_only_the_counted_stale_ids(monkeypatch, tmp_path, capsys):
    """The emitted DELETE is `id IN (stale)`, not `id NOT IN (repo)` — bounded to what was checked."""
    ids = [f"lesson-{i}" for i in range(20)]
    _install_fake_corpus(monkeypatch, tmp_path, ids)
    baseline = {i: "x" for i in ids}
    baseline["stale"] = "x"
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: baseline)
    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--sql", "--prune"])
    assert sync.main() == 0
    sql = capsys.readouterr().out
    assert sql.splitlines()[0] == "DELETE FROM lessons WHERE id IN ('stale');"
    assert "NOT IN (" not in sql.splitlines()[0]


def test_prune_dry_run_reports_count_without_calling_wrangler(monkeypatch, tmp_path, capsys):
    """`--prune --dry-run` must be informative and read-only."""
    ids = [f"lesson-{i}" for i in range(20)]
    _install_fake_corpus(monkeypatch, tmp_path, ids)
    baseline = {i: "x" for i in ids}
    baseline["stale"] = "x"
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: baseline)
    calls = _fake_wrangler(monkeypatch, [(0, "")])
    monkeypatch.setattr(sys, "argv",
                        ["sync_lessons_to_d1.py", "--db", "db", "--dry-run", "--prune"])
    assert sync.main() == 0
    err = capsys.readouterr().err
    assert "1 stale rows would be pruned" in err
    assert calls == [], "dry-run must not invoke wrangler"


def test_prune_allows_a_small_verified_delete(monkeypatch, tmp_path):
    """A verified small prune (1/21 ≈ 4.8% <= 10%) still runs."""
    ids = [f"lesson-{i}" for i in range(20)]
    _install_fake_corpus(monkeypatch, tmp_path, ids)
    baseline = {i: "x" for i in ids}
    baseline["stale"] = "x"
    monkeypatch.setattr(sync, "_fetch_d1_checksums", lambda db: baseline)
    calls = _fake_wrangler(monkeypatch, [(0, "")])
    monkeypatch.setattr(sys, "argv",
                        ["sync_lessons_to_d1.py", "--db", "db", "--execute", "--prune"])
    assert sync.main() == 0
    assert len(calls) == 1


def test_the_output_argument_also_writes_the_clean_sql(monkeypatch, tmp_path):
    """`--output` writes the same `sql`; it had no content assertion either."""
    target = tmp_path / "out.sql"
    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--output", str(target)])
    assert sync.main() == 0
    lines = [line for line in target.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines[-1].rstrip().endswith(";")
    assert lines[0].startswith("INSERT INTO lessons")


def test_collect_archive_sources_keeps_untruncated_text_and_mirrors(monkeypatch, tmp_path):
    """B2: raw source archive covers every candidate file, including duplicate-stem mirrors."""
    root = tmp_path / "lessons"
    p1 = root / "core" / "a.md"
    p1.parent.mkdir(parents=True)
    long_section = "y" * 2100
    text = ("---\ndomain: x\ntitle: A\n---\n# A\n\n## Problem\n"
            + long_section + "\n")
    p1.write_text(text, encoding="utf-8")
    p2 = root / "en" / "a.md"
    p2.parent.mkdir(parents=True)
    p2.write_text("# no fm\n", encoding="utf-8")
    (root / "templates").mkdir()
    (root / "templates" / "t.md").write_text("template", encoding="utf-8")

    monkeypatch.setattr(sync, "REPO", tmp_path)
    monkeypatch.setattr(sync, "LESSONS_DIR", root)
    rows = sync.collect_archive_sources()
    assert sorted(r["path"] for r in rows) == ["lessons/core/a.md", "lessons/en/a.md"]
    row = next(r for r in rows if r["path"] == "lessons/core/a.md")
    assert row["content_full"].endswith(long_section + "\n"), "archive keeps the untruncated body"
    assert "---\n" + row["frontmatter_raw"] + "\n---" + row["content_full"] == text
    assert row["source_sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert row["has_frontmatter"] == 1
    plain = next(r for r in rows if r["path"] == "lessons/en/a.md")
    assert plain["has_frontmatter"] == 0 and plain["content_full"] == "# no fm\n"


def test_archive_source_sql_is_emitted_by_default_and_can_be_disabled(monkeypatch, tmp_path, capsys):
    _install_fake_corpus(monkeypatch, tmp_path, ["a"])
    sources = [{
        "path": "lessons/core/a.md", "id": "a", "content_full": "body",
        "frontmatter_raw": "", "has_frontmatter": 0, "source_sha256": "f" * 64,
    }]
    monkeypatch.setattr(sync, "collect_archive_sources", lambda: sources)
    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--sql"])
    assert sync.main() == 0
    out = capsys.readouterr().out
    assert "INSERT INTO lesson_source" in out
    assert out.strip().splitlines()[-1].startswith("INSERT INTO lesson_sync_log")

    monkeypatch.setattr(sys, "argv", ["sync_lessons_to_d1.py", "--sql", "--no-archive-source"])
    assert sync.main() == 0
    assert "INSERT INTO lesson_source" not in capsys.readouterr().out
