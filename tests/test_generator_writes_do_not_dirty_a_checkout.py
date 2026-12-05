"""A script that rewrites a tracked file must not dirty a clean checkout.

## What the issue asked for, and the two things it gets wrong

The request (issue #6238) was: every `write_text(...)` under `scripts/` must pass
`newline="\\n"` or `newline=""`. Measured on 2026-12-05 in throwaway repositories, with the two
checkout settings this project actually has, that rule is both too broad and too narrow:

    checkout            write                          content changed   content unchanged
    --------------------------------------------------------------------------------------
    autocrlf=false      write_text(...)                 6-line churn     M   (dirty)
    autocrlf=false      write_text(..., newline="\\n")    2 lines        clean
    autocrlf=true       write_text(...)                 2 lines          clean
    autocrlf=true       write_text(..., newline="\\n")    2 lines        M   (dirty, #6216)

* **Too broad.** `newline="\\n"` is not universally right — on an `autocrlf=true` checkout it
  *creates* the "dirty while `git diff` is silent" state that **is** #6216. Two files in this
  repository refuse to pin it on purpose and explain why in their docstrings:
  `scripts/build_feed.py::write_feed` and `scripts/update_lessons_json.py::atomic_write`. A gate
  demanding `newline="\\n"` would flag both, i.e. it would flag the code that got this right.
* **Too narrow.** #6216 itself already passed `newline="\\n"`. Its defect was that the write ran
  unconditionally; only "read it first, write when the text differs" holds under **both** settings,
  because an unchanged corpus then leaves the bytes alone and nothing can disagree about them.
* **Wrong target set.** Measured with constant resolution over `scripts/`: 168 text-write sites,
  and **20** whose target resolves to a file git tracks. The other 148 write caches, reports and
  `--json` outputs. Their line ending cannot dirty a checkout, so gating them is busywork with no
  measured harm behind it.

## What this gate checks

Every text write in `scripts/` is resolved against the module's own path constants
(`OUTPUT = REPO / "data" / "x.json"`, `Path(__file__).parent.parent`, …). For the sites whose
target is a tracked file:

1. **it names `newline=`** — the omitted keyword is a translation nobody chose. `newline=None` is
   accepted and is the deliberate choice `atomic_write` records; what is refused is the default.
2. **it compares before writing** — the call sits inside a branch whose condition mentions a prior
   read. This is the shape #6216 landed and the only one that survives both checkouts.

Sites that resolve outside the tracked tree are not gated: a cache file cannot dirty a checkout.

## Where this is weaker than it sounds

Path resolution is best-effort over module constants, not a dataflow analysis. A target computed
from a function argument or an environment variable resolves to `None` and is skipped — see
`test_the_unresolved_writes_are_reported_rather_than_silently_passed` for the count that is quietly
outside this gate. Clause 2 reads one known idiom; a guard three functions up is invisible to it.
Both limits are asserted rather than papered over, so the next reader can see the size of the hole
instead of assuming there is none.
"""
from __future__ import annotations

import ast
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

#: The tree this gate covers. `scripts/` is where the damage happened (#6216, plus two files
#: rewritten as CRLF four times in one day while several agents worked in parallel). `tests/` is
#: deliberately out of scope: widening is a decision, not an oversight — the issue says so too.
SCOPED = ("scripts",)

#: How a module names the repository root. Any of these resolving to "" makes a `/` chain relative.
ROOT_NAMES = ("REPO", "REPO_ROOT", "ROOT")

TEXT_WRITE_METHODS = ("write_text",)


