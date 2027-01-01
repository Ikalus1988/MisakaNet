"""Voice hooks tests — validates voice field in MCP responses and hook scripts.

Tests:
- MCP server responses include voice field for all tools
- Hook scripts (sh, ps1, bat) exist and have correct paths and handlers
- Voice file mapping is correct
- Windows voice hooks run and handle edge cases gracefully
"""

import json
import os
import re
import stat
import subprocess
from pathlib import Path

from posix_shell import require_posix_shell

# Per-spawn budget for a shell or PowerShell process, in seconds.
#
# It was 15, and on 2026-09-22 and again on 2026-09-23 a `test (windows-latest, *)` leg failed with
# `subprocess.TimeoutExpired: … powershell … timed out after 15 seconds` while the other 1910 tests
# in the same run passed. A cold GitHub Windows runner starting PowerShell six times in a loop can
# exceed that on one spawn — these assertions are about behaviour (exit code, stdout), never about
# latency, so the tight budget bought nothing and cost a red leg with no information in it.
# Raised to 45: a genuine hang still fails, it just takes longer to say so. Rule: a red check
# must mean something.
VOICE_HOOK_TIMEOUT = 45

REPO_ROOT = Path(__file__).resolve().parent.parent
VOICE_DIR = REPO_ROOT / "docs" / "assets" / "voice"
HOOK_SCRIPT_SH = REPO_ROOT / "scripts" / "misakanet_voice_hook.sh"
HOOK_SCRIPT_PS1 = REPO_ROOT / "scripts" / "misakanet_voice_hook.ps1"
HOOK_SCRIPT_BAT = REPO_ROOT / "scripts" / "misakanet_voice_hook.bat"
HANDLERS_DIR = REPO_ROOT / "misakanet" / "server" / "handlers"
SEARCH_HANDLER = HANDLERS_DIR / "search.py"
GET_LESSON_HANDLER = HANDLERS_DIR / "get_lesson.py"
SUBMIT_HANDLER = HANDLERS_DIR / "submit.py"

EXPECTED_VOICE_FILES = [
    "connect-success.mp3",
    "pair-success.mp3",
    "lesson-found.mp3",
    "failure-warning.mp3",
]


