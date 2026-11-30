"""Tests for the daily SEO watcher and the baseline recorder.

The two things worth pinning here are both about *not lying to the reader*: a stale Search Console
reading must count as something to report, and the recorder must never leave a total that disagrees
with its own breakdown.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from scripts import seo_baseline, seo_watch


BASE = {
    "property": "https://misakanet.org/",
    "measured_on": "2026-11-23",
    "check_interval_days": 7,
    "indexed": 555,
    "not_indexed": 371,
    "not_indexed_breakdown": {
        "crawled_not_indexed": 154,
        "page_with_redirect": 185,
        "not_found_404": 16,
        "excluded_by_robots_txt": 10,
        "soft_404": 3,
        "other": 3,
    },
    "previous": None,
}


def _render(baseline, *, today, probe_exit=None, probe_output=""):
    return seo_watch.render(baseline, today=today, probe_exit=probe_exit, probe_output=probe_output)


def test_a_fresh_reading_with_a_clean_probe_asks_for_nothing():
    markdown, attention = _render(BASE, today=dt.date(2026, 11, 28), probe_exit=0)
    assert attention is False
    assert "Overdue" not in markdown


def test_a_stale_reading_is_something_to_report_even_when_the_probe_passes():
    """The whole reason this file exists: silence is not the same as health.

    A reading older than the interval means the number describes a site that has since changed, so
    `attention` must be true even though every automated check passed.
    """
    markdown, attention = _render(BASE, today=dt.date(2026, 12, 6), probe_exit=0)
    assert attention is True
    assert "Overdue" in markdown
    assert "13 day(s) ago" in markdown
    # the fix has to be in the report, not in a doc the reader has to go find
    assert "scripts/seo_baseline.py" in markdown


def test_the_boundary_day_is_not_overdue():
    """`>` not `>=`: on the day the interval elapses the reading is still current."""
    _markdown, attention = _render(BASE, today=dt.date(2026, 11, 30), probe_exit=0)
    assert attention is False


def test_a_failing_probe_is_something_to_report_and_carries_its_own_output():
    markdown, attention = _render(BASE, today=dt.date(2026, 11, 24), probe_exit=1,
                                 probe_output="❌ /sitemap.xml -> 500")
    assert attention is True
    assert "❌" in markdown
    assert "/sitemap.xml -> 500" in markdown   # the reader gets the reason, not just a red mark


def test_skipping_the_probe_is_not_read_as_a_pass():
    """`probe_exit=None` must render as "skipped", never as a green tick.

    A check that did not run is not a check that passed — that confusion is the failure mode this
    repository has spent the most time on.
    """
    markdown, _attention = _render(BASE, today=dt.date(2026, 11, 24), probe_exit=None)
    assert "Skipped" in markdown
    assert "all pass" not in markdown


def test_direction_is_reported_when_a_previous_reading_exists():
    baseline = json.loads(json.dumps(BASE))
    baseline["previous"] = {"measured_on": "2026-11-16", "crawled_not_indexed": 180}
    markdown, _ = _render(baseline, today=dt.date(2026, 11, 24), probe_exit=0)
    assert "180 → 154" in markdown
    assert "−26" in markdown


def test_a_missing_baseline_stops_the_report_instead_of_guessing():
    with pytest.raises(SystemExit):
        seo_watch.load_baseline(pathlib_path_that_does_not_exist())


def pathlib_path_that_does_not_exist():
    import pathlib
    return pathlib.Path("/nonexistent/seo-baseline.json")


def test_recorder_moves_the_old_number_into_previous():
    updated = seo_baseline.update(BASE, indexed=561, crawled_not_indexed=121, breakdown={},
                                  measured_on="2026-11-30")
    assert updated["previous"] == {"measured_on": "2026-11-23", "crawled_not_indexed": 154}
    assert updated["indexed"] == 561
    assert updated["not_indexed_breakdown"]["crawled_not_indexed"] == 121
    assert updated["measured_on"] == "2026-11-30"


def test_recorder_computes_the_total_from_the_breakdown():
    """A hand-typed total that disagrees with the parts is a bug that lives for months."""
    updated = seo_baseline.update(BASE, indexed=None, crawled_not_indexed=121, breakdown={},
                                  measured_on="2026-11-30")
    parts = updated["not_indexed_breakdown"]
    assert updated["not_indexed"] == sum(parts.values())
    assert updated["not_indexed"] == 338    # 121 + 185 + 16 + 10 + 3 + 3


def test_recorder_does_not_mutate_its_input():
    """A dry run must not be able to half-apply."""
    before = json.loads(json.dumps(BASE))
    seo_baseline.update(BASE, indexed=1, crawled_not_indexed=1, breakdown={}, measured_on="2026-11-30")
    assert BASE == before


def test_recorder_keeps_unmentioned_buckets():
    """Search Console renames buckets occasionally; a partial reading must not zero the others."""
    updated = seo_baseline.update(BASE, indexed=None, crawled_not_indexed=100,
                                  breakdown={"page_with_redirect": 190}, measured_on="2026-11-30")
    parts = updated["not_indexed_breakdown"]
    assert parts["page_with_redirect"] == 190
    assert parts["not_found_404"] == 16


def test_probe_child_gets_utf8_stdout(monkeypatch):
    """The probe prints ✅ on its first line; started with a piped stdout it inherits the locale codec.

    Measured 2026-11-30 on a Windows host: without `PYTHONIOENCODING` in the child env the probe died
    with `UnicodeEncodeError` and the watcher reported that as a **real site failure**. The fix is
    two-sided (the probe reconfigures its own stdout; this passes the env anyway), and this test
    pins the second half, because CI is UTF-8 and would never notice its absence.
    """
    seen = {}

    class FakeProc:
        returncode = 0
        stdout = "✅ ok"
        stderr = ""

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        return FakeProc()

    monkeypatch.setattr(seo_watch.subprocess, "run", fake_run)
    exit_code, output = seo_watch.run_probe(["python3", "scripts/seo_probe.py"])

    assert exit_code == 0
    assert "✅ ok" in output
    assert seen["encoding"] == "utf-8"
    assert seen["env"]["PYTHONIOENCODING"] == "utf-8"
