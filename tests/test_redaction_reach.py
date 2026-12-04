#!/usr/bin/env python3
"""Which documentation shapes the `url_credential` rule *reaches*.

`tests/test_redaction_sync.py` keeps the copies spelled the same. This file asks a different
question: after redaction, can a lesson still teach the safe way to write a placeholder?

It cannot, and the reason is a conflict in the rule itself rather than a defect in one version of it:

  * every copy matches an **angle-bracketed** userinfo as well as a real one, so
    `https://<account>:<pat>@host` is rewritten into `://[REDACTED:url_credential]@` — the very
    shape the lesson tells readers to avoid. A lesson that recommends the angle brackets is
    rewritten into its own counter-example.
  * the self-check such a lesson naturally writes, `https://[^<\\s"]+:[^<\\s"]+@`, excludes `<`
    **by construction**, so it never matches the recommended form and always passes. And it is
    worse than "misses the angle brackets": in a POSIX ERE bracket expression a backslash is a
    **literal character**, not an escape, so `[^<\\s"]` is a four-character class
    `{<, \\, s, "}`. The check therefore also drops every userinfo containing an `s` or a
    backslash — `username:TOKEN@`, `ghp_secret` — and what it can still find is only
    "userinfo made of none of those four". Measured with GNU grep 3.0 (2026-12-04):

        printf '%s\n' 'https://alice:ghp_secret@h/x' 'https://username:TOKEN@host' \\
          'https://<account>:<pat>@h/x' 'https://bob:pw@h/x' 'https://bob\\:pw@h/x' \\
          | grep -nE 'https://[^<\\s"]+:[^<\\s"]+@'        # only the bob:pw line

Measured 2026-12-03 on `lessons/contrib/gitguardian-placeholder-url-credential-safe-form.md`: the
quote of GitGuardian's own pattern (`https?://[^:]+:[^@]+@`) matches **all** of its examples,
including `[REDACTED:url_credential]` — the placeholder carries a colon, so `[^:]+` eats
`[REDACTED` and `[^@]+` eats `url_credential]`. The file's ❌ and ✅ examples are the same thing to
the scanner, and differ only to the file's own grep.

Scope note: `.cindy-plugin-community/` is generated from `.cindy-plugin/` by
`scripts/build_cindy_plugin_community_variant.py`, so only the source copy is read here.
"""
import functools
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

REPO = Path(__file__).resolve().parent.parent
PATTERN_FILE = REPO / "workers" / "lib" / "redact-patterns.json"
WORKER_FILE = REPO / "workers" / "register-proxy-sw.js"
PLUGIN_FILE = REPO / ".cindy-plugin" / "main.js"

REDACTED = "://[REDACTED:url_credential]@"

# The three shapes a lesson can use to talk about a URL credential.
REAL_FORM = "git push https://alice:ghp_secret@github.com/owner/repo.git"
BARE_FORM = "git push https://username:TOKEN@host"
SAFE_FORM = "git push https://<account>:<pat>@github.com/owner/repo.git"

# An inline copy in the worker is a regex literal followed by the replacement it produces.
INLINE_RE = re.compile(r"""/([^\n]*?)/g,\s*["']://\[REDACTED:url_credential\]@["']""")


def _url_credential_copies() -> dict[str, str]:
    """Every place the rule is spelled: the JSON SSOT, the worker's two inline copies, the plugin.

    Cached: each parametrized case reads the same three files.
    """
    return dict(_url_credential_copies_cached())


@functools.lru_cache(maxsize=1)
def _url_credential_copies_cached() -> tuple[tuple[str, str], ...]:
    from_json = next(
        p["pattern"]
        for p in json.loads(PATTERN_FILE.read_text(encoding="utf-8"))
        if p["id"] == "url_credential"
    )

    worker_source = WORKER_FILE.read_text(encoding="utf-8")
    inline = INLINE_RE.findall(worker_source)
    assert len(inline) == 2, (
        "expected the rule in both worker copies (/api/intake and redactIntake); "
        f"found {len(inline)} — update the extraction, not the count"
    )

    plugin_source = PLUGIN_FILE.read_text(encoding="utf-8")
    plugin = INLINE_RE.search(plugin_source)
    if plugin is None:
        # The plugin writes the pattern as a quoted string inside the rule object, so the file
        # carries JS string escaping (`\\s`, two characters) where the regex wants `\s`. This is
        # the same shape the file documents above `SECRET_RULES`: a single `\s` in a normal string
        # silently degrades to the letter `s` (`new RegExp()` does not complain and the caller has
        # a try/catch, so the rule dies quietly) — the 1.5.38 rejection on 2026-12-03 was 30 such
        # escapes. Unescape before compiling, or Python sees `[^:@/\s]` as "exclude s" too.
        plugin_match = re.search(
            r"id:\s*'url_credential'[\s\S]{0,1200}?pattern:\s*'([^']+)'", plugin_source
        )
        assert plugin_match, "the plugin's url_credential rule moved; update this extraction"
        plugin_pattern = plugin_match.group(1).replace("\\\\", "\\")
    else:
        plugin_pattern = plugin.group(1)

    return (
        ("json", from_json),
        ("api_intake", inline[0]),
        ("redact_intake", inline[1]),
        ("cindy_plugin", plugin_pattern),
    )


COPIES = sorted(_url_credential_copies())


