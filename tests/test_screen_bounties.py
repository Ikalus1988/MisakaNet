#!/usr/bin/env python3
"""Offline and source-shape tests for ``scripts/screen_bounties.py`` (#6562).

The screening CLI exists to decide four things from read-only evidence: how much a bounty is
funded, who has claimed/attempted it, whether the issue is closed, and whether the signals conflict
(the answer is then ``ambiguous`` — never a guessed winner). The fixtures below are inline so every
scenario is a single named object and the CLI's ``--input`` path runs without a network call.

A separate test parses the script's AST and asserts that its only network primitive is an explicit
HTTP ``GET`` — no POST/PUT/PATCH/DELETE, no ``data=`` body on ``urlopen``.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from scripts import screen_bounties as sb  # noqa: E402

ISSUE = 6562


def comment(author: str, body: str, cid: int = 1, url: str | None = None) -> dict:
    entry = {
        "id": cid,
        "user": {"login": author},
        "body": body,
        "html_url": url or f"https://github.com/Ikalus1988/MisakaNet/issues/{ISSUE}#issuecomment-{cid}",
    }
    return entry


def issue(body: str = "", comments: list | None = None, *, state: str = "open",
          state_reason: str | None = None, title: str = "[Bounty] Screen bounties") -> dict:
    out = {
        "number": ISSUE,
        "title": title,
        "body": body,
        "state": state,
        "state_reason": state_reason,
        "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/{ISSUE}",
        "user": {"login": "maintainer"},
        "comments": comments or [],
    }
    return out


OPIRE_BANNER = (
    "<details><summary>This repo is using Opire</summary>\n"
    "Everyone can add rewards for this issue commenting <code>/reward 100</code>.\n"
    "If someone starts working, comment <code>/try</code>.\n"
    "When opening a PR, comment <code>/claim #6562</code>.\n"
    "</details>\n"
)

# ── the scenario table (at least 6 discussion/state shapes) ─────────────────────────────────────

SCENARIOS = {
    "funded-no-claim": (
        issue(
            body=OPIRE_BANNER,
            comments=[comment("sponsor", "/reward 100", cid=11)],
        ),
        dict(issue=ISSUE, rewards_usd=100, funding_status="funded", claimants=[],
             status="available", verdict="AVAILABLE", ambiguous=False),
    ),
    "multi-reward": (
        issue(comments=[
            comment("sponsor-a", "/reward 100", cid=12),
            comment("sponsor-b", "/reward $50.50", cid=13),
            comment("sponsor-c", "/reward 25", cid=14),
        ]),
        dict(issue=ISSUE, rewards_usd=175.5, funding_status="funded", claimants=[],
             status="available", ambiguous=False),
    ),
    "single-try": (
        issue(comments=[comment("alice", "/try", cid=15)]),
        dict(issue=ISSUE, rewards_usd=0, funding_status="unfunded", claimants=[],
             attempters=["alice"], status="attempted", ambiguous=False),
    ),
    "single-claim": (
        issue(comments=[
            comment("sponsor", "/reward 80", cid=16),
            comment("alice", "/claim #6562", cid=17),
        ]),
        dict(issue=ISSUE, rewards_usd=80, claimants=["alice"], attempters=[],
             status="claimed", verdict="CLAIMED", ambiguous=False),
    ),
    "closed-resolved": (
        issue(
            comments=[comment("alice", "/claim #6562", cid=18)],
            state="closed", state_reason="completed",
        ),
        dict(issue=ISSUE, state="closed", claimants=["alice"], status="closed",
             verdict="CLOSED", ambiguous=False),
    ),
    "unfunded-unclaimed": (
        issue(body="A question bounty with no comments."),
        dict(issue=ISSUE, rewards_usd=0, funding_status="unfunded", claimants=[],
             attempters=[], status="available", ambiguous=False),
    ),
    "conflicting-claimants": (
        issue(comments=[
            comment("alice", "/claim #6562", cid=19),
            comment("bob", "/claim #6562", cid=20),
        ]),
        dict(issue=ISSUE, claimants=["alice", "bob"], status="ambiguous",
             verdict="AMBIGUOUS", ambiguous=True),
    ),
    "claim-vs-other-try": (
        issue(comments=[
            comment("alice", "/claim #6562", cid=21),
            comment("bob", "/try", cid=22),
        ]),
        dict(issue=ISSUE, claimants=["alice"], attempters=["bob"], status="ambiguous",
             verdict="AMBIGUOUS", ambiguous=True),
    ),
    "multiple-attempts": (
        issue(comments=[
            comment("alice", "/try", cid=23),
            comment("bob", "/try", cid=24),
        ]),
        dict(issue=ISSUE, attempters=["alice", "bob"], status="ambiguous",
             verdict="AMBIGUOUS", ambiguous=True),
    ),
    "fenced-and-indented-quotes": (
        issue(
            body=(
                "Example commands:\n"
                "```text\n/reward 999\n/try\n/claim #6562\n```\n"
                "~~~\n/reward 500\n/try\n/claim #6562\n~~~\n"
                "    /reward 700\n"
                "\t/try\n"
                "Inline quote: `/reward 300` and `/claim #6562`.\n"
                "</code> real text after fake code\n"
                + OPIRE_BANNER
                + "<!-- /reward 400 /try /claim #6562 -->\n"
            ),
            comments=[
                comment("quoter", "Here is what not to do:\n```bash\n/try\n```", cid=25),
                comment("indenter", "    /claim #6562\n", cid=26),
                comment("sponsor", "Actual reward:\n/reward 40", cid=27),
            ],
        ),
        dict(issue=ISSUE, rewards_usd=40, claimants=[], attempters=[],
             status="available", ambiguous=False),
    ),
}


def analyse(name: str) -> dict:
    raw, _expected = SCENARIOS[name]
    return sb.analyse_issue(raw)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_each_scenario_has_the_expected_state(name):
    _raw, expected = SCENARIOS[name]
    result = analyse(name)
    for key, value in expected.items():
        assert result[key] == value, f"{name}: {key} was {result[key]!r}, expected {value!r}"


def test_conflict_is_diagnosable_and_does_not_guess_a_winner():
    result = analyse("conflicting-claimants")
    assert result["ambiguous"] is True
    assert result["status"] == "ambiguous"
    assert any("multiple_claimants" in d and "alice" in d and "bob" in d
               for d in result["diagnostics"])
    # Both claims stay in the evidence list; nothing picks one of them as the claimant.
    assert result["claimants"] == ["alice", "bob"]
    assert len([e for e in result["evidence"] if e["kind"] == "claim"]) == 2


def test_claim_vs_attempt_and_multiple_attempts_are_labelled():
    claim_vs_try = analyse("claim-vs-other-try")
    assert any(d.startswith("claim_vs_attempt_conflict") for d in claim_vs_try["diagnostics"])
    multi_try = analyse("multiple-attempts")
    assert any(d.startswith("multiple_attempts") for d in multi_try["diagnostics"])
    assert multi_try["status"] == "ambiguous"


def test_claim_target_mismatch_is_ambiguous_not_silently_dropped():
    raw = issue(comments=[comment("alice", "/claim #9999", cid=30)])
    result = sb.analyse_issue(raw)
    assert result["claimants"] == []
    assert result["ambiguous"] is True
    assert result["status"] == "ambiguous"
    assert any("#9999" in d and "claim_target_mismatch" in d for d in result["diagnostics"])
    assert result["evidence"][0]["target_issue"] == 9999


def test_code_blocks_and_html_banner_do_not_create_fake_evidence():
    result = analyse("fenced-and-indented-quotes")
    assert result["rewards_usd"] == 40
    assert [e["kind"] for e in result["evidence"]] == ["reward"]
    assert result["claimants"] == []
    assert result["attempters"] == []
    assert result["diagnostics"] == []


def test_visible_text_handles_unclosed_fence_and_html_tags():
    unclosed = sb.visible_text("before\n```\n/reward 10\n/try\n<code>/claim #1</code>\nafter /try")
    assert "/reward" not in unclosed
    assert "/claim" not in unclosed
    assert "after" not in unclosed, "an unclosed fence swallows the rest of the comment"
    closed = sb.visible_text("before\n```\n/reward 10\n```\n<code>/claim #1</code>\nafter /try")
    assert "before" in closed and "after /try" in closed
    assert "/reward" not in closed and "/claim" not in closed


def test_visible_text_hides_script_and_details_with_parser_end_tag_shapes():
    # HTML end tags can carry ignored whitespace/attributes; the scrubber must still close them.
    weird_script = (
        "<script type=\"text/javascript\">/reward 999 /try</script\t\n bar>"
        "<details open><summary>Opire</summary><code>/claim #6562</code></details\t\n junk>"
        "visible /try"
    )
    text = sb.visible_text(weird_script)
    assert "/reward" not in text
    assert "/claim" not in text
    assert "/try" not in text.split("visible", 1)[0]
    assert "visible" in text
    assert sb.extract_evidence(
        "<script>/try</script\t\n bar>\n/reward 5", author="alice", ref="comment #1"
    ) == [{
        "kind": "reward", "author": "alice", "amount_usd": 5.0, "target_issue": None,
        "source": "comment #1", "comment_id": None, "url": None, "excerpt": "/reward 5",
    }]


def test_evidence_points_at_the_comment_that_supplied_it():
    raw = issue(
        body=OPIRE_BANNER,
        comments=[
            comment("sponsor", "/reward 100", cid=101),
            comment("alice", "/claim #6562", cid=102,
                    url=f"https://github.com/Ikalus1988/MisakaNet/issues/{ISSUE}#issuecomment-102"),
        ],
    )
    result = sb.analyse_issue(raw)
    by_kind = {e["kind"]: e for e in result["evidence"]}
    assert by_kind["reward"]["source"] == "comment #1 (id=101)"
    assert by_kind["reward"]["author"] == "sponsor"
    assert by_kind["reward"]["amount_usd"] == 100.0
    assert by_kind["claim"]["source"] == "comment #2 (id=102)"
    assert by_kind["claim"]["author"] == "alice"
    assert "issuecomment-102" in by_kind["claim"]["url"]


# ── CLI: offline --input, human summary, JSON, clean errors ─────────────────────────────────────

def write_fixture(tmp_path: Path, payload) -> Path:
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_cli_offline_input_renders_readable_summary(tmp_path, capsys):
    fixture = write_fixture(tmp_path, {"issues": [
        issue(comments=[
            comment("sponsor", "/reward 120", cid=40),
            comment("alice", "/claim #6562", cid=41),
        ]),
        {
            "number": 6545,
            "title": "[Bounty] Other",
            "body": OPIRE_BANNER,
            "state": "open",
            "comments": [comment("bob", "/try", cid=42)],
        },
    ]})
    code = sb.main(["--input", str(fixture)])
    assert code == 0
    out = capsys.readouterr().out
    assert "#6562" in out
    assert "$120" in out
    assert "alice" in out
    assert "CLAIMED" in out
    assert "comment #1 (id=40)" in out
    assert "comment #2 (id=41)" in out
    assert "#6545" in out and "ATTEMPTED" in out
    assert "bob" in out


def test_cli_json_output_is_structured_and_offline(tmp_path, capsys):
    fixture = write_fixture(tmp_path, issue(comments=[
        comment("sponsor", "/reward 100", cid=50),
        comment("alice", "/claim #6562", cid=51),
    ]))
    assert sb.main(["--input", str(fixture), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["count"] == 1
    assert payload["ambiguous"] == 0
    result = payload["results"][0]
    assert result["issue"] == ISSUE
    assert result["rewards_usd"] == 100.0
    assert result["claimants"] == ["alice"]
    assert result["status"] == "claimed"
    assert result["evidence"][0]["source"] == "comment #1 (id=50)"


def test_cli_input_errors_are_clean_and_exit_1(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    code = sb.main(["--input", str(bad)])
    captured = capsys.readouterr()
    assert code == 1
    assert "[Error]" in captured.err
    assert "Traceback" not in captured.err
    assert captured.out == ""


def test_cli_rejects_combined_input_and_target(capsys):
    code = sb.main(["--input", "whatever.json", "6562"])
    captured = capsys.readouterr()
    assert code == 1
    assert "[Error]" in captured.err and "cannot be combined" in captured.err


def test_fixture_supports_wrapper_object_and_url_only_number(tmp_path):
    fixture = write_fixture(tmp_path, {
        "issue": {
            "html_url": f"https://github.com/Ikalus1988/MisakaNet/issues/{ISSUE}",
            "title": "[Bounty] URL only",
            "body": "",
            "state": "open",
        },
        "comments": [comment("sponsor", "/reward 75", cid=60)],
    })
    results = sb.screen_from_input(fixture, "Ikalus1988/MisakaNet")
    assert results[0]["issue"] == ISSUE
    assert results[0]["rewards_usd"] == 75.0


def test_parse_target_accepts_urls_numbers_and_repo_prefixed():
    assert sb.parse_target("https://github.com/Ikalus1988/MisakaNet/issues/6562") == (
        "Ikalus1988", "MisakaNet", 6562)
    assert sb.parse_target("6562", "foo/bar") == ("foo", "bar", 6562)
    assert sb.parse_target("#6562", "foo/bar") == ("foo", "bar", 6562)
    assert sb.parse_target("foo/bar#6562", "ignored/repo") == ("foo", "bar", 6562)
    with pytest.raises(sb.ScreenError):
        sb.parse_target("not an issue")


# ── source shape: read-only GET only, no write API ──────────────────────────────────────────────

def test_only_network_primitive_is_an_explicit_get():
    source = (REPO / "scripts" / "screen_bounties.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden_literals = {"POST", "PUT", "PATCH", "DELETE"}
    string_literals = {
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    }
    assert not (string_literals & forbidden_literals), (
        "screen_bounties.py must be read-only; found a write-method literal"
    )
    assert "subprocess" not in source and "gh api" not in source, (
        "the screening CLI should use urllib GET directly, not shell out to gh"
    )

    request_calls = []
    urlopen_calls = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "Request":
            request_calls.append(node)
        if isinstance(func, ast.Attribute) and func.attr == "urlopen":
            urlopen_calls.append(node)

    assert request_calls, "expected urllib.request.Request to be the request builder"
    for call in request_calls:
        methods = [kw.value.value for kw in call.keywords
                   if kw.arg == "method" and isinstance(kw.value, ast.Constant)]
        assert methods == ["GET"], f"Request must use method='GET', got {methods}"
    assert urlopen_calls, "expected at least one urlopen call"
    for call in urlopen_calls:
        assert "data" not in {kw.arg for kw in call.keywords}, "urlopen must never send a body"
        assert len(call.args) <= 1, "urlopen should receive only the Request object"


def test_no_write_api_markers_in_source_text():
    source = (REPO / "scripts" / "screen_bounties.py").read_text(encoding="utf-8")
    for marker in ("--method POST", "urlopen(req, data=", "Authorization: Bearer"):
        assert marker not in source
    # No GitHub write endpoints are constructed.
    assert ".post(" not in source.lower()
    assert "/_graphql" not in source
