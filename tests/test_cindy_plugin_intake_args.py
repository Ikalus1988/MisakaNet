#!/usr/bin/env python3
"""The Cindy plugin forwards only the intake fields it lists — so the list must be complete (#6266).

The defect this was written for was live in both shipped plugin packages: `.cindy-plugin/main.js`
carried

    const INTAKE_ARGS = ['kind','problem','error','what_tried','fix','verification',
                         'matched_lesson_id','contributor'];

and the hosted endpoint refuses a *lesson-shaped* submission without `trigger`:

    // workers/register-proxy-sw.js, the lesson-shape check
    if (lessonShaped) {
      const triggerText = String(args.trigger || "").trim();
      ...
      if (missing.length) return { submitted: false, error: "Not filed: ...", missing };

`pickArgs(args, INTAKE_ARGS)` is a **whitelist** — anything not in the array is dropped before the
request leaves the machine. So an agent that correctly supplied `trigger` still had it discarded, and
the endpoint answered `submitted: false, missing: ["trigger"]`. The confirmation card the user saw
did not show the missing field, because it renders from the same truncated list.

That is the shape worth pinning: a field filter on one side of a contract, and a validator on the
other side that nobody compared. `verification` was already present, so this was not "the list is
empty of lesson fields" — it was exactly one field of two, which is why review by eye missed it.

What this asserts, against the worker's own source (never a hardcoded list)
--------------------------------------------------------------------------
1. every field the lesson-shape check *requires* is in the plugin's whitelist;
2. every field in the plugin's whitelist is a real property of the tool's `inputSchema` — a typo in
   the list would silently drop a field, and the reverse direction is how that gets caught;
3. `.cindy-plugin-community/` — generated from the official source — carries the same list, because
   the community channel ships the same implementation.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))

WORKER = REPO / "workers" / "register-proxy-sw.js"
PLUGIN = REPO / ".cindy-plugin" / "main.js"
COMMUNITY = REPO / ".cindy-plugin-community" / "main.js"


def _js_string_array(text: str, name: str) -> list[str]:
    """Parse `const NAME = [ 'a', 'b' ]` out of a JS source, in order."""
    match = re.search(rf"const\s+{name}\s*=\s*\[(.*?)\]", text, re.S)
    assert match, (
        f"no `const {name} = [...]` in the source this gate reads — the reader stopped finding it, "
        "which is how a gate quietly stops gating")
    return re.findall(r"'([a-z_]+)'", match.group(1))


def _plugin_intake_args(path: Path) -> list[str]:
    return _js_string_array(path.read_text(encoding="utf-8"), "INTAKE_ARGS")


def _lesson_shape_required() -> set[str]:
    """The fields the worker demands when a submission reads as a lesson.

    Parsed from the guard itself rather than restated here: the source of truth is the `missing.push`
    calls inside the `if (lessonShaped)` branch. A field added to that branch must reach the plugin
    automatically, or this test cannot be about the contract it claims to be about.
    """
    text = WORKER.read_text(encoding="utf-8")
    start = text.index("if (lessonShaped) {")
    end = text.index("\n    }", start)
    branch = text[start:end]
    pushed = set(re.findall(r'missing\.push\("([a-z_]+)"\)', branch))
    assert pushed, (
        "the lesson-shape guard no longer pushes any `missing` field — either the guard was "
        "removed or its shape changed, and this gate is now reading nothing")
    return pushed


#: How each required *marker* is satisfied from a caller's point of view.
#:
#: `trigger` and `verification` are arguments, so the plugin must forward and advertise them.
#: `root_cause` is **not** an argument — the endpoint looks for a `## Root Cause` section inside
#: `problem`, or for the `root_cause_unknown: true` escape hatch. The hatch is the only part a
#: argument list can carry, and it was added 2026-12-06 (#6317) after this gate's first version.
#:
#: A marker with no entry here **fails the test** rather than being skipped: that is the whole point
#: of adding one to the guard, and the person who added it is the one who knows how a client is
#: supposed to satisfy it. (This exact case is why the mapping exists: `root_cause` arrived upstream
#: after `trigger` had been fixed, and the gate caught the new field on the rebase.)
MARKER_TO_ARGUMENT: dict[str, str] = {
    "trigger": "trigger",
    "verification": "verification",
    "root_cause": "root_cause_unknown",
}


# ── the contract ────────────────────────────────────────────────────────────────────────────────

def test_every_required_marker_has_a_way_to_be_satisfied():
    """A new requirement upstream must red this file, not silently widen the gap."""
    required = _lesson_shape_required()
    unmapped = sorted(required - set(MARKER_TO_ARGUMENT))
    assert not unmapped, (
        f"workers/register-proxy-sw.js now requires {unmapped} for a lesson-shaped submission, but "
        "MARKER_TO_ARGUMENT does not say which argument satisfies it. Decide that (an argument the "
        "client forwards, or a section inside `problem`) and record it here — do not guess.")


def test_the_mapping_covers_nothing_retired():
    """The other direction: a dropped requirement leaves a stale mapping nobody re-checks."""
    retired = sorted(set(MARKER_TO_ARGUMENT) - _lesson_shape_required())
    assert not retired, (
        f"{retired} is mapped here but the worker no longer requires it — remove the mapping")


def test_the_plugin_forwards_every_field_the_endpoint_requires():
    """The defect: `trigger` was required by the worker and dropped by the plugin."""
    required_args = {MARKER_TO_ARGUMENT[marker] for marker in _lesson_shape_required()}
    forwarded = set(_plugin_intake_args(PLUGIN))
    missing = sorted(required_args - forwarded)
    assert not missing, (
        f".cindy-plugin/main.js does not forward {missing}, but workers/register-proxy-sw.js "
        "refuses a lesson-shaped submission without it (`pickArgs` drops anything not listed). "
        "A user who supplies the field correctly would still get `submitted: false`."
    )


def test_no_forwarded_field_is_invented():
    """The other direction: a typo in the whitelist silently drops a real field."""
    from _worker_tools import hosted_definitions  # noqa: PLC0415 — parsed from the shipped worker

    properties = set(hosted_definitions()["misakanet_submit_intake"]["inputSchema"]["properties"])
    forwarded = set(_plugin_intake_args(PLUGIN))
    unknown = sorted(forwarded - properties)
    assert not unknown, (
        f".cindy-plugin/main.js lists {unknown}, which `misakanet_submit_intake`'s inputSchema does "
        f"not declare. Real properties are: {sorted(properties)}"
    )


def test_the_community_package_carries_the_same_list():
    """Community is generated from the official source; if it is not, the fix reached one channel."""
    assert COMMUNITY.is_file(), f"{COMMUNITY} is missing — the community channel ships this file"
    assert _plugin_intake_args(COMMUNITY) == _plugin_intake_args(PLUGIN), (
        "the two shipped packages disagree about which intake fields they forward. "
        "Rebuild the community variant: python3 scripts/build_cindy_plugin_community_variant.py"
    )


# ── the second half of the same defect: the schema the host shows the model ────────────────────

GHOST = REPO / ".cindy-plugin" / "ghost.json"
GHOST_COMMUNITY = REPO / ".cindy-plugin-community" / "ghost.json"


def _declared_intake_parameters(path: Path) -> set[str]:
    """The advertised `parameters.properties` for `misakanet_submit_intake` in a plugin manifest."""
    import json

    document = json.loads(path.read_text(encoding="utf-8"))
    entries = [t for t in document.get("tools", []) if t.get("name") == "misakanet_submit_intake"]
    assert entries, f"{path.name} no longer declares misakanet_submit_intake — this gate reads that"
    return set(entries[0].get("parameters", {}).get("properties", {}))


@pytest.mark.parametrize("manifest", [GHOST, GHOST_COMMUNITY],
                         ids=[".cindy-plugin", ".cindy-plugin-community"])
def test_the_manifest_advertises_every_required_field(manifest: Path):
    """#6025 named both halves: the whitelist *and* the advertised schema omitted `trigger`.

    A field the manifest does not advertise is one the host may prune before the plugin ever sees
    it, so fixing `INTAKE_ARGS` alone would still have left the documented call unmakeable.
    """
    required_args = {MARKER_TO_ARGUMENT[marker] for marker in _lesson_shape_required()}
    declared = _declared_intake_parameters(manifest)
    missing = sorted(required_args - declared)
    assert not missing, (
        f"{manifest.parent.name}/ghost.json does not advertise {missing}, which the endpoint "
        "requires for a lesson-shaped submission"
    )


def test_the_manifest_declares_nothing_the_plugin_drops():
    """The two lists are a contract too: advertising a field `pickArgs` discards invites a call
    that cannot be made, which is the same failure from the other side."""
    declared = _declared_intake_parameters(GHOST)
    forwarded = set(_plugin_intake_args(PLUGIN))
    # `user_confirmed` and `click_ticket` are the plugin's own confirmation protocol, not forwarded
    # intake content — they are consumed by main.js before the request leaves.
    protocol_only = {"user_confirmed", "click_ticket"}
    dropped = sorted(declared - forwarded - protocol_only)
    assert not dropped, (
        f".cindy-plugin/ghost.json advertises {dropped} but main.js's INTAKE_ARGS drops it — an "
        "agent told to supply a field that never leaves the machine"
    )


# ── non-vacuity: the reader must fail when the contract is broken ──────────────────────────────

def test_the_required_set_is_the_two_lesson_fields():
    """A guard that stopped pushing fields would make every assertion above trivially true."""
    required = _lesson_shape_required()
    assert "trigger" in required, (
        "`trigger` is no longer in the worker's lesson-shape guard, so the plugin does not have to "
        "forward it — revisit this file rather than deleting the assertion silently")
    assert "verification" in required


def test_the_whitelist_really_is_a_whitelist():
    """The premise: if `pickArgs` forwarded unknown keys, a missing entry would be harmless."""
    body = PLUGIN.read_text(encoding="utf-8")
    assert re.search(r"const\s+intakeArgs\s*=\s*pickArgs\(args,\s*INTAKE_ARGS\)", body), (
        "the submit path no longer filters through INTAKE_ARGS — if it now forwards raw args, the "
        "whitelist is advisory and this gate should be replaced by one that tests the real shape")


@pytest.mark.parametrize("marker", ["trigger", "verification", "root_cause"])
def test_dropping_a_required_field_would_be_caught(marker):
    """Positive control, executed rather than described: the shipped defect must fail here.

    Adding the marker to the required set and removing its argument from the whitelist must leave a
    non-empty gap — if it does not, the assertion above is vacuous for that field.
    """
    required = _lesson_shape_required()
    assert marker in required, f"{marker} is no longer required — re-baseline this test"
    argument = MARKER_TO_ARGUMENT[marker]
    forwarded = set(_plugin_intake_args(PLUGIN)) - {argument}
    assert {arg for arg in (MARKER_TO_ARGUMENT[m] for m in required)} - forwarded, (
        f"dropping {argument!r} would not be caught — the gate is vacuous for {marker!r}")


def test_an_unmapped_new_requirement_is_reported(monkeypatch):
    """The rebase that found this: `root_cause` landed upstream after `trigger` was fixed.

    Simulate the next one — the guard pushes a marker nobody has decided how to satisfy — and the
    **gate itself** must refuse to guess. Calling the real test function (not a copy of its logic)
    is what makes this a positive control rather than a second, weaker assertion.
    """
    extended = _lesson_shape_required() | {"some_new_field"}
    monkeypatch.setattr(sys.modules[__name__], "_lesson_shape_required", lambda: extended)
    with pytest.raises(AssertionError) as excinfo:
        test_every_required_marker_has_a_way_to_be_satisfied()
    assert "some_new_field" in str(excinfo.value), (
        "the gate failed, but not with the message that names the unmapped field")