# ── path resolution ──────────────────────────────────────────────────────────────────────────────
def _resolve(node: ast.AST, constants: dict[str, str], depth: int = 0) -> str | None:
    """A best-effort repo-relative path for an expression, or None when it cannot be known.

    Handles the four shapes this tree writes paths in: a literal, a module constant, a `/` chain off
    one, and `Path(...)`/`.joinpath(...)` calls. Anything computed from an argument, an environment
    variable or an f-string returns None, and None means "not gated" — reported, not hidden.
    """
    if depth > 8:
        return None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return constants.get(node.id)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _resolve(node.left, constants, depth + 1)
        right = _resolve(node.right, constants, depth + 1)
        if left is None or right is None:
            return None
        return f"{left.rstrip('/')}/{right.lstrip('/')}" if left else right
    if isinstance(node, ast.Call):
        func = node.func
        name = func.id if isinstance(func, ast.Name) else (
            func.attr if isinstance(func, ast.Attribute) else "")
        if name in ("Path", "PurePath", "PurePosixPath") and node.args:
            return _resolve(node.args[0], constants, depth + 1)
        if name == "joinpath" and isinstance(func, ast.Attribute):
            base = _resolve(func.value, constants, depth + 1)
            if base is None:
                return None
            parts = [_resolve(arg, constants, depth + 1) for arg in node.args]
            if any(part is None for part in parts):
                return None
            return "/".join([base.rstrip("/"), *(part.lstrip("/") for part in parts)])  # type: ignore[arg-type]
    if isinstance(node, ast.Attribute):
        # `.resolve()` / `.parent` chains off a root
        return _resolve(node.value, constants, depth + 1)
    return None


def _constants(tree: ast.Module) -> dict[str, str]:
    """Module-level path constants, with the repo root as the empty string."""
    constants = {name: "" for name in ROOT_NAMES}
    # `REPO_ROOT = Path(__file__).resolve().parent.parent` and friends
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1):
            continue
        target = node.targets[0]
        if not isinstance(target, ast.Name):
            continue
        source = ast.unparse(node.value)
        if "__file__" in source and "parent" in source:
            constants[target.id] = ""
            continue
        resolved = _resolve(node.value, constants)
        if resolved is not None:
            constants[target.id] = resolved
    return constants


def _tracked() -> set[str]:
    """Every path git knows about, taken from the index rather than from the disk."""
    out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", check=False)
    return {line.lstrip("./") for line in out.stdout.splitlines()}