class TestHookScript:
    """Hook scripts must exist, be well-formed, and handle all voice types."""

    def test_all_hooks_exist(self):
        assert HOOK_SCRIPT_SH.is_file(), f"Missing: {HOOK_SCRIPT_SH}"
        assert HOOK_SCRIPT_PS1.is_file(), f"Missing: {HOOK_SCRIPT_PS1}"
        assert HOOK_SCRIPT_BAT.is_file(), f"Missing: {HOOK_SCRIPT_BAT}"

    def test_hook_executable_on_posix(self):
        if os.name != "nt":
            mode = HOOK_SCRIPT_SH.stat().st_mode
            assert mode & stat.S_IXUSR, "Bash hook script not executable"

    def test_hooks_have_voice_dir(self):
        for script in [HOOK_SCRIPT_SH, HOOK_SCRIPT_PS1, HOOK_SCRIPT_BAT]:
            content = script.read_text(encoding="utf-8", errors="ignore")
            assert (
                "docs/assets/voice" in content
                or "docs\\assets\\voice" in content
                or "VOICE_DIR" in content
            ), f"Script {script.name} missing docs/assets/voice path"

    def test_hooks_handle_all_voice_types(self):
        for script in [HOOK_SCRIPT_SH, HOOK_SCRIPT_PS1, HOOK_SCRIPT_BAT]:
            content = script.read_text(encoding="utf-8", errors="ignore")
            for voice in ["connect-success", "pair-success", "lesson-found", "failure-warning"]:
                assert voice in content, f"{script.name} missing case for: {voice}"

    def test_hooks_support_non_playback_verification(self):
        """Every platform can verify its mapping without requiring audio hardware."""
        for script in [HOOK_SCRIPT_SH, HOOK_SCRIPT_PS1, HOOK_SCRIPT_BAT]:
            content = script.read_text(encoding="utf-8", errors="ignore")
            assert "MISAKANET_VOICE_DRY_RUN" in content
            assert "MISAKANET_VOICE" in content

    def test_windows_hook_does_not_echo_untrusted_input_into_cmd(self):
        """The batch hook must never interpolate tool output into a cmd.exe line."""
        content = HOOK_SCRIPT_BAT.read_text(encoding="utf-8", errors="ignore")
        assert not re.search(r"echo\s+!INPUT!", content, re.IGNORECASE), (
            "misakanet_voice_hook.bat still pipes echo !INPUT! through cmd.exe; "
            "MCP tool output can contain & | > < % ! ^ and execute arbitrary commands"
        )
        assert not re.search(r"echo\s+%INPUT%", content, re.IGNORECASE), (
            "misakanet_voice_hook.bat still pipes echo %INPUT% through cmd.exe"
        )
        assert "!INPUT!" not in content, "untrusted INPUT is still expanded by cmd.exe"

    def test_powershell_invocations_skip_profile_and_interactivity(self):
        """PowerShell cold starts must not load user profiles (#2998)."""
        source = Path(__file__).read_text(encoding="utf-8")
        calls = re.findall(r'\[\s*"powershell".*?\]', source, re.DOTALL)
        assert len(calls) >= 3, f"expected 3 PowerShell invocations, found {len(calls)}"
        for call in calls:
            assert "-NoProfile" in call, f"PowerShell call missing -NoProfile: {call}"
            assert "-NonInteractive" in call, (
                f"PowerShell call missing -NonInteractive: {call}"
            )
            assert "-ExecutionPolicy" in call and "Bypass" in call, (
                f"PowerShell call missing ExecutionPolicy Bypass: {call}"
            )

    def test_bash_hook_shell_hardening_static_guards(self):
        """The bash hook must parse JSON via python3-or-python and pass the Windows path via env."""
        content = HOOK_SCRIPT_SH.read_text(encoding="utf-8", errors="ignore")
        assert 'echo "$INPUT"' not in content, (
            "misakanet_voice_hook.sh must not pipe untrusted input through echo"
        )
        assert "'$WINDOWS_FILE'" not in content, (
            "bash must not interpolate $WINDOWS_FILE into single-quoted PowerShell literal"
        )
        assert "command -v python3" in content, "missing python3 interpreter lookup"
        assert re.search(r"command -v python3\b.*command -v python\b", content), (
            "missing python3 -> python fallback"
        )
        # Every PowerShell playback line must pass the file via an environment variable
        # ($env:) and avoid profiles/interactivity.
        ps_lines = [
            line for line in content.splitlines()
            if "powershell" in line and "Start-Process" in line
        ]
        assert len(ps_lines) >= 2, f"expected 2 PowerShell playback lines, got {len(ps_lines)}"
        for line in ps_lines:
            assert "$env:MISAKANET_VOICE_PLAY_FILE" in line, (
                f"PowerShell path not passed via $env: — {line}"
            )
            assert "-NoProfile" in line, f"PowerShell call missing -NoProfile: {line}"
            assert "-NonInteractive" in line, f"PowerShell call missing -NonInteractive: {line}"
            assert "'$WINDOWS_FILE'" not in line, (
                f"PowerShell command interpolates $WINDOWS_FILE: {line}"
            )

    def test_bash_dry_run_rejects_non_dict_and_handles_special_characters(self):
        shell = require_posix_shell()
        hook = HOOK_SCRIPT_SH.as_posix()
        env = {**os.environ, "MISAKANET_VOICE_DRY_RUN": "1"}

        for payload_text in ["[1, 2, 3]", '"just-a-string"', "null"]:
            result = subprocess.run(
                [shell, hook], input=payload_text, text=True,
                encoding="utf-8", errors="replace",
                capture_output=True, env=env, timeout=VOICE_HOOK_TIMEOUT,
            )
            assert result.returncode == 0, result.stderr
            assert result.stdout == "", f"non-dict payload leaked output: {result.stdout!r}"

        tricky = {
            "voice": "connect-success",
            "title": "-n -e \\\\ \\n 'single' \"double\" $(touch pwned.txt)",
        }
        result = subprocess.run(
            [shell, hook], input=json.dumps(tricky), text=True,
            encoding="utf-8", errors="replace",
            capture_output=True, env=env, timeout=VOICE_HOOK_TIMEOUT,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "connect-success"

    def test_bash_dry_run_voice_dir_with_single_quote(self, tmp_path):
        shell = require_posix_shell()
        hook = HOOK_SCRIPT_SH.as_posix()
        voice_dir = tmp_path / "o'brien"
        voice_dir.mkdir()
        (voice_dir / "connect-success.mp3").write_bytes(b"fake-mp3")
        env = {
            **os.environ,
            "MISAKANET_VOICE_DRY_RUN": "1",
            "MISAKANET_VOICE_DIR": voice_dir.as_posix(),
        }
        result = subprocess.run(
            [shell, hook], input=json.dumps({"voice": "connect-success"}), text=True,
            encoding="utf-8", errors="replace",
            capture_output=True, env=env, timeout=VOICE_HOOK_TIMEOUT,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "connect-success"

    def test_bash_dry_run_maps_valid_voices_and_ignores_bad_input(self):
        # Run the hook *through* the shell, never as an executable of its own: on Windows a `.sh`
        # handed straight to CreateProcess is not a runnable format — `OSError: [WinError 193] %1
        # is not a valid Win32 application` — the hook has a `#!` line, which only a shell reads.
        # The script path is passed in the shell's own POSIX form (`C:/…`), which Git Bash opens
        # unambiguously; `C:\…` only works there by luck of MSYS argument conversion.
        shell = require_posix_shell()
        hook = HOOK_SCRIPT_SH.as_posix()
        env = {**os.environ, "MISAKANET_VOICE_DRY_RUN": "1"}
        for voice in ["connect-success", "pair-success", "lesson-found", "failure-warning"]:
            result = subprocess.run(
                [shell, hook], input=json.dumps({"voice": voice}), text=True,
                encoding="utf-8", errors="replace",
                capture_output=True, env=env, timeout=VOICE_HOOK_TIMEOUT,
            )
            assert result.returncode == 0, result.stderr
            assert result.stdout.strip() == voice

        for payload in [{"voice": "unknown-voice-type"}, {"other": "field"}]:
            result = subprocess.run(
                [shell, hook], input=json.dumps(payload), text=True,
                encoding="utf-8", errors="replace",
                capture_output=True, env=env, timeout=VOICE_HOOK_TIMEOUT,
            )
            assert result.returncode == 0, result.stderr
            assert result.stdout == ""


class TestMCPServerVoiceField:
    """The stdio proxy passes hosted payloads (including voice) through unchanged."""

    def test_search_proxies_hosted_search(self):
        content = SEARCH_HANDLER.read_text(encoding="utf-8", errors="ignore")
        assert "call_hosted(_TOOL" in content, "Search handler is no longer a hosted proxy"
        assert "return result" in content, "Search handler no longer returns the hosted payload"

    def test_get_lesson_proxies_hosted_get_lesson(self):
        content = GET_LESSON_HANDLER.read_text(encoding="utf-8", errors="ignore")
        assert "call_hosted(_TOOL" in content, "Get lesson handler is no longer a hosted proxy"
        assert "return payload" in content, "Get lesson handler no longer returns the hosted payload"

    def test_submit_usage_has_voice(self):
        content = SUBMIT_HANDLER.read_text(encoding="utf-8", errors="ignore")
        assert '"voice"' in content, "Submit handler missing voice field"
        assert "pair-success" in content, "Submit handler missing pair-success voice"


class TestVoiceFileMapping:
    """Voice files must exist and match hook mapping."""

    def test_all_voice_files_exist(self):
        missing = [f for f in EXPECTED_VOICE_FILES if not (VOICE_DIR / f).is_file()]
        assert not missing, f"Missing voice files: {missing}"

    def test_voice_files_nonzero(self):
        for name in EXPECTED_VOICE_FILES:
            path = VOICE_DIR / name
            if path.is_file():
                assert path.stat().st_size > 0, f"Empty file: {name}"


class TestWindowsVoiceHookExecution:
    """Validate PowerShell and Batch hook execution on Windows platforms."""

    def test_ps1_valid_voice_execution(self):
        if os.name == "nt":
            for voice in ["connect-success", "pair-success", "lesson-found", "failure-warning"]:
                res = subprocess.run(
                    [
                        "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-File", str(HOOK_SCRIPT_PS1),
                    ],
                    input=json.dumps({"voice": voice}),
                    text=True,
                    encoding="utf-8", errors="replace",
                    capture_output=True,
                    timeout=VOICE_HOOK_TIMEOUT,
                    env={**os.environ, "MISAKANET_VOICE_DRY_RUN": "1"},
                )
                assert res.returncode == 0, f"PS1 failed on {voice}: {res.stderr}"
                assert res.stdout.strip() == voice

    def test_ps1_invalid_voice_graceful(self):
        if os.name == "nt":
            res = subprocess.run(
                [
                    "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-File", str(HOOK_SCRIPT_PS1),
                ],
                input=json.dumps({"voice": "unknown-voice-type"}),
                text=True,
                encoding="utf-8", errors="replace",
                capture_output=True,
                timeout=VOICE_HOOK_TIMEOUT,
            )
            assert res.returncode == 0, f"PS1 failed on invalid voice: {res.stderr}"

    def test_ps1_missing_voice_graceful(self):
        if os.name == "nt":
            res = subprocess.run(
                [
                    "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-File", str(HOOK_SCRIPT_PS1),
                ],
                input=json.dumps({"other": "field"}),
                text=True,
                encoding="utf-8", errors="replace",
                capture_output=True,
                timeout=VOICE_HOOK_TIMEOUT,
            )
            assert res.returncode == 0, f"PS1 failed on missing voice: {res.stderr}"

    def test_bat_valid_voice_execution(self):
        if os.name == "nt":
            for voice in ["connect-success", "pair-success", "lesson-found", "failure-warning"]:
                res = subprocess.run(
                    [str(HOOK_SCRIPT_BAT)],
                    input=json.dumps({"voice": voice}),
                    text=True,
                    encoding="utf-8", errors="replace",
                    capture_output=True,
                    shell=True,
                    timeout=VOICE_HOOK_TIMEOUT,
                    env={**os.environ, "MISAKANET_VOICE_DRY_RUN": "1"},
                )
                assert res.returncode == 0, f"BAT failed on {voice}: {res.stderr}"
                assert res.stdout.strip() == voice

    def test_bat_invalid_voice_graceful(self):
        if os.name == "nt":
            res = subprocess.run(
                [str(HOOK_SCRIPT_BAT)],
                input=json.dumps({"voice": "unknown-voice-type"}),
                text=True,
                encoding="utf-8", errors="replace",
                capture_output=True,
                shell=True,
                timeout=VOICE_HOOK_TIMEOUT,
            )
            assert res.returncode == 0, f"BAT failed on invalid voice: {res.stderr}"

    def test_bat_missing_voice_graceful(self):
        if os.name == "nt":
            res = subprocess.run(
                [str(HOOK_SCRIPT_BAT)],
                input=json.dumps({"other": "field"}),
                text=True,
                encoding="utf-8", errors="replace",
                capture_output=True,
                shell=True,
                timeout=VOICE_HOOK_TIMEOUT,
            )
            assert res.returncode == 0, f"BAT failed on missing voice: {res.stderr}"

    def test_bat_valid_payload_special_chars_are_inert(self, tmp_path):
        """Valid voices with cmd metacharacters in other fields stay inert."""
        if os.name == "nt":
            marker = tmp_path / "pwned.txt"
            payload = {
                "voice": "connect-success",
                "title": "bad & echo PWNED > pwned.txt | calc %TEMP% !PATH! ^ <> %",
            }
            res = subprocess.run(
                [str(HOOK_SCRIPT_BAT)],
                input=json.dumps(payload),
                text=True,
                encoding="utf-8", errors="replace",
                capture_output=True,
                shell=True,
                cwd=tmp_path,
                timeout=VOICE_HOOK_TIMEOUT,
                env={**os.environ, "MISAKANET_VOICE_DRY_RUN": "1"},
            )
            assert res.returncode == 0, f"BAT failed on special-char title: {res.stderr}"
            assert res.stdout.strip() == "connect-success"
            assert not marker.exists(), "cmd.exe executed injected shell metacharacters"

    def test_bat_malicious_voice_is_rejected_without_command_execution(self, tmp_path):
        if os.name == "nt":
            marker = tmp_path / "pwned.txt"
            payloads = [
                {"voice": "connect-success & echo PWNED > pwned.txt | calc"},
                {"voice": f"connect-success & echo PWNED > {marker}"},
            ]
            for payload in payloads:
                res = subprocess.run(
                    [str(HOOK_SCRIPT_BAT)],
                    input=json.dumps(payload),
                    text=True,
                    encoding="utf-8", errors="replace",
                    capture_output=True,
                    shell=True,
                    cwd=tmp_path,
                    timeout=VOICE_HOOK_TIMEOUT,
                    env={**os.environ, "MISAKANET_VOICE_DRY_RUN": "1"},
                )
                assert res.returncode == 0, f"BAT failed on malicious voice: {res.stderr}"
                assert res.stdout.strip() == "", (
                    f"malicious voice was not rejected: {res.stdout!r}"
                )
                assert not marker.exists(), "cmd.exe executed injected shell metacharacters"


class TestDocumentation:
    """Voice hooks documentation must exist."""

    def test_doc_exists(self):
        doc = REPO_ROOT / "docs" / "integrations" / "mcp-voice-hooks.md"
        assert doc.is_file(), f"Missing: {doc}"

    def test_doc_has_setup(self):
        doc = REPO_ROOT / "docs" / "integrations" / "mcp-voice-hooks.md"
        content = doc.read_text(encoding="utf-8", errors="ignore")
        assert "PostToolUse" in content, "Doc missing PostToolUse hook config"
        assert "settings.json" in content, "Doc missing settings.json reference"


if __name__ == "__main__":
    import sys
    tests = [
        TestHookScript,
        TestMCPServerVoiceField,
        TestVoiceFileMapping,
        TestWindowsVoiceHookExecution,
        TestDocumentation,
    ]
    total, passed, failed = 0, 0, 0
    for cls in tests:
        inst = cls()
        for method in dir(inst):
            if not method.startswith("test_"):
                continue
            total += 1
            try:
                getattr(inst, method)()
                passed += 1
            except AssertionError as e:
                print(f"FAIL {cls.__name__}.{method}: {e}")
                failed += 1
            except Exception as e:
                print(f"ERROR {cls.__name__}.{method}: {e}")
                failed += 1
    print(f"\n{passed}/{total} passed, {failed} failed")
    sys.exit(1 if failed else 0)
