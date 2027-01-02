"""Tests for the Lesson Quality Gate (issue #889).

Structural validation for new lesson contributions:
  - required frontmatter fields: title, domain, tags, status, evidence_level
  - minimum content length: 100 chars (excluding frontmatter)
  - no duplicate titles
  - domain in allowed list
  - tags from valid format (1-10 unique strings, min 2 chars)
"""
import json
import subprocess
import sys
from pathlib import Path, PureWindowsPath

import pytest

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import scripts.lesson_gate as lesson_gate  # noqa: E402
from scripts.lesson_gate import (  # noqa: E402
    allowed_domains,
    find_duplicate_intake_claim,
    find_duplicate_title,
    frontmatter_diagnostic,
    intake_claim,
    parse_frontmatter,
    validate_content_len,
    validate_evidence,
    validate_file,
    validate_lesson_text,
    validate_required,
    validate_sections,
    validate_status,
    validate_tags,
    validate_title,
)

LESSON_DIR = REPO / "lessons"


def make_lesson(tmp_path: Path, fm: dict, content: str, name: str = "lesson.md") -> Path:
    """Create a lesson file with JSON frontmatter."""
    path = tmp_path / name
    path.write_text(f"---\n{json.dumps(fm, ensure_ascii=False, indent=2)}\n---\n\n{content}", encoding="utf-8")
    return path


def valid_fm() -> dict:
    return {
        "title": "Valid Lesson Title For Gate Testing",
        "domain": "mcp",
        "tags": ["mcp", "debugging"],
        "status": "published",
        "evidence_level": "E1",
    }


def long_content() -> str:
    """A minimal body that clears every *new-lesson* rule (sections + 400 chars).

    Kept deliberately generic: tests that exercise one field shouldn't fail on
    structure. Use STUB_LESSON below when the structure is what's under test.
    """
    return (
        "## Problem\n\n"
        "A CI job that runs database migrations exits non-zero while the identical command\n"
        "succeeds on a developer machine, and the log stops at the exit code.\n\n"
        "## Root Cause\n\n"
        "The recorded migration revision and the migration directory disagreed, so the tool\n"
        "refused to pick a head. Nothing in the traceback names that state mismatch.\n\n"
        "## Solution\n\n"
        "Compare what the database believes with what the directory offers, then reconcile with\n"
        "a merge revision rather than editing an already-applied migration.\n\n"
        "## Verification\n\n"
        "Run the migration from a database restored from the previous release; it must finish\n"
        "without manual steps and report a single head afterwards.\n"
    )


# ── parse_frontmatter ────────────────────────────────────────────────
class TestParseFrontmatter:
    def test_valid_json_frontmatter(self, tmp_path):
        p = make_lesson(tmp_path, valid_fm(), long_content())
        fm, content = parse_frontmatter(p.read_text(encoding="utf-8"))
        assert fm["title"] == valid_fm()["title"]
        assert "## Root Cause" in content  # body kept, frontmatter stripped

    def test_missing_frontmatter(self, tmp_path):
        p = tmp_path / "no-fm.md"
        p.write_text("# Just content", encoding="utf-8")
        fm, content = parse_frontmatter(p.read_text(encoding="utf-8"))
        assert fm == {}
        assert content.startswith("# Just content")

    def test_invalid_json_frontmatter(self, tmp_path):
        p = tmp_path / "bad-fm.md"
        p.write_text("---\n{not valid json\n---\nbody", encoding="utf-8")
        fm, _ = parse_frontmatter(p.read_text(encoding="utf-8"))
        assert fm == {}


# ── validate_required ────────────────────────────────────────────────
class TestRequiredFields:
    @pytest.mark.parametrize("missing", ["title", "domain", "tags", "status", "evidence_level"])
    def test_missing_field_fails(self, tmp_path, missing):
        fm = valid_fm()
        del fm[missing]
        errors = validate_required(fm)
        assert any(missing in e for e in errors), errors

    def test_all_fields_present_passes(self):
        assert validate_required(valid_fm()) == []


# ── validate_title ───────────────────────────────────────────────────
class TestTitle:
    def test_short_title_fails(self):
        assert validate_title("abc")  # < 4 chars

    def test_long_title_fails(self):
        assert validate_title("t" * 121)

    def test_valid_title_passes(self):
        assert not validate_title("A Proper Lesson Title")


# ── validate_tags ───────────────────────────────────────────────────
class TestTags:
    def test_not_list_fails(self):
        assert validate_tags("mcp")

    def test_empty_list_fails(self):
        assert validate_tags([])

    def test_short_tag_fails(self):
        assert validate_tags(["a"])

    def test_duplicate_tags_fail(self):
        assert validate_tags(["mcp", "mcp"])

    def test_too_many_tags_fail(self):
        assert validate_tags([f"tag{i}" for i in range(11)])

    def test_valid_tags_pass(self):
        assert not validate_tags(["mcp", "debugging"])


