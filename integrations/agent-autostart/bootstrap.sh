#!/usr/bin/env bash
# MisakaNet one-line setup (macOS / Linux / WSL) — no clone, no reading docs.
#
#   curl -fsSL https://raw.githubusercontent.com/Ikalus1988/MisakaNet/main/integrations/agent-autostart/bootstrap.sh | bash
#
# Downloads the installer, the checkpoint hook and the prompt into ~/.misakanet-agent,
# then runs the installer. Pass installer flags through:
#
#   ... | bash -s -- --dry-run          # preview, change nothing
#   ... | bash -s -- --verify           # self-check after installing
#   ... | bash -s -- --only claude
#
# Env: MISAKANET_RAW_BASE (override the download base, used by tests),
#      MISAKANET_SETUP_DIR (where files land, default ~/.misakanet-agent)
set -euo pipefail

BASE="${MISAKANET_RAW_BASE:-https://raw.githubusercontent.com/Ikalus1988/MisakaNet/misakanet-setup-v0.9.0}"
DIR="${MISAKANET_SETUP_DIR:-$HOME/.misakanet-agent}"
FILES="install_misakanet_agent.py checkpoint_reminder.py checkpoint_reminder.mjs prompt.md"

# ── What those four files are supposed to be ──────────────────────────────────────────────────────
#
# This script downloads an installer and then `exec`s it, which is the strongest thing either install
# path does — and until 2026-10-31 it did it unverified from three different hosts (the audit's F19).
# Pinning the ref stopped `main` from moving underneath us; this stops a *mirror* from serving
# different bytes for the same tag, which is the threat the mirrors actually carry (they exist because
# raw.githubusercontent stalls on some networks, so the mirror is the only copy a user gets).
#
# The digests live **here**, not in a CHECKSUMS file fetched at run time: in exactly the network the
# mirrors exist for, the primary is unreachable, and a checksum that cannot be fetched verifies
# nothing. They are computed over line endings normalised to LF (CRLF is folded first), so a Windows
# checkout matches what raw.githubusercontent serves.
# `scripts/migrations/update_install_checksums.py --write` rewrites the block and
# `tests/test_bootstrap_checksums.py` fails when it and the files disagree — a bump is a reviewed diff.
# >>> CHECKSUMS (generated: python3 scripts/migrations/update_install_checksums.py --write) >>>
CHECKSUMS="
dd05686c6c198053175b37ccf980aa21b8e5f9be4533020311976e676f95ae39  install_misakanet_agent.py
b7d6d40462fd040c64449b79b7c00e8845f8486e62a46aad5e9f934d92a92237  checkpoint_reminder.py
ba82e5d1c3d8d725c959c03a075978e757e1c8bb11267ae8bdfc74349f2a2162  checkpoint_reminder.mjs
004dba928c8e4b558a611348e47a0a9363e58b5f57775cb36f22cae0f6bf5466  prompt.md
"
# <<< CHECKSUMS <<<
PREFIX="integrations/agent-autostart"

# Mirror chain. raw.githubusercontent.com is unreachable or stalls on plenty of networks
# (verified from this repo's own dev box: TCP connects to 185.199.108.133 hung while
# api.github.com and codeload answered instantly), and a one-liner that fails there takes
# the whole onboarding with it. Each source is tried in order; MISAKANET_RAW_ONLY=1 pins
# the first one (tests rely on that).
# Pinned to the release tag, not `main`: this loop downloads `install_misakanet_agent.py` and `exec`s
# it. `main` is mutable — anyone who can push to it, or a CDN cache in front of it, decides what runs
# on a user's machine with no diff and no signature in front of them (2026-10-31 audit, F19). A tag
# does not move; changing the installer means a release, which is a reviewed commit.
MISAKANET_PINNED_REF="${MISAKANET_PINNED_REF:-misakanet-setup-v0.9.0}"
SOURCES=("$BASE")
if [ -z "${MISAKANET_RAW_ONLY:-}" ]; then
  SOURCES+=("https://cdn.jsdelivr.net/gh/Ikalus1988/MisakaNet@${MISAKANET_PINNED_REF}")
  SOURCES+=("https://ghproxy.net/https://raw.githubusercontent.com/Ikalus1988/MisakaNet/${MISAKANET_PINNED_REF}")
fi

say() { printf '%s\n' "$*"; }

say "MisakaNet setup → $DIR"
if ! mkdir -p "$DIR" 2>/dev/null || [ ! -w "$DIR" ]; then
  say "[x] 无法写入 ${DIR}（权限或只读 HOME）。"
  say "    换一个可写目录再试："
  say "      MISAKANET_SETUP_DIR=~/misakanet-setup curl -fsSL <bootstrap.sh> | MISAKANET_SETUP_DIR=~/misakanet-setup bash"
  exit 1
fi

