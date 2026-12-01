r"""`scripts/check_lesson_quality.py` runs on every lesson a contributor commits, and nothing saw it fail.

It is the **local** gate (`.pre-commit-config.yaml`, `files: ^lessons/.*\.md$`) sitting alongside the
CI gate `scripts/lesson_gate.py`, and it is named in no test at all. A gate whose verdicts have never
been exercised is a gate nobody knows the shape of — this session found three defects in it by simply
driving it:

1. **One JSON+YAML mix was counted as two errors** — `check_frontmatter` and `check_frontmatter_mix`
   both reported it, so the total claimed two problems where the author has one to fix.
2. **A missing PyYAML dependency was blamed on the lesson** — `except Exception:` around the import
   turned "the checker cannot judge this" into `Cannot parse frontmatter as JSON or YAML`, sending the
   author to edit a frontmatter that is fine. Same misattribution this repository already gates
   against elsewhere (`test_frontmatter_pyyaml_guard`).
3. **Everything after `argv[1]` was silently dropped**, and a mistyped path produced a
   `FileNotFoundError` traceback instead of a verdict.

What is pinned here is the part that *decides*: each check is driven both ways, on lessons written into
`tmp_path`, so a green run means these rules were exercised rather than merely present.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))

import check_lesson_quality as q  # noqa: E402  (after sys.path, and deliberately the real module)

SCRIPT = REPO / "scripts" / "check_lesson_quality.py"

FRONTMATTER = {
    "title": "A lesson that is long enough",
    "domain": "devops",
    "status": "published",
}


def _body(words: int = 400, *, verification: bool = True, language: str = "") -> str:
    # `check_content` skips lines starting with `{`, `}` or `---`, so prose lines are plain words.
    prose = "\n\n".join("word " * 20 for _ in range(max(1, words // 20)))
    parts = ["## Problem", "", prose, "", "## Root Cause", "", prose]
    if verification:
        parts += ["", "## Verification", "", "```bash", "echo ok", "```", "", "expected output: ok"]
    text = "\n".join(parts) + "\n"
    if language:
        text = f"<!-- language: {language} -->\n" + text
    return text


def _lesson(tmp_path: Path, name: str = "a-lesson.md", *,
            frontmatter: dict | None = None, frontmatter_raw: str | None = None,
            body: str | None = None) -> Path:
    if frontmatter_raw is None:
        frontmatter_raw = json.dumps(FRONTMATTER if frontmatter is None else frontmatter,
                                     ensure_ascii=False)
    text = f"---\n{frontmatter_raw}\n---\n\n{_body() if body is None else body}"
    path = tmp_path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def _run(*args: str) -> subprocess.CompletedProcess:
    # The child prints verdicts in Chinese; without this its cp936 stdout would be decoded as UTF-8
    # here and every message would arrive as mojibake (the class #6003 fixed on the other side).
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env=env)


# ── the clean case ───────────────────────────────────────────────────────────────────────────────
def test_a_clean_lesson_produces_no_errors(tmp_path):
    lesson = _lesson(tmp_path)
    assert q.check_filename(lesson) == []
    assert q.check_frontmatter(lesson) == []
    assert q.check_frontmatter_mix(lesson) == []
    assert q.check_verification(lesson) == []
    assert q.check_content_length(lesson) == []
    assert q.check_content(lesson) == []


# ── per-check verdicts, both directions ──────────────────────────────────────────────────────────
def test_a_chinese_filename_is_reported(tmp_path):
    assert any("FILENAME_CN" in e for e in q.check_filename(tmp_path / "课程.md"))


def test_a_banned_project_prefix_is_reported(tmp_path):
    found = q.check_filename(tmp_path / "hermes-something.md")
    assert any("FILENAME_PREFIX" in e and "hermes-" in e for e in found)


def test_a_name_that_is_not_kebab_case_is_reported(tmp_path):
    assert any("FILENAME_FORMAT" in e for e in q.check_filename(tmp_path / "Not_Kebab.md"))


def test_a_missing_frontmatter_block_is_reported(tmp_path):
    path = tmp_path / "bare.md"
    path.write_bytes(b"## Problem\n\nno frontmatter here\n")
    assert any("FRONTMATTER_MISSING" in e for e in q.check_frontmatter(path))


def test_a_missing_required_field_is_reported(tmp_path):
    fm = {"title": "x", "domain": "devops"}  # no `status`
    found = q.check_frontmatter(_lesson(tmp_path, frontmatter=fm))
    assert any("FRONTMATTER_REQUIRED" in e and "status" in e for e in found)


def test_a_chinese_title_is_an_error_by_default(tmp_path):
    fm = dict(FRONTMATTER, title="中文标题")
    assert any("FRONTMATTER_CN" in e for e in q.check_frontmatter(_lesson(tmp_path, frontmatter=fm)))


def test_a_chinese_title_is_accepted_when_the_lesson_declares_zh(tmp_path):
    """The documented escape hatch: `language: zh` means a Chinese title is the point."""
    fm = dict(FRONTMATTER, title="中文标题", language="zh")
    assert q.check_frontmatter(_lesson(tmp_path, frontmatter=fm)) == []


def test_a_chinese_body_is_only_a_warning(tmp_path):
    body = "\n\n".join("这是一个中文的段落用来测试正文语言检测" for _ in range(8))
    found = q.check_content(_lesson(tmp_path, body=body))
    assert found and all(e.startswith("CONTENT_CN_WARN") for e in found), found


def test_a_hardcoded_home_path_is_reported(tmp_path):
    found = q.check_content(_lesson(tmp_path, body=_body() + "\nsee /mnt/c/Users/someone/project\n"))
    assert any("CONTENT_BANNED" in e and "user path" in e for e in found)


def test_a_specific_username_is_reported(tmp_path):
    found = q.check_content(_lesson(tmp_path, body=_body() + "\nthanks zsxh1990\n"))
    assert any("CONTENT_BANNED" in e and "zsxh1990" in e for e in found)


def test_a_thin_lesson_is_an_error(tmp_path):
    assert any("CONTENT_SHORT" in e for e in q.check_content_length(_lesson(tmp_path, body="thin\n")))


def test_a_short_but_not_thin_lesson_is_only_a_warning(tmp_path):
    found = q.check_content_length(_lesson(tmp_path, body="word " * 200))
    assert found and all(e.startswith("CONTENT_WARN") for e in found), found


def test_a_missing_verification_section_is_a_warning(tmp_path):
    """`main()` files this as a warning, which is why the prefix matters and is pinned."""
    found = q.check_verification(_lesson(tmp_path, body=_body(verification=False)))
    assert found and all(e.startswith("VERIFICATION_MISSING") for e in found), found


def test_a_verification_section_without_a_command_is_an_error(tmp_path):
    body = "## Problem\n\n" + "word " * 200 + "\n\n## Verification\n\nexpected: it works\n"
    assert any("VERIFICATION_NO_COMMAND" in e for e in q.check_verification(_lesson(tmp_path, body=body)))


def test_a_verification_section_without_expected_output_is_an_error(tmp_path):
    body = "## Problem\n\n" + "word " * 200 + "\n\n## Verification\n\n```bash\necho ok\n```\n"
    assert any("VERIFICATION_NO_OUTPUT" in e for e in q.check_verification(_lesson(tmp_path, body=body)))


def test_a_lesson_in_both_contrib_and_root_is_one_warning(tmp_path, monkeypatch):
    monkeypatch.setattr(q, "LESSONS", tmp_path)
    monkeypatch.setattr(q, "CONTRIB", tmp_path / "contrib")
    (tmp_path / "dup.md").write_bytes(b"x")
    in_contrib = _lesson(tmp_path / "contrib", name="dup.md")
    found = q.check_duplicates(in_contrib)
    assert len(found) == 1 and found[0].startswith("DUPLICATE"), found


# ── the three defects this session fixed ────────────────────────────────────────────────────────
def test_one_json_yaml_mix_is_counted_once(tmp_path):
    """Two checks reporting one problem made the summary claim two things to fix."""
    mixed = _lesson(tmp_path, name="mixed.md",
                    frontmatter_raw='{"title": "t", "domain": "devops", "status": "published"}\n'
                                    'tags: [a]')
    reported = [e for e in q.check_frontmatter(mixed) + q.check_frontmatter_mix(mixed)
                if "FRONTMATTER_MIX" in e]
    assert len(reported) == 1, reported


def test_the_cli_counts_one_json_yaml_mix_as_one_verdict(tmp_path):
    """One problem, one line — and since 2026-11-30 a **warning**, because CI tolerates it."""
    mixed = _lesson(tmp_path, name="mixed.md",
                    frontmatter_raw='{"title": "t", "domain": "devops", "status": "published"}\n'
                                    'tags: [a]')
    proc = _run(str(mixed))
    assert proc.stdout.count("FRONTMATTER_MIX") == 1, proc.stdout
    assert "[WARN]" in proc.stdout and "[ERROR]" not in proc.stdout, proc.stdout
    assert proc.returncode == 0, "a format nit must not block a commit"


def test_a_missing_dependency_says_it_cannot_judge_rather_than_blaming_the_lesson(tmp_path, monkeypatch):
    lesson = _lesson(tmp_path, frontmatter_raw="title: yaml only\ndomain: devops\nstatus: published")
    monkeypatch.setitem(sys.modules, "yaml", None)  # every `import yaml` now raises ImportError
    found = q.check_frontmatter(lesson)
    assert any("FRONTMATTER_YAML_UNAVAILABLE" in e for e in found), found
    assert not any("Cannot parse" in e for e in found), found


def test_a_missing_file_is_a_verdict_not_a_traceback(tmp_path):
    proc = _run(str(tmp_path / "nope.md"))
    assert proc.returncode == 1
    assert "FILE_NOT_FOUND" in proc.stdout, proc.stdout + proc.stderr
    assert "Traceback" not in proc.stderr, proc.stderr


def test_every_argument_is_checked(tmp_path):
    thin = _lesson(tmp_path, name="thin.md", body="thin\n")
    proc = _run(str(thin), str(tmp_path / "nope.md"))
    assert "CONTENT_SHORT" in proc.stdout and "FILE_NOT_FOUND" in proc.stdout, proc.stdout


# ── the hook that calls it ───────────────────────────────────────────────────────────────────────
def test_the_pre_commit_hook_still_points_at_this_script():
    """Renaming the script silently disarms the local gate; the hook is the only caller."""
    config = (REPO / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    assert "scripts/check_lesson_quality.py" in config
    assert "check-lesson-quality" in config


def _hook(hook_id: str) -> dict:
    import yaml

    config = yaml.safe_load((REPO / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    for repo in config["repos"]:
        for hook in repo.get("hooks", []):
            if hook["id"] == hook_id:
                return hook
    raise AssertionError(f"{hook_id} is no longer configured")


def test_the_hook_judges_the_files_the_commit_stages():
    """A hook that sweeps the whole corpus is red before anyone touches it.

    Measured on `main`: of 1,241 tracked lessons, **902 carry a verdict this gate calls an error** —
    325 of them Chinese-named lessons under `contrib/`, which the CI gate accepts because
    `lesson_gate.py` has no naming rule at all. With `pass_filenames: false` the script got no
    arguments and swept all of them on every lesson commit, so the hook was red for reasons the
    contributor had not caused and could not fix, which is how a hook becomes `--no-verify`.
    """
    assert _hook("check-lesson-quality")["pass_filenames"] is True


def test_the_hook_still_has_a_filename_to_judge():
    """Per-file checking is only safe because the hook still only fires on lessons."""
    hook = _hook("check-lesson-quality")
    assert hook["files"] == r"^lessons/.*\.md$", hook["files"]


# ── which verdicts block a commit, and which only print (2026-11-30, #6028) ──────────────────────
def test_a_style_only_lesson_does_not_block_a_commit(tmp_path):
    """The whole point: 902 of 1,241 published lessons looked like failures to a hook that must not."""
    thin = _lesson(tmp_path, name="thin.md", body="thin\n")           # CONTENT_SHORT
    proc = _run(str(thin))
    assert proc.returncode == 0, proc.stdout
    assert "CONTENT_SHORT" in proc.stdout and "[WARN]" in proc.stdout, proc.stdout


def test_a_foreign_object_blocks_a_commit(tmp_path):
    """A real home path in a lesson cannot be taken back once it is pushed."""
    lesson = _lesson(tmp_path, name="leaky.md",
                     body=_body() + "\nsee /mnt/c/Users/someone/project\n")
    proc = _run(str(lesson))
    assert proc.returncode == 1, proc.stdout
    assert "CONTENT_BANNED" in proc.stdout and "[ERROR]" in proc.stdout, proc.stdout


def test_a_lesson_with_no_required_field_blocks_a_commit(tmp_path):
    """No `status` means the index and the page cannot be built — that is data, not style."""
    lesson = _lesson(tmp_path, name="nofield.md", frontmatter={"title": "x", "domain": "devops"})
    proc = _run(str(lesson))
    assert proc.returncode == 1 and "FRONTMATTER_REQUIRED" in proc.stdout, proc.stdout


def test_the_severity_table_is_the_only_place_that_decides():
    """Five separate `startswith(...)` checks used to decide this, and drifted apart."""
    errors = {code for code in q.ERROR_CODES}
    assert {"CONTENT_BANNED", "FILENAME_PREFIX", "FRONTMATTER_REQUIRED"} <= errors
    for style in ("FILENAME_CN", "FILENAME_FORMAT", "FRONTMATTER_CN", "FRONTMATTER_MIX",
                  "VERIFICATION_NO_COMMAND", "VERIFICATION_NO_OUTPUT", "CONTENT_SHORT",
                  "CONTENT_WARN", "CONTENT_CN_WARN", "DUPLICATE", "VERIFICATION_MISSING"):
        assert style not in errors, f"{style} is a style verdict and must not block a commit"
        assert not q.is_error(f"{style}: anything")


def test_meta_files_are_not_judged_as_lesson_names(tmp_path):
    """`README.md` / `TEMPLATE.md` are docs by convention; the kebab rule was never meant for them."""
    for name in ("README.md", "TEMPLATE.md", "LESSON_QUALITY_SCORING.md"):
        assert q.check_filename(tmp_path / name) == [], name
    # …and a lesson that merely looks capitalised is still judged
    assert any("FILENAME_FORMAT" in e for e in q.check_filename(tmp_path / "SomeLesson.md"))
