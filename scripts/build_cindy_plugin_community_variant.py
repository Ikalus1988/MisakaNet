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
COMMUNITY_VERSION = "1.5.50"  # 1.5.15 / 1.5.28 / 1.5.38 被审核退回（版本号已烧掉）→ 这一版走 1.5.39

#: The community channel's own release story. The official package carries the official one.
#: TODO（2026-11-29，用户决定「以后版本顺手带上」）：1.5.25 是带着旧文案提审的
#: （releaseNotes 里还写着「仓库里也加了一个工作流，每次发版都把社区包挂到 release 上」，
#:  但那个工作流已经被删掉——发布者私钥只在本机，不能进 CI）。下一次提审时顺手改掉这一句，
#: 不要为它单独提一个版本。源码里的文案已经是对的，这份文案是给已提审的 1.5.25 留的账。
COMMUNITY_RELEASE_NOTES = (
    # 市场在售是 1.5.43。1.5.44 – 1.5.49 提审被退回（版本号已烧），这一版从 1.5.43 起完整覆盖。
    "**改名、简介重写，以及把隐私处理收成一条管线（相对已上架的 1.5.43）。**\n\n"
    "① **改名「分布式衍算网络」**；简介先说价值，再逐项列明：检索词（多半是报错原文或命令片段）、预检字段（`intent` / `context`，同样发往 misakanet.org）、查询编号、客户端标签；确认提交后内容写到公开 GitHub 仓库。本机经验默认开启，会在装配上下文或返回检索结果时交给本次会话所选的云端模型（含改动片段与路径）。\n\n"
    "② **脱敏三态 + 外发校验**：`clean` / `blocked` / 本来为空是三件事；被拦截就不发、不写、不注入。所有外发字段还过一道形状与长度校验（非字符串、超长、控制字符一律拒绝发送）。\n\n"
    "③ **说不清安全就不留**：自动采集的命令、报错、片段里出现又长又不像路径/哈希的整串字符时，不保存、不发网、不交模型。\n\n"
    "④ **凭据覆盖**：Cookie / `Set-Cookie` 整行、会话标识、JSON 键、Basic 认证头、带引号的多词密码、**短密码**（`password=x`、`--password ab`）、半截私钥。\n\n"
    "⑤ **回包与长文本**：预检回包、检索结果、取全文与其磁盘缓存（含旧缓存）、上报回执与维护者答复、失败提醒与零命中草稿，都在截断之前脱敏并查残留；工具事件只留必要字段，不再保存整包快照。\n\n"
    "⑥ **清空是事务性的**：滑窗、`offer`、失败记录、待点草稿、工具事件与摘要一起清，轮次归零；并留下清空代数与水位线——清空前发起的异步任务不会再把内容写回。\n\n"
    "⑦ **上报只发确认快照**：票据出票与兑票都要求可信会话标识；「已公开」只由端点确认授予。\n\n"
    "⑧ **自带脱敏自测矩阵**：`node scripts/cindy_plugin_scrub_selftest.mjs`，5 个出口 ×（9 种凭据 + 3 条普通文本）× 双向。\n\n"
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
