#!/usr/bin/env python3
"""Build `.cindy-plugin-community/` = the official plugin source + three substitutions.

The community channel (Cindy marketplace, personal submission) and the official channel (the
official plugin repo, platform-signed) ship **the same implementation**. They differ in exactly
three places, and this script is what keeps them that way:

1. `X-MisakaNet-Channel: official` → `community` — which version line the endpoint compares against;
2. `PLUGIN_VERSION` / `ghost.json` `version` — the two lines are deliberately offset (official 1.6.x,
   community 1.9.x on the market line) so neither channel takes the other's version slot;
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
#: package is published; it must be higher than the market's listed version and may diverge from the official line.
COMMUNITY_VERSION = "1.9.6"  # 1.9.6 syncs the Pi extension cross-language encoding relevance gate

#: The community channel's own release story. The official package carries the official one.
#: TODO（2026-11-29，用户决定「以后版本顺手带上」）：1.5.25 是带着旧文案提审的
#: （releaseNotes 里还写着「仓库里也加了一个工作流，每次发版都把社区包挂到 release 上」，
#:  但那个工作流已经被删掉——发布者私钥只在本机，不能进 CI）。下一次提审时顺手改掉这一句，
#: 不要为它单独提一个版本。源码里的文案已经是对的，这份文案是给已提审的 1.5.25 留的账。
COMMUNITY_RELEASE_NOTES = (
    '1.9.6：随包 Pi 扩展跨语言失败相关性门控——encoding 类别下同时要求查询与 lesson 标题/摘要/id 命中具体编码'
    '证据（如 UnicodeEncodeError、gbk/cp936、utf-8、codec、reconfigure、PYTHONIOENCODING、sys.stdout/sys.stderr），'
    '缓存与网络命中都传入分类，保留原词元交集与 F1/F2 门禁；通用 encode/encoding 与 URL/base64/JSON 编码类无关 '
    'lesson 不注入。 保留 1.9.5：①A 层入库去噪——闭环落盘前过滤空签名/纯路径/泛化 edit failed/MCP 工具形状/参数校验/泛化 bash 失败'
    '等一次性噪声，保留 test-failed、module-missing、带错误类或可辨识 token 的闭环；旧噪声条目仅在注入/检索候选'
    '中过滤，不删除用户已有存储数据。②A 层新增向后兼容复用/采纳反馈：injected/lastInjectedAt 记实际交付，adopte'
    'd/lastAdoptedAt 只记“先投递、随后同 error_sig 闭环”的采纳证据，hits/lastHitAt 仍仅记同签名闭环；'
    '仅注入不算采纳，旧条目缺字段按 0，合并/导入取较大值。③随包 Agent Skill 明确 ACP/Gemini、Claude Code（'
    'cc）等非 Pi 会话没有自动失败检索/本地 A 层注入：高风险须同时 preflight+search+get_lesson，prefli'
    'ght/搜索零命中不等于安全，失败后显式 search，使用教训披露 evidence_level/来源，不假称自动 hook。④新增只读效'
    '率报告 scripts/cindy_plugin_efficiency_report.py，支持 --label 与 --compare 输'
    '出稳定 JSON/人读摘要（Library 优先、不泄露机器名/路径/原始错误）。保留 1.9.4：tool_result_full.ful'
    'lText 失败正文识别/摘头/调用级去重/自动检索上限/固定白名单兜底、Pi 扩展与插件共用 client id、持久作品库 librar'
    'y:true 卸载不删/设置中可删除、设置页导出/导入保留 clearedAt、Pi 扩展需手动安装、启动清理孤儿 drafts.json。'
    '保留 1.9.3：移除 misakanet_me_events/misakanet_drafts；数据流披露——随包 Pi 扩展在失败/高风'
    '险命令前发送脱敏报错或命令片段，不受 Cindy 设置开关控制；默认开启的本地经验记录报错、命令、改法与路径（保存前过滤凭据）并注入所选模型'
    '上下文；「清空本地经验」同时清两后端并持久化 clearedAt（兼容旧文件按 updatedAt 判断）。'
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