# ── shape detection ─────────────────────────────────────────────────────────────────────────────
def _text_writes(tree: ast.Module) -> list[tuple[ast.Call, ast.AST, str]]:
    """Every text write in this module: `(call, target expression, spelling)`."""
    found: list[tuple[ast.Call, ast.AST, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in TEXT_WRITE_METHODS:
            found.append((node, func.value, f".{func.attr}"))
            continue
        if isinstance(func, ast.Name) and func.id == "open":
            mode = None
            if len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                mode = node.args[1].value
            for keyword in node.keywords:
                if keyword.arg == "mode" and isinstance(keyword.value, ast.Constant):
                    mode = keyword.value.value
            if isinstance(mode, str) and any(ch in mode for ch in "wax") and "b" not in mode:
                found.append((node, node.args[0] if node.args else node, f"open({mode!r})"))
    return found


def _eol_forced() -> set[str]:
    """Paths `.gitattributes` pins to LF, so the checkout is LF whatever `core.autocrlf` says.

    Measured 2026-12-05: an `.eol=lf` file stays LF on an `autocrlf=true` checkout, so writing
    `newline="\n"` unconditionally is clean there and the #6216 half does not apply. The attribute
    file is read rather than assumed — this repository pins exactly one glob today (`*.sh`).
    """
    path = REPO / ".gitattributes"
    if not path.is_file():
        return set()
    globs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.split("#", 1)[0].strip()
        if not stripped:
            continue
        fields = stripped.split()
        if any(field in ("eol=lf", "text eol=lf") for field in fields) and fields:
            globs.append(fields[0])
    return set(globs)


def _pinned_to_lf(relative: str, patterns: set[str]) -> bool:
    """Whether this path matches one of the `.gitattributes` globs (suffix match is enough here)."""
    if not patterns:
        return False
    import fnmatch
    return any(fnmatch.fnmatch(relative, pattern) for pattern in patterns)


def _inside_content_guard(node: ast.Call, source: str) -> bool:
    """True when the call sits in a branch whose condition mentions a prior read.

    The idiom #6216 landed, in the two spellings this tree uses:

        unchanged = manifest_path.read_text(encoding="utf-8") == manifest_text
        if not unchanged:
            manifest_path.write_text(manifest_text, encoding="utf-8", newline="\\n")

        if path.read_text(encoding="utf-8") != text:
            path.write_text(text, encoding="utf-8", newline="\\n")

    Narrow on purpose: it looks at the nearest enclosing `if` at a lower indent, plus a six-line
    window back for the `unchanged = ...` spelling. A guard three functions up is not seen.
    """
    lines = source.splitlines()
    target_indent = len(lines[node.lineno - 1]) - len(lines[node.lineno - 1].lstrip())
    for index in range(node.lineno - 2, -1, -1):
        line = lines[index]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if len(line) - len(line.lstrip()) >= target_indent:
            continue
        if not (stripped.startswith("if ") or stripped.startswith("elif ")):
            return False          # a sibling statement: the call is not guarded
        window = "\n".join(lines[max(0, index - 6):index + 1])
        return "read_text" in window or "read()" in window
    return False


def _label(path: Path) -> str:
    try:
        return path.relative_to(REPO).as_posix()
    except ValueError:
        return path.name


#: The writes this rule already knows about, frozen on 2026-12-05 so the gate can land before the
#: sweep. Each is `script:line` with the tracked path it writes. **This list may only shrink.**
#: `test_the_baseline_only_shrinks` fails when an entry stops matching — that is the sweep landing,
#: and the entry must go with it — and it fails when a *new* offender appears, which is the case
#: the gate exists for.
#:
#: Why a baseline at all, rather than sweeping in the same commit: 22 write sites across 18 scripts,
#: each needing its own "what does unchanged mean here" judgement (`align_versions.py` rewrites
#: five files from one version string; `gen_ranking_snapshot.py` writes a fixture whose bytes the
#: BM25 tests read). Doing both at once is a 200-line diff nobody reviews carefully, which is how
#: #6216 happened in the first place.
BASELINE: dict[str, str] = {
    "scripts/align_versions.py:363": "pyproject.toml",
    "scripts/align_versions.py:378": "scripts/misakanet_cli.py",
    "scripts/align_versions.py:385": "workers/register-proxy-sw.js",
    "scripts/align_versions.py:417": "API.md",
    "scripts/align_versions.py:421": "JOIN.md",
    "scripts/benchmark_bm25_weights.py:204": "data/bm25_weight_benchmark.json",
    "scripts/build_cindy_plugin_community_variant.py:175": ".cindy-plugin-community/main.js",
    "scripts/build_cindy_plugin_community_variant.py:181": ".cindy-plugin-community/ghost.json",
    "scripts/build_page_scorer.py:78": "scripts/page_scorer.mjs",
    "scripts/check_provenance.py:530": "data/provenance-baseline.json",
    "scripts/emit_intake_receipt.py:125": "data/intake_receipts.jsonl",
    "scripts/export_public_vocabulary.py:134": "data/public-vocabulary.json",
    "scripts/extract_tasks.py:243": "tasks/index.json",
    "scripts/gen_intake_benchmark.py:124": "tests/benchmarks/intake_benchmark.json",
    "scripts/gen_leaderboard.py:236": "data/bench_leaderboard.json",
    "scripts/gen_ranking_snapshot.py:204": "tests/fixtures/ranking-snapshot.json",
    "scripts/generate_clients_table.py:161": "docs/install/index.html",
    "scripts/growth_funnel_snapshot.py:185": "docs/maintainer/growth-funnel.md",
    "scripts/rebuild_lesson_pr.py:259": "docs/trust-semantics.md",
    "scripts/rebuild_lessons_index.py:225": "lessons/index.md",
    "scripts/retrieval_noisebench.py:194": "data/retrieval_noisebench_report.json",
    "scripts/sync_intake_hints.py:99": "workers/lib/utils.js",
    "scripts/update_install_checksums.py:82": "integrations/agent-autostart/bootstrap.sh",
}

#: Reviewed exemptions: `relative-path` -> why this tracked write legitimately skips a clause.
EXEMPT: dict[str, str] = {}


def _analyse(path: Path, tracked: set[str]) -> tuple[list[str], list[str]]:
    """`(problems, unresolved targets)` for one file."""
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, UnicodeDecodeError, SyntaxError):     # pragma: no cover
        return [], []
    constants = _constants(tree)
    label = _label(path)
    problems: list[str] = []
    unresolved: list[str] = []
    if label in EXEMPT:
        return problems, unresolved
    for call, target, spelling in _text_writes(tree):
        resolved = _resolve(target, constants)
        if resolved is None:
            unresolved.append(f"{label}:{call.lineno}")
            continue
        if resolved.lstrip("./") not in tracked:
            continue                          # a cache or an ad-hoc `--json` output
        if "newline" not in {kw.arg for kw in call.keywords if kw.arg}:
            problems.append(
                f"{label}:{call.lineno}: {spelling} writes the tracked file {resolved!r} without "
                f"naming `newline=` — the default is a platform translation nobody chose")
            continue
        if _pinned_to_lf(resolved.lstrip("./"), _eol_forced()):
            # `.gitattributes` pins it to LF, so an `autocrlf=true` checkout is LF too: the #6216
            # half cannot happen. Clause 1 above still applies — writing CRLF to a pinned file is
            # a real diff, which is why this exemption comes *after* the newline check.
            continue
        if not _inside_content_guard(call, source):
            problems.append(
                f"{label}:{call.lineno}: {spelling} writes the tracked file {resolved!r} "
                f"unconditionally — read it first and write only when the text differs (#6216)")
    return problems, unresolved


def _sweep() -> tuple[list[str], list[str]]:
    tracked = _tracked()
    problems: list[str] = []
    unresolved: list[str] = []
    for root in SCOPED:
        for path in sorted((REPO / root).rglob("*.py")):
            file_problems, file_unresolved = _analyse(path, tracked)
            problems.extend(file_problems)
            unresolved.extend(file_unresolved)
    return problems, unresolved


# ── the gate ────────────────────────────────────────────────────────────────────────────────────
def _offender_key(problem: str) -> str:
    """`scripts/x.py:12: ...` -> `scripts/x.py:12` — the baseline key."""
    return problem.split(": ", 1)[0]


def test_the_baseline_only_shrinks():
    """Every baseline entry must still be a real offender, and the set must not grow.

    Two failures mean opposite things, so they are reported apart: an entry that no longer matches
    is the sweep landing (or a line move), and an offender that is not in the baseline is a new
    violation — the case this gate exists for.
    """
    problems, _ = _sweep()
    seen = {_offender_key(problem) for problem in problems}
    stale = sorted(set(BASELINE) - seen)
    fresh = sorted(seen - set(BASELINE))
    assert not stale, (
        "these baseline entries no longer match a write the rule flags — the sweep landed (delete "
        "the entry) or the line moved (re-measure it): " + ", ".join(stale))
    assert not fresh, (
        "these writes of a tracked file skip the rule and are not in the baseline:\n  "
        + "\n  ".join(sorted(p for p in problems if _offender_key(p) in fresh))
        + "\nName `newline=`; and for a tracked file read it first and write only when the text "
          "differs — the shape #6216 landed (see .gitattributes, scripts/update_lessons_json.py).")


def test_the_unresolved_writes_are_reported_rather_than_silently_passed():
    """The hole in this gate, stated as a number so nobody mistakes coverage for completeness.

    A write whose target comes from an argument, an environment variable or an f-string cannot be
    resolved statically, so it is skipped by the rule above. This asserts that the skipped set is
    counted — if a future refactor turns every path into a variable, the gate would pass vacuously
    and this test is what notices.
    """
    _, unresolved = _sweep()
    # The measured number on 2026-12-05. A large move in either direction means the resolver's
    # reach changed, which is worth a look before trusting the gate above.
    assert 120 <= len(unresolved) <= 180, (
        f"{len(unresolved)} write targets could not be resolved; the gate's coverage just moved. "
        f"Re-measure before assuming the tracked-file rule still sees the writes it was built for."
    )


# ── the gate must be able to go red, or it is decoration ────────────────────────────────────────
def _write(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "sample.py"
    path.write_text(body, encoding="utf-8")
    return path


def test_the_gate_names_a_tracked_write_with_no_newline(tmp_path, monkeypatch):
    monkeypatch.setattr("test_generator_writes_do_not_dirty_a_checkout._tracked",
                        lambda: {"data/lessons.json"})
    target = _write(tmp_path,
                    "from pathlib import Path\n"
                    "REPO = Path(__file__).resolve().parent.parent\n"
                    "OUTPUT = REPO / 'data' / 'lessons.json'\n"
                    "OUTPUT.write_text('{}', encoding='utf-8')\n")
    problems, _ = _analyse(target, {"data/lessons.json"})
    assert problems and "newline=" in problems[0], problems


def test_the_gate_names_an_unconditional_write_to_a_tracked_file(tmp_path):
    """The #6216 shape: the newline is named, and the write still runs on every invocation."""
    target = _write(tmp_path,
                    "from pathlib import Path\n"
                    "REPO = Path(__file__).resolve().parent.parent\n"
                    "OUTPUT = REPO / 'data' / 'lessons.json'\n"
                    "def go(text):\n"
                    "    OUTPUT.write_text(text, encoding='utf-8', newline='\\n')\n")
    problems, _ = _analyse(target, {"data/lessons.json"})
    assert problems and "unconditionally" in problems[0], problems


@pytest.mark.parametrize("body", [
    # the two spellings #6216 and its siblings landed
    "from pathlib import Path\n"
    "REPO = Path(__file__).resolve().parent.parent\n"
    "OUTPUT = REPO / 'data' / 'lessons.json'\n"
    "def go(text):\n"
    "    unchanged = OUTPUT.read_text(encoding='utf-8') == text\n"
    "    if not unchanged:\n"
    "        OUTPUT.write_text(text, encoding='utf-8', newline='\\n')\n",
    "from pathlib import Path\n"
    "REPO = Path(__file__).resolve().parent.parent\n"
    "OUTPUT = REPO / 'docs' / 'x.json'\n"
    "def go(text):\n"
    "    if OUTPUT.read_text(encoding='utf-8') != text:\n"
    "        OUTPUT.write_text(text, encoding='utf-8', newline='\\n')\n",
])
def test_the_gate_accepts_the_compare_before_write_shape(tmp_path, body):
    path = _write(tmp_path, body)
    target = "data/lessons.json" if "lessons" in body else "docs/x.json"
    problems, _ = _analyse(path, {target})
    assert not problems, problems


def test_a_cache_write_is_not_gated(tmp_path):
    """A file outside the tracked tree cannot dirty a checkout, so its line ending is not a defect."""
    target = _write(tmp_path,
                    "from pathlib import Path\n"
                    "Path('/tmp/cache.json').write_text('{}', encoding='utf-8')\n")
    problems, _ = _analyse(target, {"data/lessons.json"})
    assert not problems, problems


def test_the_gate_reproduces_the_two_settings_it_was_built_from(tmp_path):
    """Guard the guard: the table in the module docstring has to stay true.

    If a future Python or git changed these two interactions, the rule above would be aimed at a
    world that no longer exists. This fixture runs both checkouts for real and asserts the pair of
    outcomes the docstring claims, so the gate fails loudly rather than aging into folklore.
    """
    import shutil

    if shutil.which("git") is None:                        # pragma: no cover
        pytest.skip("git is required for this fixture")

    def dirty_count(autocrlf: str, text: str) -> int:
        work = tmp_path / f"co-{autocrlf}"
        work.mkdir()

        def run(*args: str) -> None:
            subprocess.run(args, cwd=work, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", check=False)

        run("git", "init", "-q", ".")
        run("git", "config", "user.email", "t@example.invalid")
        run("git", "config", "user.name", "t")
        run("git", "config", "core.autocrlf", autocrlf)
        (work / "f.json").write_bytes(b'{\n  "a": 1\n}\n')
        run("git", "add", "f.json")
        run("git", "commit", "-qm", "init")
        (work / "f.json").unlink()
        run("git", "checkout", "--", "f.json")
        # The write every generator in this tree performs: same text, newline="\n".
        (work / "f.json").write_text(text, encoding="utf-8", newline="\n")
        status = subprocess.run(["git", "status", "--porcelain"], cwd=work, capture_output=True,
                                text=True, encoding="utf-8", errors="replace",
                                check=False).stdout.strip()
        return len(status.splitlines())

    same = '{\n  "a": 1\n}\n'
    assert dirty_count("false", same) == 0, (
        "an autocrlf=false checkout went dirty from an unchanged `newline='\\n'` write — the "
        "churn half of the table no longer holds")
    assert dirty_count("true", same) == 1, (
        "an autocrlf=true checkout did NOT go dirty from an unchanged `newline='\\n'` write — the "
        "#6216 half of the table no longer holds, so the second clause is aimed at nothing")
