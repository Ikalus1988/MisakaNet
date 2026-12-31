#!/usr/bin/env python3
"""Tests for the offline, read-only bounty backlog reconciliation script (J2)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from scripts.migrations import reconcile_bounty_backlog as rbb  # noqa: E402

SCRIPT = REPO / "scripts" / "migrations" / "reconcile_bounty_backlog.py"

ISSUES_JSONL = [
    {
        "number": 1753,
        "title": "Fix Windows console GBK encoding crash",
        "body": "Report printing emoji fails on cp936.",
        "labels": [{"name": "bounty"}, {"name": "ready"}],
        "state": "open",
        "url": "https://github.com/Ikalus1988/MisakaNet/issues/1753",
    },
    {
        "number": 1754,
        "title": "Fix Windows console GBK encoding crash today",
        "body": "Report printing emoji fails on cp936.",
        "labels": ["bounty"],
        "state": "open",
        "html_url": "https://github.com/Ikalus1988/MisakaNet/issues/1754",
    },
    {
        "number": 1755,
        "title": "Terraform provider state lock timeout",
        "body": "provider state lock hangs",
        "labels": ["bounty"],
        "state": "open",
        "url": "https://github.com/Ikalus1988/MisakaNet/issues/1755",
    },
    {
        "number": 1756,
        "title": "Docker build cache permission denied",
        "body": "build cache ownership error",
        "labels": ["bounty"],
        "state": "open",
        "url": "https://github.com/Ikalus1988/MisakaNet/issues/1756",
    },
    {
        "number": 1757,
        "title": "Kernel module reload guard",
        "body": "module reload panic",
        "labels": ["bounty", "keep"],
        "state": "open",
        "url": "https://github.com/Ikalus1988/MisakaNet/issues/1757",
    },
    {
        "number": 1758,
        "title": "Closed bounty item",
        "body": "",
        "labels": ["bounty"],
        "state": "closed",
        "url": "https://github.com/Ikalus1988/MisakaNet/issues/1758",
    },
    {
        "number": 1759,
        "title": "Not a bounty",
        "body": "plain bug",
        "labels": ["bug"],
        "state": "open",
        "url": "https://github.com/Ikalus1988/MisakaNet/issues/1759",
    },
    {
        "number": 1760,
        "title": "PR disguised as bounty",
        "body": "this is a pull request",
        "labels": ["bounty"],
        "state": "open",
        "pull_request": {"url": "https://api.github.com/repos/Ikalus1988/MisakaNet/pulls/1760"},
    },
    {
        "number": 1761,
        "title": "Quantum widget calibration manual",
        "body": "calibrate photons carefully",
        "labels": ["bounty"],
        "state": "open",
        "url": "https://github.com/Ikalus1988/MisakaNet/issues/1761",
    },
    "not-a-dict-row",
    {"number": "not-a-number", "title": "broken number", "labels": ["bounty"]},
]

LESSONS = {
    "lessons": [
        {
            "id": "utf8-report-hardening",
            "title": "Report script UTF-8 output hardening",
            "summary": "Unrelated hardening notes.",
            "tags": ["encoding"],
            "provenance": {"issue": 1753},
        },
        {
            "id": "terraform-lock",
            "title": "Terraform provider state lock timeout",
            "summary": "State lock hangs.",
            "tags": ["terraform", "provider", "state", "lock", "timeout"],
        },
        {
            "id": "zfs-tuning",
            "title": "ZFS scrubbing tuning",
            "summary": "See other/repo#1756 for more context.",
            "tags": ["zfs", "storage"],
            "provenance": {"issue": "other/repo#1756"},
        },
        {
            "id": "kernel-guard",
            "title": "Unrelated documentation note",
            "summary": "Points at intake-1757.",
            "tags": ["misc"],
        },
    ]
}


def _write_fixture(tmp_path: Path) -> tuple[Path, Path]:
    issues = tmp_path / "issues.jsonl"
    issues.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in ISSUES_JSONL) + "\n",
        encoding="utf-8",
    )
    lessons = tmp_path / "lessons.json"
    lessons.write_text(json.dumps(LESSONS, ensure_ascii=False), encoding="utf-8")
    return issues, lessons


def _run(capsys, argv: list[str]) -> tuple[int, str, str]:
    code = rbb.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _json_report(capsys, argv: list[str]) -> dict:
    code, out, err = _run(capsys, argv)
    assert code == 0, err
    return json.loads(out)


def test_offline_default_analysis_and_no_subprocess(tmp_path, monkeypatch, capsys):
    issues, lessons = _write_fixture(tmp_path)

    def _forbidden(*args, **kwargs):
        raise AssertionError(f"offline run must not spawn subprocess: {args}")

    monkeypatch.setattr(subprocess, "run", _forbidden)
    report = _json_report(capsys, [
        "--issues", str(issues),
        "--lessons-index", str(lessons),
        "--json",
    ])

    numbers = {item["number"] for item in report["issues"]}
    assert numbers == {1753, 1754, 1755, 1756, 1757, 1761}
    assert 1758 not in numbers  # closed
    assert 1759 not in numbers  # non-bounty
    assert 1760 not in numbers  # PR

    by_number = {item["number"]: item for item in report["issues"]}
    # Strong vs weak coverage separation.
    assert by_number[1753]["coverage"] == "explicit_citation"
    assert by_number[1753]["explicit_citations"] == ["utf8-report-hardening"]
    assert by_number[1755]["coverage"] == "similarity_candidate"
    assert by_number[1755]["explicit_citations"] == []
    assert by_number[1755]["similarity_candidates"]
    assert by_number[1756]["coverage"] == "uncovered"  # cross-repo ref ignored
    assert by_number[1756]["explicit_citations"] == []
    assert by_number[1761]["coverage"] == "uncovered"

    # Cross-batch and guards.
    assert by_number[1753]["also_ready"] is True
    assert by_number[1755]["also_ready"] is False
    assert by_number[1757]["guarded"] is True
    assert "DO NOT auto-close (guarded/question-protected)" in by_number[1757]["suggested_action"]
    assert by_number[1757]["coverage"] == "explicit_citation"
    assert by_number[1753]["guarded"] is False

    skipped = report["summary"]["skipped"]
    assert skipped["closed"] == 1
    assert skipped["non_bounty"] == 1
    assert skipped["pull_request"] == 1
    assert skipped["invalid_number"] == 1
    assert skipped["non_dict"] == 1

    assert report["summary"]["open_bounty"] == 6
    assert report["summary"]["also_ready"] == 1
    assert report["summary"]["guarded"] == 1
    assert report["summary"]["coverage"] == {
        "explicit_citation": 2,
        "similarity_candidate": 1,
        "uncovered": 3,
    }


def test_duplicate_clusters_and_threshold_split(tmp_path, monkeypatch, capsys):
    issues, lessons = _write_fixture(tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no subprocess")))

    report = _json_report(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons), "--json",
    ])
    clusters = report["duplicate_clusters"]
    assert len(clusters) == 1
    cluster = clusters[0]
    assert cluster["canonical_number"] == 1753
    assert cluster["numbers"] == [1753, 1754]
    assert cluster["size"] == 2
    assert 0.55 <= cluster["max_similarity"] < 0.99
    # Unrelated #1761 must not enter the cluster.
    assert 1761 not in cluster["numbers"]

    split = _json_report(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons),
        "--cluster-threshold", "0.99", "--json",
    ])
    assert split["duplicate_clusters"] == []


def test_json_list_input_supports_url_and_dict_labels(tmp_path, monkeypatch, capsys):
    issues_json = tmp_path / "issues.json"
    issues_json.write_text(json.dumps([
        {
            "number": 42,
            "title": "List input issue",
            "labels": [{"name": "bounty"}],
            "url": "https://github.com/Ikalus1988/MisakaNet/issues/42",
        },
    ]), encoding="utf-8")
    lessons = tmp_path / "lessons.json"
    lessons.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no subprocess")))
    report = _json_report(capsys, [
        "--issues", str(issues_json), "--lessons-index", str(lessons), "--json",
    ])
    assert [item["number"] for item in report["issues"]] == [42]
    assert report["issues"][0]["url"] == "https://github.com/Ikalus1988/MisakaNet/issues/42"
    assert report["duplicate_clusters"] == []


def test_empty_inputs_return_zero(tmp_path, monkeypatch, capsys):
    issues = tmp_path / "issues.json"
    issues.write_text("[]", encoding="utf-8")
    lessons = tmp_path / "lessons.json"
    lessons.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no subprocess")))
    report = _json_report(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons), "--json",
    ])
    assert report["summary"]["open_bounty"] == 0
    assert report["issues"] == []
    assert report["duplicate_clusters"] == []


def test_explicit_reference_rules_unit():
    assert 1753 in rbb.explicit_citation_numbers({"title": "Fixes #1753 and intake-1753"})
    assert 1753 in rbb.explicit_citation_numbers({"summary": "Ikalus1988/MisakaNet#1753"})
    assert 1753 not in rbb.explicit_citation_numbers({"title": "Fixes other/repo#1753"})
    assert 1753 not in rbb.explicit_citation_numbers({"provenance": {"issue": "other/repo#1753"}})
    assert 1753 not in rbb.explicit_citation_numbers({"summary": "See https://github.com/other/repo/issues/1753"})
    assert 1753 in rbb.explicit_citation_numbers({"provenance": {"issue": 1753}})
    assert 1753 in rbb.explicit_citation_numbers({"provenance": {"intake": "intake-1753"}})
    assert 1753 in rbb.explicit_citation_numbers({"title": "see #1753"})


def test_cjk_bigram_tokenization_and_jaccard():
    tokens = rbb.tokenize("修复 中文 控制台 崩溃")
    assert "修复" in tokens
    assert "控制" in tokens
    assert "中文" in tokens
    assert rbb.jaccard(tokens, tokens) == 1.0
    assert rbb.jaccard(set(), tokens) == 0.0


@pytest.mark.parametrize("bad", ["0", "1.5", "-0.1", "abc", "nan"])
def test_invalid_cluster_threshold_exits_2(tmp_path, capsys, bad):
    issues, lessons = _write_fixture(tmp_path)
    code, out, err = _run(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons),
        "--cluster-threshold", bad, "--json",
    ])
    assert code == 2
    assert out == ""
    assert "error:" in err


def test_invalid_similarity_threshold_exits_2(tmp_path, capsys):
    issues, lessons = _write_fixture(tmp_path)
    code, _out, err = _run(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons),
        "--similarity-threshold", "0", "--json",
    ])
    assert code == 2
    assert "error:" in err


def test_bad_json_and_missing_files_exit_2(tmp_path, capsys):
    issues, lessons = _write_fixture(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text('{"not": valid', encoding="utf-8")
    code, _out, err = _run(capsys, [
        "--issues", str(bad), "--lessons-index", str(lessons), "--json",
    ])
    assert code == 2
    assert "error:" in err

    code, _out, _err = _run(capsys, [
        "--issues", str(tmp_path / "missing.json"), "--lessons-index", str(lessons), "--json",
    ])
    assert code == 2

    bad_lessons = tmp_path / "bad_lessons.json"
    bad_lessons.write_text('{"lessons": "not-a-list"}', encoding="utf-8")
    code, _out, _err = _run(capsys, [
        "--issues", str(issues), "--lessons-index", str(bad_lessons), "--json",
    ])
    assert code == 2


def test_dry_run_and_out_file(tmp_path, monkeypatch, capsys):
    issues, lessons = _write_fixture(tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no subprocess")))
    out_path = tmp_path / "report.json"
    code, out, err = _run(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons),
        "--dry-run", "--json", "--out", str(out_path),
    ])
    assert code == 0, err
    assert out == ""
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["mode"]["dry_run"] is True
    assert report["mode"]["issues_source"] == "snapshot"


def test_text_output_contains_summary(tmp_path, monkeypatch, capsys):
    issues, lessons = _write_fixture(tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no subprocess")))
    code, out, err = _run(capsys, ["--issues", str(issues), "--lessons-index", str(lessons)])
    assert code == 0, err
    assert "Bounty backlog reconciliation" in out
    assert "#1753" in out
    assert "Duplicate clusters" in out


def test_default_lessons_index_is_offline(tmp_path, monkeypatch, capsys):
    issues, _lessons = _write_fixture(tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no subprocess")))
    report = _json_report(capsys, ["--issues", str(issues), "--json"])
    assert report["summary"]["open_bounty"] == 6


def test_live_gh_fallback_is_read_only(tmp_path, monkeypatch, capsys):
    issues, lessons = _write_fixture(tmp_path)
    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(ISSUES_JSONL[:1], ensure_ascii=False),
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    report = _json_report(capsys, ["--lessons-index", str(lessons), "--json"])
    assert report["mode"]["issues_source"] == "gh_readonly"
    assert len(calls) == 1
    assert calls[0][:4] == ["gh", "issue", "list", "--repo"]
    assert "--state" in calls[0] and "open" in calls[0]
    assert not any(part in {"close", "edit", "comment", "create", "delete"} for part in calls[0])
    assert report["summary"]["open_bounty"] == 1


def test_main_calls_force_utf8_streams(tmp_path, monkeypatch, capsys):
    issues, lessons = _write_fixture(tmp_path)
    calls = []
    monkeypatch.setattr(rbb, "force_utf8_streams", lambda: calls.append(True))
    code, _out, err = _run(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons), "--json",
    ])
    assert code == 0, err
    assert calls == [True]


def test_source_has_no_write_commands():
    source = SCRIPT.read_text(encoding="utf-8")
    for forbidden in ("--apply", "issue close", "issue edit", "issue comment"):
        assert forbidden not in source, f"forbidden write token found: {forbidden}"


# ── D7 false duplicate giant-cluster regression (L1) ────────────────────────────────────────────

OPIRE_DETAILS_FOOTER = (
    "<details>\n"
    "<summary>Opire details</summary>\n\n"
    "This repo is using Opire to reward contributors. Opire pays out a bounty when a linked pull "
    "request is merged, and the reward is held and paid by Opire, not by this repository.\n"
    "</details>\n"
)


def _bounty_body(title: str, linked: list[tuple[int, str]], shared: list[str]) -> str:
    anchor = linked[0][0] if linked else 0
    lines = [
        f"<!-- misakanet-question-bounty:anchor-{anchor} -->",
        f"# {title}",
        "",
        "## Context",
        "",
        "These intakes ask about something no lesson covers. Measured through the production retrieval "
        "path (BM25 plus the IDF-weighted relevance floor), every one of them returns `no_match` — so "
        "there is nothing to link the asker to, and the answer has to be written by someone who saw the failure.",
        "",
    ]
    for number, question_title in linked:
        lines.append(f"- #{number} — [Question] {question_title}")
    if shared:
        lines += ["", f"_Shared vocabulary that grouped them: `{'`, `'.join(shared)}`._"]
    lines += [
        "",
        "## Deliverable",
        "",
        "**An answer, posted as a comment on each question issue above.** No pull request is needed and "
        "none is expected — the answer is what the asker needs.",
        "",
        "## MANDATORY ACCEPTANCE CRITERIA (AC)",
        "",
        "- [ ] Paste the command you ran and the output you got. Not a description of what you did.",
        "- [ ] It names the version / environment it was observed on.",
        "",
        "## How to claim",
        "",
        "- [ ] Comment `/try` (or `/claim`) here so others know you are on it.",
        "",
        "## What the reward is, stated plainly",
        "",
        "**This is a `zero-bounty` task: $0.** The reward is the answer being reused.",
        "",
        "## Optional: also land it as a lesson",
        "",
        "Never required for this task.",
        "",
        "## Closes",
        "",
        "An answer closes this task once a maintainer labels it `answered`.",
        "",
        OPIRE_DETAILS_FOOTER,
    ]
    return "\n".join(lines)


def _bounty_issue(number: int, topic: str, linked: list[tuple[int, str]], shared: list[str]) -> dict:
    if topic:
        title = f"[Bounty] `{topic}` — answer {len(linked)} linked question(s)"
    else:
        title = f"[Bounty] Answer the {len(linked)} linked question(s)"
    return {
        "number": number,
        "title": title,
        "body": _bounty_body(title, linked, shared),
        "labels": ["bounty"],
        "state": "open",
        "url": f"https://github.com/Ikalus1988/MisakaNet/issues/{number}",
    }


def test_real_boilerplate_bounties_with_different_topics_do_not_cluster(tmp_path, capsys):
    rows = [
        _bounty_issue(
            7001,
            "qbittorrent missingFiles",
            [
                (6304, "qBittorrent missingFiles readback"),
                (6305, "qBittorrent missingFiles state"),
            ],
            ["missingfiles", "qbittorrent"],
        ),
        _bounty_issue(
            7002,
            "lxc proxmox boot",
            [
                (6401, "Proxmox LXC boot hang"),
                (6402, "Proxmox LXC start timeout"),
            ],
            ["lxc", "proxmox"],
        ),
        _bounty_issue(
            7003,
            "editor movefiles manifest",
            [
                (6501, "Editor moveFiles manifest"),
                (6502, "Manifest path rewrite"),
            ],
            ["movefiles", "manifest"],
        ),
    ]
    # Anti-false-green proof: the old raw-prefix tokenization would merge these three.
    old_tokens = {
        row["number"]: rbb.tokenize(
            row["title"] + " " + row["body"][:600], drop_stopwords=True
        )
        for row in rows
    }
    assert rbb.jaccard(old_tokens[7001], old_tokens[7002]) >= rbb.DEFAULT_CLUSTER_THRESHOLD
    assert rbb.jaccard(old_tokens[7001], old_tokens[7003]) >= rbb.DEFAULT_CLUSTER_THRESHOLD

    issues = tmp_path / "bounty_issues.json"
    issues.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    lessons = tmp_path / "lessons.json"
    lessons.write_text("[]", encoding="utf-8")
    report = _json_report(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons), "--json",
    ])
    assert report["thresholds"]["cluster"] == 0.55
    assert report["duplicate_clusters"] == []


def test_same_topic_boilerplate_bounties_still_cluster(tmp_path, capsys):
    rows = [
        _bounty_issue(
            7004,
            "qbittorrent missingFiles auto_tmm setLocation",
            [
                (6304, "qBittorrent missingFiles auto_tmm setLocation operator verify readback"),
                (6305, "qBittorrent missingFiles auto_tmm setLocation migration helper verify"),
            ],
            ["missingfiles", "qbittorrent", "autotmm", "setlocation"],
        ),
        _bounty_issue(
            7005,
            "qbittorrent missingFiles auto_tmm setLocation",
            [
                (6304, "qBittorrent missingFiles auto_tmm setLocation operator verify readback"),
                (6306, "qBittorrent missingFiles auto_tmm setLocation migration helper verify"),
            ],
            ["missingfiles", "qbittorrent", "autotmm", "setlocation"],
        ),
    ]
    issues = tmp_path / "bounty_issues.json"
    issues.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    lessons = tmp_path / "lessons.json"
    lessons.write_text("[]", encoding="utf-8")
    report = _json_report(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons), "--json",
    ])
    clusters = report["duplicate_clusters"]
    assert len(clusters) == 1
    cluster = clusters[0]
    assert cluster["canonical_number"] == 7004
    assert cluster["numbers"] == [7004, 7005]
    assert cluster["size"] == 2
    assert cluster["min_similarity"] >= 0.55
    assert cluster["max_similarity"] >= cluster["min_similarity"]


def test_complete_linkage_prevents_chain_giant_cluster():
    issues = [
        {"number": 8001, "title": "alpha beta gamma delta", "body": "", "labels": ["bounty"]},
        {"number": 8002, "title": "gamma delta epsilon zeta", "body": "", "labels": ["bounty"]},
        {"number": 8003, "title": "epsilon zeta eta theta", "body": "", "labels": ["bounty"]},
    ]
    tokens = {issue["number"]: rbb._cluster_text_tokens(issue) for issue in issues}
    assert rbb.jaccard(tokens[8001], tokens[8002]) >= 0.3
    assert rbb.jaccard(tokens[8002], tokens[8003]) >= 0.3
    assert rbb.jaccard(tokens[8001], tokens[8003]) == 0.0

    clusters = rbb.duplicate_clusters(issues, 0.3)
    assert all(cluster["size"] < 3 for cluster in clusters)
    assert not any(
        {8001, 8002, 8003} <= set(cluster["numbers"]) for cluster in clusters
    )
    assert not any(
        {8001, 8003} <= set(cluster["numbers"]) for cluster in clusters
    )
    for cluster in clusters:
        assert cluster["min_similarity"] >= 0.3
        assert "min_similarity" in cluster
        assert "max_similarity" in cluster
        assert "titles" in cluster


def test_strip_bounty_boilerplate_keeps_semantics_and_empty_shells_do_not_cluster(tmp_path, capsys):
    linked = [
        (6304, "qBittorrent missingFiles auto_tmm setLocation operator verify readback"),
        (6305, "qBittorrent missingFiles Web API readback confirms torrent state"),
    ]
    sample = _bounty_issue(
        7100,
        "qbittorrent missingFiles",
        linked,
        ["missingfiles", "qbittorrent"],
    )
    cleaned = rbb.strip_bounty_boilerplate(sample["title"], sample["body"])
    assert "<!--" not in cleaned
    assert "<details" not in cleaned
    assert "Opire" not in cleaned
    assert "These intakes" not in cleaned
    assert "MANDATORY ACCEPTANCE CRITERIA" not in cleaned
    assert "linked question" not in cleaned.lower()
    assert "[Bounty]" not in cleaned
    assert "qbittorrent" in cleaned.lower()
    assert "#6304" in cleaned
    assert "missingFiles" in cleaned

    empty_template = [
        _bounty_issue(7201, "", [], []),
        _bounty_issue(7202, "", [], []),
    ]
    # Same shell title, but no semantic topic or linked questions after stripping.
    assert len(rbb._cluster_text_tokens(empty_template[0])) < rbb.MIN_CLUSTER_TOKENS
    issues = tmp_path / "shells.json"
    issues.write_text(json.dumps(empty_template, ensure_ascii=False), encoding="utf-8")
    lessons = tmp_path / "lessons.json"
    lessons.write_text("[]", encoding="utf-8")
    report = _json_report(capsys, [
        "--issues", str(issues), "--lessons-index", str(lessons), "--json",
    ])
    assert report["duplicate_clusters"] == []