# ── validate_status / validate_evidence ─────────────────────────────
class TestStatusAndEvidence:
    @pytest.mark.parametrize("bad", ["live", "PUBLISHED", "", 42])
    def test_invalid_status_fails(self, bad):
        assert validate_status(bad)

    def test_valid_status_passes(self):
        assert not validate_status("draft")

    @pytest.mark.parametrize("bad", ["E9", "", "high", 3])
    def test_invalid_evidence_fails(self, bad):
        assert validate_evidence(bad)

    def test_valid_evidence_passes(self):
        assert not validate_evidence("E0")


# ── content length ──────────────────────────────────────────────────
class TestContentLength:
    def test_short_content_fails(self):
        assert not validate_content_len("# Problem\n\nshort")

    def test_100_chars_passes(self):
        assert validate_content_len("# Problem\n\n" + ("x" * 89))  # 11 + 89 = 100

    def test_99_chars_fails(self):
        assert not validate_content_len("# Problem\n\n" + ("x" * 88))  # 11 + 88 = 99


# ── allowed_domains / duplicates ────────────────────────────────────
class TestRepoChecks:
    def test_allowed_domains_includes_docs_and_lessons(self):
        domains = allowed_domains(REPO)
        assert "mcp" in domains  # lessons/core uses mcp
        assert "network" in domains  # docs/domains has network.md

    @pytest.mark.live_corpus
    def test_duplicate_title_detected(self, tmp_path):
        p = make_lesson(tmp_path, valid_fm(), long_content())
        existing = "DCO Auto-Fix Workflow — /fix-dco Command Design & Implementation"
        assert find_duplicate_title(existing, REPO, exclude_file=p)

    def test_unique_title_not_detected(self, tmp_path):
        p = make_lesson(tmp_path, valid_fm(), long_content())
        unique = "zz_never_seen_title_for_gate_test_8842"
        assert not find_duplicate_title(unique, REPO, exclude_file=p)


# ── validate_file (integration) ─────────────────────────────────────
class TestValidateFile:
    def test_valid_lesson_passes(self, tmp_path):
        p = make_lesson(tmp_path, valid_fm(), long_content())
        errors = validate_file(p, REPO)
        assert errors == []

    def test_validate_lesson_text_matches_validate_file(self, tmp_path):
        """The extracted text entry point and the file wrapper agree on the verdict."""
        p = make_lesson(tmp_path, valid_fm(), long_content())
        text = p.read_text(encoding="utf-8")
        assert validate_lesson_text(p, text, REPO) == validate_file(p, REPO) == []

    def test_validate_lesson_text_reads_the_supplied_text_not_the_file(self, tmp_path):
        """A server candidate can be bytes that are not (yet) the file on disk."""
        p = make_lesson(tmp_path, valid_fm(), long_content())
        broken = "---\n{not valid json\n---\nshort"
        errors = validate_lesson_text(p, broken, REPO)
        assert any("title" in e or "missing required field" in e for e in errors), errors
        assert validate_file(p, REPO) == []

    def test_missing_fields_errors(self, tmp_path):
        fm = valid_fm()
        del fm["tags"]
        del fm["evidence_level"]
        p = make_lesson(tmp_path, fm, long_content())
        errors = validate_file(p, REPO)
        assert any("tags" in e for e in errors)
        assert any("evidence_level" in e for e in errors)

    def test_disallowed_domain_fails(self, tmp_path):
        fm = valid_fm()
        fm["domain"] = "not-a-real-domain-xyz"
        p = make_lesson(tmp_path, fm, long_content())
        errors = validate_file(p, REPO)
        assert any("domain" in e for e in errors)

    @pytest.mark.live_corpus
    def test_duplicate_title_fails(self, tmp_path):
        fm = valid_fm()
        fm["title"] = "DCO Auto-Fix Workflow — /fix-dco Command Design & Implementation"
        p = make_lesson(tmp_path, fm, long_content())
        errors = validate_file(p, REPO)
        assert any("duplicate" in e.lower() for e in errors)


class TestNewH1096Lesson:
    """The converted intake #7468 (Mitsubishi RV-2SDB CR1DA-700 H1091-H1096) lesson must pass the gate."""

    H1096_LESSON = REPO / "lessons" / "contrib" / "mitsubishi-rv-2sdb-cr1da-700-servo-errors-h1091-h1096.md"

    def test_h1096_lesson_exists(self):
        assert self.H1096_LESSON.is_file(), "the converted intake lesson file must exist"

    def test_h1096_lesson_passes_the_gate(self):
        errors = validate_file(self.H1096_LESSON, REPO)
        assert errors == [], errors

    def test_h1096_lesson_cites_intake_7468(self):
        from scripts.lesson_gate import intake_claim
        text = self.H1096_LESSON.read_text(encoding="utf-8")
        fm, _ = parse_frontmatter(text)
        assert intake_claim(fm) == {"7468"}, fm

    def test_h1096_lesson_has_required_structured_fields(self):
        text = self.H1096_LESSON.read_text(encoding="utf-8")
        fm, _ = parse_frontmatter(text)
        for field in ("summary_plain", "trigger", "verify"):
            assert field in fm, f"missing structured field {field!r}: {fm}"
        assert len(fm["summary_plain"]) <= 120, fm["summary_plain"]