# GNU `timeout` does not exist on macOS by default. Wrapping the download in it made every
# source fail there before curl ran, and the failure then walked straight into the message
# below — so the installer was broken on macOS and reported the wrong reason. The download
# timeouts are the real backstop; the wrapper is optional.
#
# It wraps an **executable**, which is why it is used *inside* the fetchers below and not at the
# call site: `with_timeout fetch …` cannot work, because `timeout` runs a program and `fetch` is
# a shell function. (Measured while fixing this: on a machine that has `timeout`, that spelling
# failed every mirror with "failed to run command 'fetch'".)
if command -v timeout >/dev/null 2>&1; then
  with_timeout() { timeout 40 "$@"; }
else
  with_timeout() { "$@"; }
fi

if command -v curl >/dev/null 2>&1; then
  # The timeouts live with the fetch: --connect-timeout/--max-time matter as much as the wrapper
  # (a stalled transfer connects fine and never errors), and wget spells them differently.
  fetch() { with_timeout curl -fsSL --connect-timeout 8 --max-time 25 "$1" -o "$2"; }
elif command -v wget >/dev/null 2>&1; then
  # One try per mirror: the loop at the call site *is* the retry strategy, so wget's default of 20
  # retries would turn a blocked network into minutes of silence per source.
  fetch() { with_timeout wget -q --timeout=25 --tries=1 -O "$2" "$1"; }
else
  say "[x] 需要 curl 或 wget 才能下载安装器。"
  exit 1
fi

USED=""
PREFERRED=""
for f in $FILES; do
  got=""
  # Try the mirror that worked for the previous file first: on a blocked network the
  # primary stalls (connect succeeds, transfer never does), and re-paying that cost for
  # every file turns a 5-second install into a minute of silence.
  ORDER=()
  [ -n "$PREFERRED" ] && ORDER+=("$PREFERRED")
  for base in "${SOURCES[@]}"; do [ "$base" != "$PREFERRED" ] && ORDER+=("$base"); done

  for base in "${ORDER[@]}"; do
    host="$(printf '%s' "$base" | sed -E 's#https?://([^/]+).*#\1#')"
    printf '  · %s ← %s ... ' "$f" "$host"
    # `fetch`, not `curl`: the helper above picks whichever of curl/wget this machine has, and
    # calling curl directly here made the wget branch dead code — a wget-only machine could never
    # download anything, while the script cheerfully defined the function that would have worked.
    if fetch "$base/$PREFIX/$f" "$DIR/$f" 2>/dev/null && [ -s "$DIR/$f" ]; then
      say "OK"
      got="$base"; PREFERRED="$base"; [ -z "$USED" ] && USED="$base"
      break
    fi
    say "失败"
  done
  if [ -z "$got" ]; then
    say "[x] 下载失败：$f"
    for base in "${SOURCES[@]}"; do say "    试过：$base/$PREFIX/$f"; done
    say "    仍然不通的话：手动下载这三个文件到 ${DIR}，再执行 python3 ${DIR}/install_misakanet_agent.py"
    exit 1
  fi
done
# ── Verify before executing ────────────────────────────────────────────────────────────────────────
#
# Checked here rather than inside the installer because the installer is the thing being checked. A
# mismatch deletes the file and stops: running a download that does not match what was reviewed is
# the failure this block exists for, and "continue anyway" would make the digests decorative.
# Line endings are folded to LF before hashing, matching how the digests are computed and how
# raw.githubusercontent serves these files. Without it the check would fail on a checkout whose
# `core.autocrlf` rewrote them — a false alarm that teaches people to ignore the check, which is worse
# than the bug it guards.
sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    tr -d '\r' < "$1" | sha256sum | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    tr -d '\r' < "$1" | shasum -a 256 | awk '{print $1}'
  else
    printf ''
  fi
}

verify_downloads() {
  verified=0
  while read -r expected name; do
    [ -n "$expected" ] || continue
    actual="$(sha256_of "$DIR/$name")"
    if [ -z "$actual" ]; then
      say "[x] 这台机器没有 sha256sum / shasum，无法校验 ${name}。"
      say "    不校验就执行一个下载来的安装器，正是这次要堵的口子。请改用 git clone 后本地运行："
      say "      python3 integrations/agent-autostart/install_misakanet_agent.py"
      exit 1
    fi
    if [ "$actual" != "$expected" ]; then
      say "[x] ${name} 的 sha256 与脚本内置值不一致，已删除并中止。"
      say "    期望 ${expected}"
      say "    实际 ${actual}"
      say "    这通常意味着镜像被篡改或缓存了别的版本。请改用可信来源，或从 git clone 运行。"
      rm -f "$DIR/$name"
      exit 1
    fi
    verified=$((verified + 1))
  done <<EOF
$CHECKSUMS
EOF
  say "✓ 已校验 ${verified} 个文件的 sha256"
}

verify_downloads
say "✓ 已下载：$(echo $FILES | tr ' ' ', ')（来源：${USED}）"

PY=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1; then PY="$candidate"; break; fi
done
if [ -z "$PY" ]; then
  say "[x] 没找到 Python 3.9+（安装器只用标准库）。"
  say "    多数系统：apt install python3 / brew install python3；装好后重跑本命令。"
  say "    或者手动做三件事（见 $DIR/prompt.md 与 README）：注册 MCP 服务器、粘贴规则、挂钩子。"
  exit 1
fi

say ""
exec "$PY" "$DIR/install_misakanet_agent.py" "$@"
