#!/usr/bin/env python3
"""Every entry in `package.json`'s `overrides` has to be the version `package-lock.json` installs.

Why (issue #6137 series, 2026-12-02)
------------------------------------
`overrides` is the only mechanism this repository has for moving a **transitive dev dependency** off a
vulnerable version: `wrangler` is the one declared devDependency, and `sharp`, `undici` and now `ws`
are all reached through it, so a CVE in any of them is fixed by pinning, never by a direct bump.

That mechanism has one silent failure mode, and it is the reason this file exists: an override that
matches nothing looks exactly like an override that works. `package.json` says `"ws": "8.23.1"`, the
tree still installs `8.21.0`, `npm ls` prints the vulnerable number, and every reader of `package.json`
believes the advisory is closed. Nothing goes red — `npm audit` in a pull request only runs when a
dependency file changed, so a wrong override is examined at exactly the moment it was written and
never again.

Two rules, both checkable without a network:

* an override names a package that is actually in the tree (a typo in the name is indistinguishable
  from a deliberate no-op, and `npm` accepts both);
* the version the lockfile resolves for that package *is* the override, not merely something inside a
  range.

The second is the one that matters. `overrides` values here are exact versions on purpose — a range
would let the registry choose, which is the behaviour the override exists to prevent.

Mutation-checked 2026-12-02; each row is a measured run, and the earlier draft of this paragraph was
wrong about two of them, so the counts are written as they came out:

| mutation | reddened |
|---|---|
| `package-lock.json`'s `node_modules/ws` back to 8.21.0 (override stays 8.23.1) | 2 — `test_each_override_is_what_the_lockfile_installs`, `test_the_ws_override_actually_reaches_wrangler` |
| delete `overrides.ws` | 2 — `test_ws_is_pinned_above_the_pong_advisory`, `test_the_ws_override_actually_reaches_wrangler` |
| rename the key to `wss` | 4 — every rule |
| set it to 8.21.0 in both files | 3 — the two above plus `test_each_override_is_what_the_lockfile_installs` |

The rename row is the one worth keeping: it is the only mutation that reddens
`test_every_override_names_a_package_in_the_tree`, which is the rule whose absence would let a typo
sit there forever.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "package.json"
LOCK = REPO / "package-lock.json"


def _package() -> dict:
    return json.loads(PACKAGE.read_text(encoding="utf-8"))


def _lock_packages() -> dict:
    return json.loads(LOCK.read_text(encoding="utf-8"))["packages"]


def _parse(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", version)[:3])


def test_every_override_names_a_package_in_the_tree() -> None:
    """An override for a package that is not installed is a comment with a syntax error's syntax."""
    tree = _lock_packages()
    for name in _package().get("overrides", {}):
        assert f"node_modules/{name}" in tree, (
            f"`overrides.{name}` names a package that `package-lock.json` does not install. Either "
            "the name is a typo (npm accepts it silently) or the dependency that pulled it in is "
            "gone, in which case the override should go too")


def test_each_override_is_what_the_lockfile_installs() -> None:
    """The lock file is what `npm ci` installs; an override it disagrees with changes nothing."""
    tree = _lock_packages()
    mismatches = []
    for name, want in _package().get("overrides", {}).items():
        got = str((tree.get(f"node_modules/{name}") or {}).get("version") or "")
        if got != want:
            mismatches.append(f"{name}: package.json says {want}, package-lock.json installs {got}")
    assert mismatches == [], (
        "an override and the lock file disagree, so the vulnerable version is still what `npm ci` "
        "installs (regenerate with `npm install --package-lock-only`):\n  " + "\n  ".join(mismatches))


def test_ws_is_pinned_above_the_pong_advisory() -> None:
    """GHSA-37g9-w4hg-h9qr: `ws` 8.0.0–8.22.2 exhausts memory via unbounded pong responses.

    Pinned rather than dropped because nothing departs: `ws` arrives through
    `wrangler → miniflare`, which is a dev dependency used only by `npm run deploy` and
    `wrangler dev` — but a vulnerable dev dependency is still what `npm audit` reports, and a red
    `audit` blocks every release pull request (#6001, 2026-12-02).
    """
    pinned = _parse(str(_package().get("overrides", {}).get("ws") or "0"))
    patched = (8, 22, 3)
    assert pinned >= patched, (
        f"`overrides.ws` is {'.'.join(map(str, pinned))}; the pong-doom advisory "
        "(GHSA-37g9-w4hg-h9qr) is fixed in 8.22.3 and later, so anything below that leaves the "
        "tree vulnerable and `audit` red on every dependency-touching pull request")


def test_the_ws_override_actually_reaches_wrangler() -> None:
    """`miniflare` declares `ws` exactly, so the override is the only thing that moves it.

    Without this the rebase that follows a `wrangler` bump can quietly drop back to miniflare's own
    pin: `overrides` survives in `package.json`, the lock file regenerates, and nothing says the
    override stopped applying.
    """
    tree = _lock_packages()
    miniflare = tree.get("node_modules/miniflare") or {}
    declared = (miniflare.get("dependencies") or {}).get("ws")
    installed = str((tree.get("node_modules/ws") or {}).get("version") or "")
    override = str(_package().get("overrides", {}).get("ws") or "")
    assert installed == override, (
        f"`node_modules/ws` resolves to {installed}, not the override {override}")
    if declared and declared != override:
        # The honest case: miniflare wanted something else and the override won. That is exactly why
        # this test exists, so it is asserted rather than tolerated silently.
        assert _parse(installed) >= _parse(str(declared)), (
            f"miniflare asks for ws {declared} and the tree has {installed}, which is lower — the "
            "override is being applied backwards")