# ── CLI ─────────────────────────────────────────────────────────────
class TestCli:
    def test_exit_zero_on_valid(self, tmp_path):
        p = make_lesson(tmp_path, valid_fm(), long_content())
        r = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "lesson_gate.py"), str(p)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert r.returncode == 0, r.stdout + r.stderr

    def test_exit_one_on_invalid(self, tmp_path):
        p = tmp_path / "bad.md"
        p.write_text("---\n{title: 'x'}\n---\nshort", encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "lesson_gate.py"), str(p)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert r.returncode == 1


# ── Near-duplicate & fake-verification detection (2026-08-30) ───────
def make_lesson_tree(tmp_path: Path, files: dict[str, tuple[dict, str]]) -> Path:
    """Create tmp_path/lessons/<sub>/<name>.md for each entry and return
    the tmp_path root so tests can pass `dirs=('contrib',)`."""
    root = tmp_path / "lessons"
    for name, (fm, content) in files.items():
        d = root / "contrib"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text(
            f"---\n{json.dumps(fm, ensure_ascii=False, indent=2)}\n---\n\n{content}",
            encoding="utf-8",
        )
    return tmp_path


class TestNearDuplicateDetection:
    def test_identical_body_reported(self, tmp_path):
        """Copy-pasted lesson body (same language) is flagged."""
        content = (
            "## Problem\n\npip install fails behind corporate proxy with "
            "ReadTimeoutError when the index is unreachable.\n\n"
            "## Solution\n\nUse a proxy-aware index and retry with backoff.\n\n"
            "## Verification\n\npip install succeeds on a clean venv.\n"
        )
        fm_b = valid_fm(); fm_b["title"] = "Different Title Same Body"
        root = make_lesson_tree(tmp_path, {
            "a.md": (valid_fm(), content),
            "b.md": (fm_b, content),
        })
        p = root / "lessons" / "contrib" / "a.md"
        errors = validate_file(p, root, dirs=("contrib",))
        assert any("near-duplicate" in e for e in errors)

    def test_translation_pair_not_reported(self, tmp_path):
        """Two files that explicitly declare different languages are skipped."""
        content = (
            "## Problem\n\npip install fails behind corporate proxy with "
            "ReadTimeoutError when the index is unreachable.\n\n"
            "## Solution\n\nUse a proxy-aware index and retry with backoff.\n\n"
            "## Verification\n\npip install succeeds on a clean venv.\n"
        )
        fm_en = valid_fm(); fm_en["language"] = "en"
        fm_zh = valid_fm(); fm_zh["language"] = "zh"; fm_zh["title"] = "中文标题"
        root = make_lesson_tree(tmp_path, {
            "a.md": (fm_en, content),
            "b.md": (fm_zh, content),
        })
        p = root / "lessons" / "contrib" / "a.md"
        errors = validate_file(p, root, dirs=("contrib",))
        assert not any("near-duplicate" in e for e in errors)

    def test_different_topics_not_reported(self, tmp_path):
        """Unrelated lessons must not be flagged."""
        fm_b = valid_fm(); fm_b["title"] = "Unrelated Feishu Topic"
        root = make_lesson_tree(tmp_path, {
            "a.md": (valid_fm(),
                     "## Problem\n\ndocker container crashes on startup\n\n"
                     "## Solution\n\ncheck logs\n"),
            "b.md": (fm_b,
                     "## Problem\n\nfeishu webhook not delivering\n\n"
                     "## Solution\n\nreconfigure\n"),
        })
        p = root / "lessons" / "contrib" / "a.md"
        errors = validate_file(p, root, dirs=("contrib",))
        assert not any("near-duplicate" in e for e in errors)


