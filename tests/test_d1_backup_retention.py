#!/usr/bin/env python3
"""Retention policy for the D1 backup bucket: 30 days of dailies, one checkpoint per month.

This script deletes objects from a backup bucket, which makes it the one piece of the backup
pipeline that can destroy data by being wrong. So the policy is pure (`decide()`), the tests feed
it canned listings instead of a bucket, and the invariants asserted here are the ones that matter
in an accident:

* the 30-day window is kept in full — a prune that eats a recent snapshot is worse than a bucket
  that grows;
* past the horizon, only the earliest snapshot of each month survives — that is the documented
  policy, not "whatever is oldest";
* keys that do not match the `d1/<date>/` layout (hand-placed objects, future formats, a date that
  does not parse) are reported and kept — deleting what you cannot classify is how backup tools
  become data-loss tools;
* a listing that cannot be read deletes nothing and exits 2.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from pathlib import Path

import pytest

import scripts.d1_backup_retention as retention

SCRIPT = [sys.executable, str(Path(__file__).resolve().parent.parent / "scripts" / "d1_backup_retention.py")]
TODAY = dt.date(2026, 12, 28)


def obj(key, last_modified="2026-01-01T00:00:00.000Z"):
    return {"key": key, "last_modified": last_modified, "size": 1}


def test_the_recent_window_is_kept_in_full():
    objects = [obj(f"d1/2026-12-{d:02d}/db.sql") for d in range(1, 29)]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    assert plan["delete"] == []
    assert all(f"d1/2026-12-{d:02d}/db.sql" in plan["keep"] for d in range(1, 29))


def test_past_the_horizon_only_each_month_s_earliest_snapshot_survives():
    objects = [obj(f"d1/2026-11-{d:02d}/db.sql") for d in (1, 5, 20)]
    objects += [obj(f"d1/2026-10-{d:02d}/db.sql") for d in (3, 25)]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    assert sorted(plan["delete"]) == ["d1/2026-10-25/db.sql", "d1/2026-11-05/db.sql",
                                      "d1/2026-11-20/db.sql"]
    assert "d1/2026-11-01/db.sql" in plan["keep"] and "d1/2026-10-03/db.sql" in plan["keep"]


def test_every_file_of_a_surviving_snapshot_dir_is_kept_together():
    # A snapshot is db.sql + ops.sql + manifest.json; a prune that keeps the dump but deletes its
    # manifest would leave an unverifiable object behind.
    keys = [f"d1/2026-10-03/{name}" for name in ("db.sql", "ops.sql", "manifest.json")]
    plan = retention.decide([obj(k) for k in keys], today=TODAY, keep_days=30, tmp_days=7)
    assert plan["delete"] == [] and set(plan["keep"]) == set(keys)


def test_keys_the_policy_cannot_classify_are_kept_and_reported():
    objects = [
        obj("some-random-object"),                       # not under d1/
        obj("d1/not-a-date/db.sql"),                     # directory that is not a date
        obj("d1/20261301-xx/db.sql"),                    # date-like prefix, unparseable
    ]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    assert plan["delete"] == []
    assert set(plan["keep"]) == {o["key"] for o in objects}
    assert plan["report"]["untouched_keys"] == 3


def test_an_extra_file_in_a_surviving_snapshot_dir_travels_with_its_dir():
    # Whatever a dated directory holds stays or goes together; the policy deletes directories, not
    # files it can pick out of one.
    objects = [
        obj("d1/2026-10-03/db.sql"), obj("d1/2026-10-03/extra-notes.txt"),
        obj("d1/2026-10-25/db.sql"), obj("d1/2026-10-25/extra-notes.txt"),
    ]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    assert sorted(plan["delete"]) == ["d1/2026-10-25/db.sql", "d1/2026-10-25/extra-notes.txt"]
    assert set(plan["keep"]) == {"d1/2026-10-03/db.sql", "d1/2026-10-03/extra-notes.txt"}


def test_same_day_versioned_snapshots_follow_their_date_with_month_checkpoint_root_only():
    # A snapshot's files are db.sql + ops.sql + manifest.json; same-day re-runs live under
    # d1/<date>/v<run_id>-<attempt>/. Recent dates keep all versions; an old monthly checkpoint
    # date keeps only its root snapshot (extra old versions are pruned); other old dates delete.
    def files(prefix):
        return [obj(f"{prefix}/{name}") for name in ("db.sql", "ops.sql", "manifest.json")]

    objects = (
        files("d1/2026-12-27")
        + files("d1/2026-12-27/v52223384566-1")
        + files("d1/2026-12-27/v52223384566-2")
        + files("d1/2026-11-01")
        + files("d1/2026-11-01/v52223384566-1")
        + files("d1/2026-11-05")
        + files("d1/2026-11-05/v52223384566-1")
        + files("d1/2026-11-05/v52223384566-2")
    )
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    kept_recent_versions = [f"d1/2026-12-27/v52223384566-{n}/{name}" for n in (1, 2)
                            for name in ("db.sql", "ops.sql", "manifest.json")]
    kept_monthly_root = [f"d1/2026-11-01/{name}"
                         for name in ("db.sql", "ops.sql", "manifest.json")]
    deleted_monthly_version = [f"d1/2026-11-01/v52223384566-1/{name}"
                               for name in ("db.sql", "ops.sql", "manifest.json")]
    deleted_other = [f"d1/2026-11-05{sfx}/{name}"
                     for sfx in ("", "/v52223384566-1", "/v52223384566-2")
                     for name in ("db.sql", "ops.sql", "manifest.json")]
    assert all(k in plan["keep"] for k in kept_recent_versions + kept_monthly_root)
    assert sorted(plan["delete"]) == sorted(deleted_monthly_version + deleted_other)
    assert plan["report"]["monthly_pruned_versions"] == 3
    retention.assert_monthly_roots_safe(objects, plan, today=TODAY, keep_days=30)


def test_old_monthly_date_with_only_versions_keeps_earliest_instead_of_whole_month():
    objects = [
        obj("d1/2026-11-01/v100-1/db.sql"),
        obj("d1/2026-11-01/v200-1/db.sql"),
        obj("d1/2026-11-05/db.sql"),
    ]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    assert "d1/2026-11-01/v100-1/db.sql" in plan["keep"]
    assert "d1/2026-11-01/v200-1/db.sql" in plan["delete"]
    assert "d1/2026-11-05/db.sql" in plan["delete"]
    retention.assert_monthly_roots_safe(objects, plan, today=TODAY, keep_days=30)


def test_predelete_assertion_refuses_to_delete_a_monthly_checkpoint_root():
    objects = [obj("d1/2026-11-01/db.sql")]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    bad = {"keep": [], "delete": ["d1/2026-11-01/db.sql"], "report": plan["report"]}
    with pytest.raises(SystemExit) as exc:
        retention.assert_monthly_roots_safe(objects, bad, today=TODAY, keep_days=30)
    assert exc.value.code == 2


def test_stale_staging_keys_are_swept_but_fresh_ones_are_not():
    objects = [
        obj("tmp/run-1/db.sql", last_modified="2026-12-27T04:10:00Z"),   # fresh: a run in flight
        obj("tmp/run-0/db.sql", last_modified="2026-12-15T04:10:00Z"),   # stale: a dead run
        obj("tmp/undated/db.sql", last_modified=""),                     # cannot be dated: keep
    ]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    assert plan["delete"] == ["tmp/run-0/db.sql"]
    assert "tmp/run-1/db.sql" in plan["keep"] and "tmp/undated/db.sql" in plan["keep"]


def test_the_monthly_rule_does_not_steal_recent_months_earliest(tmp_path):
    # The earliest December snapshot is inside the window anyway; the two rules must union, not
    # let the monthly rule delete days the 30-day rule keeps.
    objects = [obj(f"d1/2026-12-{d:02d}/db.sql") for d in range(1, 29)]
    plan = retention.decide(objects, today=TODAY, keep_days=30, tmp_days=7)
    assert plan["delete"] == []


def test_cli_dry_run_with_a_canned_listing_touches_nothing_and_prints_the_plan(tmp_path):
    listing = tmp_path / "listing.json"
    listing.write_text(json.dumps([
        obj("d1/2026-11-01/db.sql"), obj("d1/2026-11-05/db.sql"),
        obj("d1/2026-12-27/db.sql", last_modified="2026-12-27T04:10:00Z"),
    ]), encoding="utf-8")
    proc = subprocess.run(SCRIPT + ["--list-file", str(listing), "--dry-run"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={"PYTHONUTF8": "1", "PATH": "/usr/bin:/bin"})
    assert proc.returncode == 0, proc.stderr
    assert "delete d1/2026-11-05/db.sql" in proc.stdout
    assert "keep   d1/2026-11-01/db.sql" in proc.stdout


def test_live_run_without_a_token_fails_closed(monkeypatch, capsys):
    monkeypatch.delenv("CLOUDFLARE_API_TOKEN", raising=False)
    monkeypatch.setattr(sys, "argv", ["d1_backup_retention.py"])
    with pytest.raises(SystemExit) as exc:
        retention.main()
    assert exc.value.code == 2
    assert "refusing to run retention blind" in capsys.readouterr().err


def test_a_failed_bucket_listing_deletes_nothing(monkeypatch):
    def fake_urlopen(req, timeout=60):
        raise OSError("boom")

    monkeypatch.setattr(retention.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(SystemExit) as exc:
        retention.list_objects("misakanet-d1-backup", "acct", "stub-token")
    assert exc.value.code == 2


def test_a_listing_response_without_a_result_block_fails_closed(monkeypatch):
    class Resp:
        def read(self):
            return json.dumps({"success": True, "result": None}).encode()
        def __enter__(self):
            return self
        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(retention.urllib.request, "urlopen", lambda req, timeout=60: Resp())
    with pytest.raises(SystemExit) as exc:
        retention.list_objects("misakanet-d1-backup", "acct", "stub-token")
    assert exc.value.code == 2
