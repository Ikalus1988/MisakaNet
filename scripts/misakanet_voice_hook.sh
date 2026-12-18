#!/bin/bash
# MisakaNet Voice Hook — plays audio prompts when MCP tools return voice hints.
#
# Usage in Claude Code settings.json:
#   "PostToolUse": [{
#     "hooks": [{
#       "type": "command",
#       "command": "/path/to/MisakaNet/scripts/misakanet_voice_hook.sh"
#     }]
#   }]
#
# The hook reads JSON from stdin (MCP tool result) and plays the
# corresponding MP3 from docs/assets/voice/.

set -euo pipefail

[ "${MISAKANET_VOICE:-1}" = "0" ] && exit 0

PYTHON_BIN=$(command -v python3 || command -v python || true)
if [ -z "$PYTHON_BIN" ]; then
    exit 0
fi

VOICE_DIR="${MISAKANET_VOICE_DIR:-$(cd "$(dirname "$0")/../docs/assets/voice" && pwd)}"
if [ -d "$VOICE_DIR" ]; then
    # Normalize to an absolute path so the player path can never look like an option.
    VOICE_DIR=$(cd -- "$VOICE_DIR" && pwd)
fi

# Read stdin (tool result JSON) directly through the interpreter — never via
# shell variables/echo, which mangle long payloads and shell metacharacters.
VOICE=$("$PYTHON_BIN" -c '
import sys, json
try:
    data = json.load(sys.stdin)
    if isinstance(data, dict):
        voice = data.get("voice", "")
        if isinstance(voice, str):
            sys.stdout.write(voice)
except Exception:
    pass
' 2>/dev/null || true)

[ -z "$VOICE" ] && exit 0

# Map voice name to file
case "$VOICE" in
    connect-success) FILE="$VOICE_DIR/connect-success.mp3" ;;
    pair-success)    FILE="$VOICE_DIR/pair-success.mp3" ;;
    lesson-found)    FILE="$VOICE_DIR/lesson-found.mp3" ;;
    failure-warning) FILE="$VOICE_DIR/failure-warning.mp3" ;;
    *) exit 0 ;;
esac

[ -f "$FILE" ] || exit 0

[ "${MISAKANET_VOICE_DRY_RUN:-0}" = "1" ] && printf '%s\n' "$VOICE" && exit 0

# Play audio (non-blocking, suppress errors from headless environments)
if command -v afplay &>/dev/null; then
    # macOS
    afplay "$FILE" &>/dev/null &
elif command -v aplay &>/dev/null; then
    # Linux (ALSA)
    aplay "$FILE" &>/dev/null &
elif command -v paplay &>/dev/null; then
    # Linux (PulseAudio)
    paplay "$FILE" &>/dev/null &
elif [[ "$OSTYPE" == msys* || "$OSTYPE" == cygwin* || "$OSTYPE" == win32* ]]; then
    # Windows (Git Bash / MSYS2) — the path travels via an env var, never as a
    # string interpolated into a single-quoted PowerShell literal.
    WINDOWS_FILE=$(cygpath -w "$FILE" 2>/dev/null || printf '%s' "$FILE")
    MISAKANET_VOICE_PLAY_FILE="$WINDOWS_FILE" powershell -NoProfile -NonInteractive -Command 'Start-Process -FilePath "$env:ProgramFiles\Windows Media Player\wmplayer.exe" -ArgumentList @("/play", $env:MISAKANET_VOICE_PLAY_FILE)' &>/dev/null &
elif command -v powershell.exe &>/dev/null; then
    # Windows (WSL)
    WINDOWS_FILE=$(wslpath -w "$FILE")
    MISAKANET_VOICE_PLAY_FILE="$WINDOWS_FILE" powershell.exe -NoProfile -NonInteractive -Command 'Start-Process -FilePath "$env:ProgramFiles\Windows Media Player\wmplayer.exe" -ArgumentList @("/play", $env:MISAKANET_VOICE_PLAY_FILE)' &>/dev/null &
fi