@pytest.mark.parametrize("copy_name", COPIES)
def test_the_recommended_placeholder_is_rewritten_into_the_shape_it_warns_about(copy_name):
    """A lesson cannot recommend `<account>:<pat>@` and survive its own corpus."""
    compiled = re.compile(_url_credential_copies()[copy_name])
    out = compiled.sub(REDACTED, SAFE_FORM)
    assert out != SAFE_FORM, (
        f"{copy_name}: the angle-bracket form was left alone. If this ever becomes true the "
        "lesson's recommendation is safe again — rewrite that lesson, keep this test."
    )
    assert out == "git push https://[REDACTED:url_credential]@github.com/owner/repo.git", (
        f"{copy_name}: the recommended placeholder was rewritten into something other than the "
        f"shape the lesson forbids: {out!r}"
    )


@pytest.mark.parametrize("copy_name", COPIES)
def test_a_real_credential_and_the_recommended_placeholder_redact_to_the_same_string(copy_name):
    """After redaction the two are indistinguishable, so the lesson's contrast is not observable."""
    compiled = re.compile(_url_credential_copies()[copy_name])
    assert compiled.sub(REDACTED, REAL_FORM) == compiled.sub(REDACTED, SAFE_FORM), (
        f"{copy_name}: the real credential and the angle-bracket placeholder no longer collapse "
        "to the same output — a reader can tell them apart again, which contradicts the measured "
        "behaviour this file pins"
    )


@pytest.mark.parametrize("copy_name", COPIES)
def test_redaction_is_a_fixed_point(copy_name):
    """A second pass must not mangle what the first pass produced.

    It happens to hold because the placeholder's own `[REDACTED:url_credential]@` also matches the
    rule and is replaced by an identical string. Pin it: a future rule that rewrites the
    placeholder differently would make the corpus depend on how many times a text was fetched.
    """
    compiled = re.compile(_url_credential_copies()[copy_name])
    once = compiled.sub(REDACTED, BARE_FORM)
    assert compiled.sub(REDACTED, once) == once, (
        f"{copy_name}: redaction is not idempotent: {once!r} -> "
        f"{compiled.sub(REDACTED, once)!r}"
    )


def test_the_grep_the_lesson_recommends_is_blind_to_the_shape_it_targets():
    """The recommended self-check cannot see a real credential, let alone the angle brackets.

    Two readings of the same pattern, and they are not the same test:

    * Python `re` takes `\\s` in a bracket expression as "whitespace", so the class is
      `{<, "}` — the check matches a real credential and merely misses the recommended form.
    * GNU grep has no escapes inside a bracket expression, so `[^<\\s"]` is the four characters
      `{<, \\, s, "}` — the check then also drops `username:TOKEN@host` and `ghp_secret`.

    Only the second reading is the command a lesson actually tells readers to run, and under it
    the check is blind to the shape it exists to find. Pinned in Python rather than by invoking
    grep, so it also holds on a runner without it; the measurement is in the module docstring.

    This test's first version had the same degradation one level up: it read the pattern with
    Python semantics and "verified" a check that no shell would agree with. Both readings are
    asserted here so that mistake cannot come back as a green test.
    """
    python_reading = re.compile(r'https://[^<\s"]+:[^<\s"]+@')
    grep_reading = re.compile(r'https://[^<\\s"]+:[^<\\s"]+@')

    # Why the check looked like a check: in Python the pattern does catch a real credential.
    assert python_reading.search(REAL_FORM), "Python reading must still see a real credential"
    assert python_reading.search(BARE_FORM), "Python reading must still see the bare placeholder"

    # What the lesson actually pastes into a shell catches none of them.
    assert not grep_reading.search(REAL_FORM), (
        "GNU grep now sees a real credential through this pattern. That contradicts the module "
        "docstring's measurement — re-measure before relaxing this"
    )
    assert not grep_reading.search(BARE_FORM), (
        "GNU grep now sees the bare placeholder; re-measure the bracket-class reading"
    )
    assert not grep_reading.search(SAFE_FORM), "the recommended form must stay invisible to it"

    # A control, so "matches nothing" is not what is being pinned: a form with no `<`, `\\` or `s`
    # is found. The blindness is the class, not a broken pattern.
    control = "git push https://bob:pw@github.com/owner/repo.git"
    assert grep_reading.search(control), (
        "the grep reading must find a credential that contains none of <, backslash or s; "
        "otherwise this test would pass for the wrong reason"
    )

    # The backslash case is what proves the class has four members rather than three: Python allows
    # it, the shell rejects it, so the two readings disagree on a real credential as well.
    with_backslash = "git push https://bob\\:pw@github.com/owner/repo.git"
    assert python_reading.search(with_backslash), (
        "Python treats a backslash as an ordinary character inside the class"
    )
    assert not grep_reading.search(with_backslash), (
        "GNU grep must reject a userinfo containing a backslash — if it stops doing so, the class "
        "is not the four characters the docstring measured"
    )


def test_the_pattern_the_lesson_quotes_matches_every_example_it_gives():
    """GitGuardian's reported pattern does not spare the angle brackets *or* the placeholder.

    Quoted in the lesson's Error block as `Pattern: https?://[^:]+:[^@]+@`. Kept here because the
    lesson's ✅ line and its `[REDACTED:...]` lines are both matched by it, which is the whole
    reason "use angle brackets" and "we already redacted it" cannot be claimed from that pattern.
    """
    scanner = re.compile(r"https?://[^:]+:[^@]+@")
    redacted = re.compile(_url_credential_copies()["json"]).sub(REDACTED, REAL_FORM)

    for label, text in (
        ("real credential", REAL_FORM),
        ("bare placeholder", BARE_FORM),
        ("angle-bracket placeholder", SAFE_FORM),
        ("the redactor's own output", redacted),
    ):
        assert scanner.search(text), (
            f"the scanner pattern no longer matches the {label}: {text!r}. If the redactor's "
            "output stops matching, redaction now removes the scanner noise and this file's "
            "premise changed — re-measure, do not delete silently."
        )