class TestFakeVerification:
    def test_placeholder_verification_flagged(self, tmp_path):
        """grep | wc -l placeholder is detected as a warning."""
        content = (
            "## Problem\n\nsomething breaks\n\n"
            "## Solution\n\nfix it\n\n"
            "## Verification\n\n```bash\ngrep -i feishu lessons/*.md | wc -l\n"
            "echo Feishu verified\n```\n"
        )
        p = make_lesson(tmp_path, valid_fm(), content)
        errors = validate_file(p, REPO)
        assert any("[warn]" in e and "placeholder" in e.lower() for e in errors)

    def test_real_verification_not_flagged(self, tmp_path):
        """A verification that actually tests the fix passes clean."""
        content = (
            "## Problem\n\nsomething breaks\n\n"
            "## Solution\n\nfix it\n\n"
            "## Verification\n\n```bash\npytest tests/test_fix.py -q && "
            "python -c 'import fix; assert fix.works()'\n```\n"
        )
        p = make_lesson(tmp_path, valid_fm(), content)
        errors = validate_file(p, REPO)
        assert not any("placeholder" in e.lower() for e in errors)


# ── Existing-file advisory mode + mirror dedupe (#1506) ─────────────
class TestExistingMode:
    def test_existing_mode_demotes_legacy_gaps_to_warnings(self, tmp_path):
        """A legacy file (missing evidence_level/tags, short body) fails the
        strict gate but only warns in --existing mode."""
        fm = valid_fm()
        del fm["evidence_level"]
        del fm["tags"]
        content = "tiny body"
        p = make_lesson(tmp_path, fm, content)
        strict = validate_file(p, REPO)
        assert any("evidence_level" in e for e in strict)
        assert any("tags" in e for e in strict)
        assert not all(e.startswith("[warn]") for e in strict)
        relaxed = validate_file(p, REPO, existing=True)
        assert relaxed, "findings still surface for review"
        assert all(e.startswith("[warn]") for e in relaxed)
        assert not [e for e in relaxed if "evidence_level" in e and not e.startswith("[warn]")]

    def test_cli_existing_mode_exits_zero(self, tmp_path):
        fm = valid_fm()
        del fm["evidence_level"]
        p = make_lesson(tmp_path, fm, long_content())
        r = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "lesson_gate.py"), "--existing", str(p)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert r.returncode == 0, r.stdout + r.stderr
        assert "legacy" in r.stdout or "WARN" in r.stdout

    def test_cli_strict_mode_still_exits_one(self, tmp_path):
        fm = valid_fm()
        del fm["evidence_level"]
        p = make_lesson(tmp_path, fm, long_content())
        r = subprocess.run(
            [sys.executable, str(REPO / "scripts" / "lesson_gate.py"), str(p)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        assert r.returncode == 1, r.stdout + r.stderr


class TestMirrorDuplicateTitles:
    DCO_TITLE = "DCO Auto-Fix Workflow — /fix-dco Command Design & Implementation"
    DCO_STEM = "dco-auto-fix-workflow"  # core/ + en/ mirror pair on main

    @pytest.mark.live_corpus
    def test_same_stem_mirror_not_duplicate(self):
        """core/dco-auto-fix-workflow.md vs en/dco-auto-fix-workflow.md is an
        i18n mirror pair (same stem) — canonical dedupe handles it."""
        core = REPO / "lessons" / "core" / f"{self.DCO_STEM}.md"
        assert core.exists()
        assert not find_duplicate_title(self.DCO_TITLE, REPO, exclude_file=core)

    @pytest.mark.live_corpus
    def test_different_stem_same_title_cross_dir_still_duplicate(self):
        """A NEW lesson with the DCO title but a different stem must still be
        flagged as a duplicate even if it lives in a different subdir."""
        other = REPO / "lessons" / "contrib" / "zzz-unrelated-stem-gate-test.md"
        assert find_duplicate_title(self.DCO_TITLE, REPO, exclude_file=other)

# ── Required sections + minimum body (2026-09-13, PR #1656) ──────────
# A file that stopped after "## Problem" passed the old gate (100-char floor
# only) and reached review as a lesson. New lessons now need the four corpus
# sections and a 400-char body; pre-existing files stay advisory.

STUB_LESSON = """## Problem

在 CI 流水线里运行 Python 数据库迁移命令时触发 subprocess.CalledProcessError 异常，
本地同样命令成功，日志里只有一句非零退出码，没有更具体的失败位置，需要人工排查到底
是环境差异还是迁移脚本本身的问题，这一行只是为了把正文撑过一百字符的下限。
"""


def test_stub_lesson_is_rejected_and_names_what_is_missing(tmp_path):
    p = make_lesson(tmp_path, valid_fm(), STUB_LESSON)
    errors = validate_file(p, REPO)
    joined = " ".join(errors)
    assert "missing required section(s)" in joined, errors
    for label in ("Root Cause", "Solution", "Verification"):
        assert label in joined, errors
    assert any("too short" in e for e in errors), errors


def test_complete_lesson_passes_the_strict_rules(tmp_path):
    p = make_lesson(tmp_path, valid_fm(), long_content())
    errors = validate_file(p, REPO)
    assert not [e for e in errors if "missing required section" in e], errors
    assert not [e for e in errors if "too short" in e], errors


def test_legacy_file_gets_a_warning_not_a_failure(tmp_path):
    """Pre-existing files are touched by metadata PRs; legacy gaps are advisory."""
    p = make_lesson(tmp_path, valid_fm(), STUB_LESSON)
    issues = validate_file(p, REPO, existing=True)
    hard = [e for e in issues if not e.startswith("[warn]")]
    assert not hard, hard
    assert any(e.startswith("[warn]") and "section" in e for e in issues), issues


def test_section_aliases_cover_chinese_headings():
    """Half the corpus writes 问题/根因/修复/验证 — aliases must match those."""
    zh = "## 问题\n\n## 根因\n\n## 修复\n\n## 验证\n"
    assert validate_sections(zh) == []
    assert validate_sections("## Problem\n\n## Notes\n") == ["Root Cause", "Solution", "Verification"]


# ── an unparseable block must not read as "no block" (2026-09-26) ────────────────────────────────

BROKEN_YAML_LESSON = '''---
title: "Chrome headless PDF supervision on macOS"
domain: "automation"
tags:
  - "chrome"
status: "published"
evidence_level: "E2"
fixes: [#2255, #2259]
---

## Problem

body

## Root Cause

r

## Solution

s

## Verification

v
'''


def test_a_broken_frontmatter_block_says_so_instead_of_naming_its_fields(tmp_path):
    """`fixes: [#2255, #2259]` is invalid YAML (`#` starts a comment) — the fields are all there.

    Measured on PR #2293, a bounty submission: the gate reported
    `missing required field: title` for a file whose third line is `title: ...`, because
    `parse_frontmatter` swallows the loader error and returns `{}`. That is the same shape as "no
    frontmatter at all", and only one of the two is fixed by editing fields. The contributor's only
    signal sent them to correct values that were already correct.
    """
    text = BROKEN_YAML_LESSON
    assert parse_frontmatter(text)[0] == {}, "the premise: this block does not load"
    diagnostic = frontmatter_diagnostic(text)
    assert diagnostic and "not valid YAML" in diagnostic, diagnostic
    # And the gate prints it *before* the field list, so it is the first thing read.
    p = tmp_path / "broken.md"
    p.write_text(text, encoding="utf-8")
    issues = validate_file(p, REPO)
    assert issues[0] == diagnostic, issues
    assert any("missing required field: title" in e for e in issues), (
        "the downstream field errors must still be reported — the diagnostic explains them"
    )


def test_quoting_the_value_removes_the_diagnostic(tmp_path):
    """The control: the same file with `fixes: ["#2255"]` parses, so the diagnostic is not a blanket
    "your frontmatter is odd" warning that fires on every lesson."""
    fixed = BROKEN_YAML_LESSON.replace('fixes: [#2255, #2259]', 'fixes: ["#2255", "#2259"]')
    assert frontmatter_diagnostic(fixed) is None
    assert frontmatter_diagnostic("---\ntitle: x\n---\nbody") is None, "a normal block stays quiet"
    assert frontmatter_diagnostic("# no frontmatter at all") is None, (
        "an absent block is not a parse error — the field errors are the right report for it"
    )


def test_the_no_lesson_annotation_says_the_check_verified_nothing():
    """The workflow's green tick must not read as certification of a deliverable.

    `lesson-gate.yml` runs on every PR so it can be a required check, and after Stage 4 / S4-3
    reports success when no `lessons/**/*.md` matches (#1920) while the retired Git quality gate's
    annotation explains that the Git `lessons/` PR flow is closed and candidates go through D1
    (`misakanet_submit_intake`; the old Bearer-only write tool is retired). Nothing can make the job fail there without
    breaking the required-check property, so what has to be true is that the run *says* what it did
    and did not verify, in the annotation a reviewer sees.
    """
    text = (REPO / ".github" / "workflows" / "lesson-gate.yml").read_text(encoding="utf-8")
    assert "::warning title=Lesson Quality Gate verified nothing::" in text, (
        "the no-lesson branch no longer annotates the run"
    )
    assert "legacy Git lessons/ quality gate is retired" in text, (
        "the annotation no longer states that the Git lessons/ quality gate is retired"
    )
    assert "submit_intake" in text and "misakanet_write_lesson" not in text, (
        "the annotation must point contributors at the anonymous D1 review entry point and not advertise the retired tool"
    )
    assert "still reports success on purpose" in text, (
        "the reason the job cannot simply fail (a required check must report) must stay written down"
    )


# ── One intake, one lesson (2026-10-17) ───────────────────────────────────────────────────────
#
# The failure this rule prevents, stated as the artifact: two lesson pull requests on unrelated
# topics (`#3344` "intake pipeline truncation", `#3345` "DSH plugin registration seats"), both
# citing intake `#2760` — which is a **question**, not a missing-lesson report. `scripts/
# intake_receipt.py` decides "this intake was converted into a lesson" by reading each lesson's
# `provenance.issue`, so with two lessons the receipt is ambiguous: it can point the reporter at a
# lesson that does not answer them, and it can report a question as `converted`.
#
# A rule about two files cannot be enforced by looking at one of them, so these tests build a
# two-lesson tree every time. The last one replays the rule against the **committed pre-fix bytes**
# of a duplicate that really is in the corpus, by commit and never by branch.

#: The `main` tip this change was cut from (2026-10-17), and the commit the two duplicate-claim
#: lessons below are read from. A commit cannot move, so the fixture cannot start agreeing with a
#: fixed corpus — which is exactly how a red proof expires when it names a branch instead
#: (`tests/test_dsh_plugin_panel_localization.py` records that failure, and `#3352` fixed it).
PRE_FIX_SHA = "9133f6ba625130dcde83b25fa0ff733e97296c74"
#: Where the fixture commit can be fetched from when a shallow clone does not carry it.
PRE_FIX_REMOTES = ("origin", "upstream", "https://github.com/Ikalus1988/MisakaNet.git")
#: Two lessons that both claim intake #1553 (`provenance.issue: "#1553"`), measured in the corpus
#: at `PRE_FIX_SHA`. The intake came from `tests/intake_receipt_cases/1553-two-lessons-one-intake.json`,
#: whose own note reads "one intake can end in several lessons" — the reading this rule replaces.
PRE_FIX_DUPLICATE_PAIR = (
    "lessons/contrib/alembic-upgrade-failure.md",
    "lessons/contrib/alembic-upgrade-head-failed.md",
)


def _pre_fix_lesson(rel_path: str) -> str:
    """The committed bytes of `rel_path` at `PRE_FIX_SHA`, fetching the commit when it is absent.

    A shallow or single-branch clone may simply not *have* the object, and "the object is absent"
    is a different fact from "the bytes changed". Only the first is allowed to skip, it must say
    so, and it must say how to make the fixture run — a red fixture that skips silently is the
    version nobody notices (`tests/test_dsh_plugin_panel_localization.py` established the pattern).
    """
    showed = subprocess.run(["git", "show", f"{PRE_FIX_SHA}:{rel_path}"],
                            cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    if showed.returncode == 0:
        return showed.stdout

    tried = []
    for remote in PRE_FIX_REMOTES:
        fetched = subprocess.run(["git", "fetch", "--quiet", "--depth=1", remote, PRE_FIX_SHA],
                                 cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        tried.append(f"{remote} {'ok' if fetched.returncode == 0 else fetched.stderr.strip()[-80:]}")
        if fetched.returncode != 0:
            continue
        showed = subprocess.run(["git", "show", f"{PRE_FIX_SHA}:{rel_path}"],
                                cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if showed.returncode == 0:
            return showed.stdout
    pytest.skip(
        "the pre-fix fixture did not run: this clone does not carry " + PRE_FIX_SHA[:12]
        + " and it could not be fetched (tried " + "; ".join(tried) + "). "
        "Run `git fetch --depth=1 <remote> " + PRE_FIX_SHA + "` (or use a full clone) to replay the "
        "red proof; the checks above it ran and are the reason this is a skip rather than a failure.")


class TestIntakeClaimParsing:
    """Which intakes a `provenance.issue` value names. The shapes are the ones in the corpus."""

    @pytest.mark.parametrize("value,expected", [
        ("#1553", {"1553"}),
        ("1553", {"1553"}),
        (1553, {"1553"}),                       # unquoted YAML int
        ("#01553", {"1553"}),                   # zero-padded
        ("#2465 + #2804", {"2465", "2804"}),    # the shape one lesson in the corpus writes
        ("intake #1472 + #1473", {"1472", "1473"}),
        ("intake-1130", {"1130"}),
    ])
    def test_shapes_that_are_claims(self, value, expected):
        assert intake_claim({"provenance": {"issue": value}}) == expected

    @pytest.mark.parametrize("value", ["", "n/a", "2026-10-17 correction", "#", "-", None, True])
    def test_values_that_are_not_claims(self, value):
        """A date inside the field must not become an intake: the failure mode is a false *block*."""
        assert intake_claim({"provenance": {"issue": value}}) == set()

    def test_source_and_related_are_not_claims(self):
        """`source:` is free text and `provenance.related` means "also about".

        Reading either here would block the metadata batches that touch those lines (#1506's
        `--existing` mode exists for exactly them), and neither is the field the receipt contract
        treats as the conversion.
        """
        assert intake_claim({"source": "intake #1553 — a narrative"}) == set()
        assert intake_claim({"provenance": {"source": "intake #1553",
                                           "related": "#1553"}}) == set()


class TestOneIntakeOneLesson:
    def _tree(self, tmp_path: Path, first_fm: dict, second_fm: dict, content: str = None):
        root = make_lesson_tree(tmp_path, {
            "a.md": (first_fm, content or long_content()),
            "b.md": (second_fm, content or long_content()),
        })
        return root, root / "lessons" / "contrib" / "a.md"

    def test_two_lessons_claiming_one_intake_fail(self, tmp_path):
        fm_a = dict(valid_fm(), provenance={"issue": "#1553"})
        fm_b = dict(valid_fm(), title="A different lesson on a different topic",
                    provenance={"issue": "#1553"})
        root, a = self._tree(tmp_path, fm_a, fm_b)
        errors = validate_file(a, root, dirs=("contrib",))
        claim_errors = [e for e in errors if "#1553" in e]
        assert claim_errors, errors
        # The message has to name the other file: a rule that says "already claimed" without
        # saying by what leaves the contributor to search 400 lessons for the collision.
        assert "lessons/contrib/b.md" in claim_errors[0], claim_errors[0]

    def test_a_unique_claim_passes(self, tmp_path):
        fm_a = dict(valid_fm(), provenance={"issue": "#9001"})
        fm_b = dict(valid_fm(), title="A different lesson on a different topic",
                    provenance={"issue": "#9002"})
        root, a = self._tree(tmp_path, fm_a, fm_b)
        assert [e for e in validate_file(a, root, dirs=("contrib",)) if "intake #" in e] == []

    def test_a_translation_mirror_is_not_a_second_conversion(self, tmp_path):
        """One lesson, two languages, one intake: the shared stem is the corpus's identity rule.

        Without this exemption every translated lesson is reported as a second claim on its own
        intake, which would make translating a lesson impossible.
        """
        fm_en = dict(valid_fm(), provenance={"issue": "#1553"})
        fm_zh = dict(valid_fm(), title="另一篇完全不同的课程", provenance={"issue": "#1553"})
        root = make_lesson_tree(tmp_path, {"same-stem.md": (fm_en, long_content())})
        # The mirror shares the stem, in another directory.
        other = root / "lessons" / "core"
        other.mkdir(parents=True)
        (other / "same-stem.md").write_text(
            f"---\n{json.dumps(fm_zh, ensure_ascii=False, indent=2)}\n---\n\n{long_content()}",
            encoding="utf-8")
        a = root / "lessons" / "contrib" / "same-stem.md"
        assert [e for e in validate_file(a, root, dirs=("contrib", "core")) if "intake #" in e] == []

    def test_an_existing_file_is_advisory_not_blocking(self, tmp_path):
        """#1506's principle, applied to this rule: legacy debt is not a new PR's debt.

        Two lessons already claiming one intake must not block a metadata batch that touches one
        of them, or the repository becomes less fixable with every batch.
        """
        fm_a = dict(valid_fm(), provenance={"issue": "#1553"})
        fm_b = dict(valid_fm(), title="A different lesson on a different topic",
                    provenance={"issue": "#1553"})
        root, a = self._tree(tmp_path, fm_a, fm_b)
        issues = validate_file(a, root, dirs=("contrib",), existing=True)
        assert any(e.startswith("[warn]") and "#1553" in e for e in issues), issues
        assert not [e for e in issues if not e.startswith("[warn]") and "#1553" in e], issues

    def test_the_gate_can_go_red(self, tmp_path):
        """A gate nobody has seen fail is a gate nobody can trust: replay it on the real bytes.

        The two files are the corpus's own duplicate — `#1553` was converted into two lessons, and
        `tests/intake_receipt_cases/1553-two-lessons-one-intake.json` records that as intended.
        This rule reverses that reading, so the fixture is the evidence that the rule actually
        fires on the shape it was written for rather than only on a synthetic pair.
        """
        fixtures = []
        for rel in PRE_FIX_DUPLICATE_PAIR:
            text = _pre_fix_lesson(rel)
            fixtures.append(text)
            # Sanity: these bytes really are the pre-fix ones, or the replay proves nothing.
            fm, _ = parse_frontmatter(text)
            assert "1553" in intake_claim(fm), (
                f"{rel} at {PRE_FIX_SHA[:12]} no longer claims #1553; the red proof has expired "
                f"and the frozen commit must be replaced by one that still shows the duplicate")

        root = tmp_path
        for rel, text in zip(PRE_FIX_DUPLICATE_PAIR, fixtures):
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")

        first = root / PRE_FIX_DUPLICATE_PAIR[0]
        errors = validate_file(first, root)
        assert any("#1553" in e for e in errors), (
            "the pre-fix corpus pair claiming one intake was accepted: " + repr(errors))

    @pytest.mark.live_corpus
    def test_the_rule_can_go_red_on_the_committed_corpus(self):
        """The corpus itself carries the duplicates the rule is about, read through the function.

        Not a repo-wide assertion (three pairs predate the rule and are advisory): this pins that
        `find_duplicate_intake_claim` finds a duplicate in the *committed* corpus, so a future
        refactor that quietly stops matching `provenance.issue` fails here rather than passing
        every synthetic test above.
        """
        assert find_duplicate_intake_claim("1553", REPO) == sorted(PRE_FIX_DUPLICATE_PAIR)


# ── the message is a path a contributor reads: POSIX on every platform ───────────────────────
#
# `test (windows-latest, 3.11)` / `3.12` caught this on the first push of the rule above: the
# duplicate-claim message named `lessons\contrib\b.md`. The rule was right and the *rendering* was
# wrong — `str(Path)` is the native separator, while every other path in this repository (the
# `lessons/...` citations, the docs, git's output, the `git mv` commands `validate_location`
# prints) is forward-slash. This test exists because the Windows leg is the only place the
# difference shows, and a red proof that can only run there is a red proof nobody replays locally.

CLAIMING_LESSON_WINDOWS = """---
{
  "title": "a lesson that claims intake 1553",
  "domain": "devops",
  "tags": ["alembic"],
  "status": "published",
  "evidence_level": "E3",
  "provenance": {"issue": "#1553"}
}
---

## Problem

## Root Cause

## Solution

## Verification
"""


class _WindowsShapedLesson(PureWindowsPath):
    """A path object whose `as_posix()` differs from `str()`, like a real `WindowsPath`.

    Deliberately **not** `pathlib.WindowsPath`: that class cannot be instantiated off Windows
    (`NotImplementedError`), which is exactly the problem — the Windows rendering has to be
    reproducible on a Linux/macOS developer machine, or the only thing enforcing it is a CI leg
    nobody can run locally. `PureWindowsPath` renders `C:\\repo\\lessons\\b.md` from `str()` and
    `C:/repo/lessons/b.md` from `as_posix()`, which is the whole difference under test.

    The two shims are the only methods `find_duplicate_intake_claim` needs beyond `PurePath`:
    `resolve()` (identity — the paths are already absolute) and `read_text()` (the frontmatter
    the claim is read from).
    """

    def resolve(self):
        return self

    def read_text(self, encoding=None, errors=None):  # noqa: ARG002 — signature mirrors Path
        return CLAIMING_LESSON_WINDOWS


def test_the_duplicate_message_renders_posix_paths_on_every_platform(monkeypatch):
    """The gate message a Windows contributor reads must name `lessons/contrib/x.md`.

    Written as an *injection* rather than as an assertion about the local filesystem: the test
    hands `find_duplicate_intake_claim` Windows-shaped paths (through the iterable it walks, which
    is a module-level function precisely so this is possible without refactoring the rule) and
    checks what comes back. That makes the fix bind locally instead of only on
    `test (windows-latest, *)` — the same reason `tests/test_lesson_source_contract.py` says its
    own separator check "can and cannot" do this, except here the injection is available.

    Reverting the production line to `str(other.relative_to(repo))` fails the equality below, on
    every platform, with the Windows rendering — which is the point.
    """
    repo = PureWindowsPath("C:/repo")
    a = _WindowsShapedLesson("C:/repo/lessons/contrib/a.md")
    b = _WindowsShapedLesson("C:/repo/lessons/contrib/b.md")

    # Premise: this fixture really models Windows, or the assertion below proves nothing.
    assert "\\" in str(b.relative_to(repo)), "the fixture no longer renders a Windows separator"
    assert b.relative_to(repo).as_posix() == "lessons/contrib/b.md"

    monkeypatch.setattr(lesson_gate, "_iter_active_lessons",
                        lambda repo=None: iter([a, b]))  # noqa: ARG005 — mirrors the real signature

    found = find_duplicate_intake_claim("1553", repo)
    assert found == ["lessons/contrib/a.md", "lessons/contrib/b.md"], found
    assert not any("\\" in path for path in found), found


def test_one_lesson_may_convert_several_intakes():
    """`provenance.issues: [...]` — the plural spelling, and the reason it exists.

    A contributor's single run produces several failures that share one root cause (measured
    2026-11-19: a 28-item cluster came down to a handful of mechanisms). Until this was read, a list
    was **silently ignored** — the gate accepted it, receipts never fired, and the intakes stayed open
    looking unconverted.
    """
    from scripts.lesson_gate import intake_claim

    assert intake_claim({"provenance": {"issues": ["#111", "#222"]}}) == {"111", "222"}
    assert intake_claim({"provenance": {"issue": "#111", "issues": [222]}}) == {"111", "222"}
    assert intake_claim({"provenance": {"issue": "#111, #222"}}) == {"111", "222"}
    assert intake_claim({"provenance": {}}) == set()
    assert intake_claim({"provenance": {"issues": []}}) == set()
