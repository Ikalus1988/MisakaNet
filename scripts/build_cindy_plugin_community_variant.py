#!/usr/bin/env python3
"""Build `.cindy-plugin-community/` = the official plugin source + three substitutions.

The community channel (Cindy marketplace, personal submission) and the official channel (the
official plugin repo, platform-signed) ship **the same implementation**. They differ in exactly
three places, and this script is what keeps them that way:

1. `X-MisakaNet-Channel: official` → `community` — which version line the endpoint compares against;
2. `PLUGIN_VERSION` / `ghost.json` `version` — the two lines are deliberately offset (official 1.6.x,
   community 1.5.x) so neither channel takes the other's version slot;
3. `releaseNotes` — each channel's own release story.

Why a script at all, and why this one
------------------------------------
Before 2026-11-20 the community build was the *older* one and the official build was "the new one
minus two features": the community package had a conservative read retry and an interactive
confirmation card, the official package did not. That meant the two had to be kept in sync by hand,
and the drift was guarded by ~300 lines of marker-counting tests plus ~700 lines of patch
substitutions. Two fixes landed on the two channels at once, in both directions, and the guard was
what caught it.

Both features are now in the single official source (`.cindy-plugin/`), so the community package is
a **thin shell** over it: copy, substitute three things, and assert that nothing else differs.
The drift guard is now byte-level instead of marker-level: if the two packages are not identical
except for those three substitutions, the build fails.

What this script does NOT do
----------------------------
It does not publish. The community channel goes out through the client (prepare → submit → review);
the official channel goes out through the official repo's pipeline. Both are separate destinations —
see the official repo's README: "官方仓插件走上文的 PR 流程；客户端社区投稿和组织发布是其它目标".

Run: python scripts/build_cindy_plugin_community_variant.py
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

try:  # `python3 scripts/x.py` puts scripts/ first on sys.path …
    from write_if_changed import write_if_changed
except ImportError:  # … `import scripts.x` puts the repo root there instead.
    from scripts.write_if_changed import write_if_changed  # type: ignore[no-redef]

REPO = Path(__file__).resolve().parent.parent
OFFICIAL = REPO / ".cindy-plugin"
TARGET = REPO / ".cindy-plugin-community"

#: The community channel's version line. Deliberately offset from the official one (1.6.x) so the
#: two channels never take the same version slot on the same plugin id. Bump it when the community
#: package is published; keep it below the official line.
COMMUNITY_VERSION = "1.5.52"  # 1.5.44 – 1.5.51 连续八次提审被退回（版本号已烧掉）→ 这一版走 1.5.52

#: The community channel's own release story. The official package carries the official one.
COMMUNITY_RELEASE_NOTES = (
    # 市场在售是 1.5.43。1.5.44 – 1.5.51 提审被退回（版本号已烧），这一版从 1.5.43 起完整覆盖。
    "**外发只发形状与关键词，两份状态文件里的旧文本一并清掉（相对已上架的 1.5.43）。**\n"
    "\n"
    "① **检索优先发结构化关键词**：能取到工具名 / 错误码 / 错误类名就只发这些；取不到才发脱敏后的原文，而说不清是否安全的原文（一整串既不像路径也不像哈希的字符）**不发**。预检的 `intent` 保留你的原话（同样先脱敏、说不清不发），`context` 按关键词优先。\n"
    "\n"
    "② **外发字段横着校验一遍**：`detail` / `kind` 是枚举，`domain` 是 slug，`top` 是 1–20 的整数，`intake_id` / `dedup_key` / `lesson_id` / `lesson_path` 各有严格格式；不合格就不发这次请求。\n"
    "\n"
    "③ **环境变量赋值型凭据按形状认**（`MYSQL_PWD=` / `PGPASSWORD=` / `REDISCLI_AUTH=`，含值被引号包起来的），并反向确认 `FLASK_ENV=` / `PORT=` / `SSH_AUTH_SOCK=` 不被误吃。\n"
    "\n"
    "④ **本机经验只存结构化字段**：工具名、错误类别、错误标识符、退出码、文件名、改动处数与行数——报错原文、命令原文、改动内容一个都不存。旧格式经验在升级时整份丢弃并计数（`droppedLegacy`）。\n"
    "\n"
    "⑤ **两份状态文件的旧文本一起清**：`memory/local.json`，以及 `checkpoint.json` 里的 `failures[].text`、`toolUses[].excerpt`、`offer.text`——升级时先取形状、再删原文。零命中草稿只留结构化线索，不再保存或注入查询原文。\n"
    "\n"
    "⑥ **清空与写盘串行**：清空排在写盘队列里，删完之后**读回确认**经验文件、状态文件与待处理草稿都空了才说「已清空」；没做干净会说失败并安排重试。\n"
    "\n"
    "⑦ **回包也过滤**：端点错误、上报回执、维护者答复、缓存回退都先过滤再交给模型。\n"
    "\n"
    "⑧ **简介与手册分两栏**：写给 misakanet.org 的、只交给会话所选模型的、两边都不发的，各自列清楚。\n"
    "\n"
    "工具、权限、网络目标均未变化。"
)

#: The three substitutions, as (label, file, pattern, replacement).
SUBS = [
    ("channel header", "main.js", r"'X-MisakaNet-Channel': 'official'", "'X-MisakaNet-Channel': 'community'"),
    ("version constant", "main.js", r"const PLUGIN_VERSION = '[^']+';", f"const PLUGIN_VERSION = '{COMMUNITY_VERSION}';"),
]


def sub_once(text: str, pattern: str, replacement: str, label: str) -> str:
    """Replace exactly one occurrence; a silent no-op here is how the two channels drift."""
    found = len(re.findall(pattern, text))
    assert found == 1, f"{label}: expected 1 occurrence of {pattern!r}, found {found}"
    return re.sub(pattern, replacement, text, count=1)


def package_files(base: Path) -> list[Path]:
    """The files that actually go into a package (the packer's rule, in one place).

    A leftover `.cindy` package or the publisher signature in the source directory is **not** part
    of the package — comparing raw directory listings would report drift that isn't drift.
    """
    return sorted(
        (
            p
            for p in base.rglob("*")
            if p.is_file()
            and not p.name.startswith(".")
            and not p.name.endswith(".cindy")
            and p.name != "cindy-signatures.json"
            and p.name not in {".git", "node_modules", "__MACOSX"}
        ),
        key=lambda p: p.relative_to(base).as_posix(),
    )


def build() -> None:
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(OFFICIAL, TARGET, ignore=shutil.ignore_patterns("*.cindy", "cindy-signatures.json"))

    main_path = TARGET / "main.js"
    text = main_path.read_text(encoding="utf-8")
    for label, _, pattern, replacement in SUBS:
        text = sub_once(text, pattern, replacement, label)
    write_if_changed(main_path, text)

    manifest_path = TARGET / "ghost.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["version"] = COMMUNITY_VERSION
    manifest["releaseNotes"] = COMMUNITY_RELEASE_NOTES
    write_if_changed(
        manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    )

    official_manifest = json.loads((OFFICIAL / "ghost.json").read_text(encoding="utf-8"))
    assert manifest["id"] == official_manifest["id"], "the two channels must be the same plugin id"
    assert manifest["version"] != official_manifest["version"], (
        "the two channels must not take the same version slot"
    )
    print(
        f"community built: version {manifest['version']} (official {official_manifest['version']}), "
        f"channel community"
    )


def assert_only_three_differences() -> None:
    """The build's own contract: the two packages differ in the three substitutions and nothing else.

    This is the guard that replaced the marker-counting tests. It compares the two trees file by
    file, so a stray edit on either side is caught here rather than in a marketplace review.
    """
    official_files = [p.relative_to(OFFICIAL).as_posix() for p in package_files(OFFICIAL)]
    community_files = [p.relative_to(TARGET).as_posix() for p in package_files(TARGET)]
    assert official_files == community_files, (
        f"file sets differ: only in official {set(official_files) - set(community_files)}, "
        f"only in community {set(community_files) - set(official_files)}"
    )
    allowed = {"main.js", "ghost.json"}
    for name in official_files:
        left_bytes = (OFFICIAL / name).read_bytes()
        right_bytes = (TARGET / name).read_bytes()
        if left_bytes == right_bytes:
            continue
        assert name in allowed, f"{name} differs between the two channels but is not a substitution"
        if name == "main.js":
            left = left_bytes.decode("utf-8").splitlines()
            right = right_bytes.decode("utf-8").splitlines()
            differing = [(a, b) for a, b in zip(left, right) if a != b]
            assert len(left) == len(right) and len(differing) == 2, (
                f"main.js may differ in exactly two lines (channel header, version), got {len(differing)}"
            )
            assert any("X-MisakaNet-Channel" in a for a, _ in differing), differing
            assert any("PLUGIN_VERSION" in a for a, _ in differing), differing
        else:  # ghost.json — version and releaseNotes
            official_manifest = json.loads(left_bytes.decode("utf-8"))
            community_manifest = json.loads(right_bytes.decode("utf-8"))
            differing_keys = {
                key for key in set(official_manifest) | set(community_manifest)
                if official_manifest.get(key) != community_manifest.get(key)
            }
            assert differing_keys <= {"version", "releaseNotes"}, differing_keys
    print("drift check: the two packages differ only in channel, version and release notes")


if __name__ == "__main__":
    build()
    assert_only_three_differences()
