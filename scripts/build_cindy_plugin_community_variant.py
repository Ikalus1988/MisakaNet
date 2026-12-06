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
COMMUNITY_VERSION = "1.5.43"  # 1.5.15 / 1.5.28 / 1.5.38 被审核退回（版本号已烧掉）→ 这一版走 1.5.39

#: The community channel's own release story. The official package carries the official one.
#: TODO（2026-11-29，用户决定「以后版本顺手带上」）：1.5.25 是带着旧文案提审的
#: （releaseNotes 里还写着「仓库里也加了一个工作流，每次发版都把社区包挂到 release 上」，
#:  但那个工作流已经被删掉——发布者私钥只在本机，不能进 CI）。下一次提审时顺手改掉这一句，
#: 不要为它单独提一个版本。源码里的文案已经是对的，这份文案是给已提审的 1.5.25 留的账。
COMMUNITY_RELEASE_NOTES = (
    # 市场在售是 1.5.35，而 1.5.36 / 1.5.37 从未提审过 —— 所以这一版必须**从 1.5.35 起完整覆盖**，
    # 不能只写本轮。审核读的是「相对上一已上架版本的变化」，只写最后一版会被当成漏报。
    '**三版合一（相对市场在售的 1.5.35）：A 层记真实改动、待点表不再泄漏、沉淀检查点回来了。**\n\n'
    '① **A 层记下的是真实的改动，不再只是一个文件路径**（1.5.36）。此前一次 `edit` 落库的「当时的改法」'
    '就是那个文件路径——拿到路径的模型仍然不知道当初改了哪几行，A 层最核心的承诺在这条链上是空的。'
    '现在优先记 `edit` 的改动内容、`write` 写入的内容、补丁正文；只有命令行写操作才退回记命令。'
    '旧条目不会被改写，但注入时会明说「当时动过这个文件（没有记下改动内容）」。\n\n'
    '② **待点的卡不再无上限累积**（1.5.37）。实测 500 次检索会在内部待点表里留下 500 条、'
    '一张上报卡存着完整参数（约 3.1 KB）——宿主是常驻进程，这是一条真泄漏。现在 50 条上限，'
    '淘汰先动本会话自己的、先丢便宜的检索卡，不会把一个会话正在等用户点的上报卡挤掉。'
    '同版还把「A 层活不过一次卸载重装」写进说明书，并给出真机判据（退出码 0=没丢、2=没了、3=被重置）。\n\n'
    '③ **「第 20 轮起每 10 轮提醒沉淀」恢复了——但注入 agent 上下文，不再弹给人看**（1.5.38）。'
    '`CHECKPOINT_AT = 20` / `CHECKPOINT_EVERY = 10` 一直写在代码里却从未被引用：原来那条提醒是 toast，'
    '2026-11-30 按外部评审删掉了（理由对：toast 是给人看的，而那句话是写给 AI 的），删完没有替代——'
    '失败提醒只说「先查一次」，零命中提醒的前置是「这一轮真查过」，而 agent 完全可以整轮不查。'
    '现在：轮次从 did-turn-end 数，第 20 轮起每满 10 轮在**下一次装配上下文时**注入提醒；'
    '钩子里不写盘不联网（3 秒预算、超时三次熔断），水位线在内存推进、下一次轮末落盘，崩溃最坏多提醒一次。\n\n'
    '④ **同一版删掉一个会误导人的死字段**（1.5.38）：`searched` 只被写、从未被读（真正决定要不要提醒的是'
    '`agentSearched`），而它之所以从来没准过，是因为宿主的工具事件流里根本看不到插件自己的工具调用。'
    '两个名字叠在一起最容易骗到下一个读代码的人。同一天还删了从来没被调用过的 `newFailureRecord()`，'
    '并加用例守着它们不许回来。\n\n'
    '⑤ **说明书与规则块两处口径改正**（1.5.38）：安装器规则块第 6 条把「已解决」写成了 `missing_lesson`，'
    '那是「搜不到、还没解决」的缺口——已解决应是 `new_lesson_candidate`；对 Cindy 的安装说明也不再一句'
    '「安装器不写任何文件」了事，现在会印出**项目侧那一步**（Cindy 读工作目录的 AGENTS.md / CLAUDE.md，'
    '与 Cursor 等五个目标同形）。\n\n'
    '**从市场装的版本会自动更新；从 .cindy 文件装的会在插件里收到更新提示**。版本号继续与官方通道错开。'

    # 1.5.39（2026-12-03）。退回意见这一次是真的，而且比它写的更广——所以这版不改文案、只改代码，
    # 并且把「为什么以前看着是绿的」也写进去：旧用例在「整条被丢掉」时同样绿。
    '\n\n⑥ **脱敏表自己漏了：卡号与 `Authorization: Bearer` 此前会原样落盘**（1.5.39）。'
    '`SECRET_RULES` 的 11 条 pattern 全部只有一份反斜杠，而它们写在普通字符串里——'
    'JS 把 `\\s`、`\\d`、`\\b` 降级成字母，正则照旧编译成功，于是整张表静默失效（`new RegExp()` 不报错，'
    '`redactSecrets` 外面还有 try/catch）。真泄露的是卡号（16 位与四位一组两种写法）与 '
    '`Authorization: Bearer`——兜底层也不认；PEM 私钥、`password=`、`--password` 则相反：脱敏漏掉后'
    '`looksLikeSecret` 命中，整条经验被丢掉，不泄露但静默丢东西；带凭据的 URL 还会被改写成'
    '一个并不存在的 `hostst.example.com`。同版修掉第二个 bug：`-----END PRIVATE KEY-----` 少一个空格，'
    '所以即使转义修对，无标签的 PKCS#8 也从不命中。给 11 条规则各配了一条命中用例（断言的是'
    '**占位符出现**，不是「秘密不见了」）、一条反例，以及一条**源码级门禁**（扫 `pattern:` 字面量里'
    '丢失的 `\\s` / `\\d` / `\\b`，断言 0）。'
    '\n\n'
    '⑦ **「失败提醒没送到」现在看得见了**（1.5.40）。`nudgeInjected` 停在 false 的时候，'
    '可能是钩子从未被调用、可能是调了但什么都没注入、也可能是注入了但没送达——三种坏法在状态上'
    '长得一模一样，而其中最常见的一种（任务没选中本插件）根本没法在钩子里观察：没被调用的那个'
    '函数写不了日志（issue #6177）。现在三个读工具的返回都带 `hook_health`（`hook_calls` /'
    '`hook_injects` / `pending_failures` / `turns_since_failure` / `judgement` / `last_skip_reason`），'
    '并在真的欠一条提醒时，把一句话直接附在工具响应尾部——工具响应是这条链路上唯一必然到达 agent'
    '的通道，不依赖任何钩子。宿主是否熔断了钩子能力、是否把裁决判成 invalid-verdict，插件仍然看不见，'
    '所以不填一个 `circuit_open` 去假装知道。'
    '\n\n'
    '⑧ **状态文件落盘统一脱敏**（1.5.41，市场驳回修复）。驳回指出 `lastToolEvent.payload` 与'
    '`rememberToolUse` 的片段未经脱敏就落盘，而 `REDACT_RULES` 不覆盖 `password=`、`--password`、'
    'PEM 私钥、卡号。核实属实：那两条路径确实没脱敏，`REDACT_RULES` 只有 7 条而 `SECRET_RULES` 才齐全，'
    '真机状态文件里也确实有凭据形态的片段。修法是把门开在 `writeCheckpointState`（checkpoint.json 的'
    '唯一写入出口），对整份快照的所有字符串跑**两套规则**——凭据一套、路径/邮箱/内网 IP 一套。'
    '两套都要跑：自查时新用例当场抓到只跑第一套会把家目录原样落盘。新增 6 条用例，其中一条是'
    '反方向的（普通错误文本必须留下），因为过度脱敏在任何「没有泄露」的断言里都看不出来。'
    ''
    '\n\n'
    '⑨ **脱敏门自查又抓到两处遗漏**（1.5.42）。1.5.41 上线后用真凭据形态做对抗复测，10 项里漏了 2 项：'
    '① `mysql -p Sup3rSecret` 这类单横线短选项脱不掉（旧表达式后面跟的是关键字名单，`-p` 不在里面）；'
    '② 更隐蔽的一处——`clipFragment(…, 300)` 会把 `-----END RSA PRIVATE KEY-----` 切掉，'
    '而私钥规则要求 BEGIN 与 END 成对出现，**截断在前，整条私钥永远不会被识别**。'
    '改成先脱敏再截断。对抗复测现在 10/10 拦住、功能字段仍在；新增 2 条守门用例。'
    ''
    '\n\n'
    '⑩ **脱敏从「各出口分别补」改成「一处并集」**（1.5.43，市场第三次驳回）。驳回点名三处裸奔：'
    'search 的 query、preflight 的 intent/context 原样发往 misakanet.org；失败文本未经凭据脱敏就'
    '注入模型上下文；以及「只脱敏了落盘副本」。核实全部属实，而根因是结构性的——脱敏被加在'
    '各个出口上，`REDACT_RULES`（7 条）与 `SECRET_RULES`（11 条）被用在不同地方，'
    '**每新增一个出口就是一条可能漏掉的路径**，前三次驳回都是这么来的。这一版把并集放进'
    '`redact()` 本身，所有已有调用点自动获得全集覆盖；再补三处完全裸奔的出口。'
    '新增 3 条用例断言的是**离开插件的那一份**（请求体 / verdict 正文），不是落盘副本；'
    '反向验证过：把 `redact()` 退回单一规则集，这 3 条立刻全红。'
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
