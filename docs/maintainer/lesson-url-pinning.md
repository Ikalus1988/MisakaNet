# Lesson 的 URL 钉子：改名必须保住地址（2026-11-30 已修）

> **结论**：`scripts/build_lesson_pages.py` 的 slug 钉子现在按**两个键**匹配——lesson `id`（文件名
> stem）和 **标题**。所以「改文件名」和「改标题」都不会挪动公开 URL。
> 实测：同一次批量改名（325 个中文文件名 → ASCII），修之前 **36 条 URL 变了**，修之后 **0 条**。
>
> **它修的是什么**：`plan_with_slugs` 一直自称 slug「粘」（一篇 lesson 保留它已有的 URL，只有**新**
> lesson 才从标题推导；第一版每次从标题推导，曾因此剪掉 88 个页面，Google 那边直接 404）。但钉子
> 的键是 lesson `id`，而 `id` 就是文件名 stem —— 于是**改文件名 = 换 id = 丢钉子**，这课被当成新
> lesson，URL 从标题重新推导。修法见 `fix(pages): a lesson keeps its URL when the file is renamed`
> （PR #6038）。

## 现在的规则

`plan_with_slugs()` 的 pass 1：

```python
keep = known.get(lesson_id) or by_title.get(title)
```

- `known`：上一轮 `docs/.generated-pages.json` 里的 `id → slug` 表；
- `by_title`：同一份 manifest 里的 `titles`（`id → 标题`）与 slug 反查出来的 `标题 → slug`。

| 对一篇 lesson 做的事 | 修之前 | 现在 |
|---|---|---|
| 改标题，id 不变 | URL 保住（id 键） | URL 保住（id 键） |
| 改文件名，标题不变 | **URL 变了** | URL 保住（标题键） |
| 同一个提交里**又改名又改标题** | URL 变了 | URL 变了 —— 这是「钉子住在课程文件之外」的诚实上限，已用测试钉住，别假设更多 |

## 批量改名 / 单条改名的步骤

1. `git mv` 到新文件名（`id` 跟着变）；
2. 重跑生成链（`update_lessons_json` → `export_okf` → `sync_lesson_count` → `rebuild_lessons_index`
   → `build_lesson_pages`）；
3. **对比改名前后的 slug 表**：`docs/.generated-pages.json` 的 `slugs` 应当逐条不变。若某条变了，
   说明那篇 lesson 同时被改了标题（见上表第三行），要么把它拆成两个提交，要么接受这条 URL 变化并在
   `LEGACY_LESSON_ALIASES` 里补 301。

第 3 步是判据，不是形式：2026-11-30 之前它每周都会抓到问题；修好之后它应该永远是空的。

## 为什么当初会漏（写给下一个改生成器的人）

`assigned` 的第一趟只按 `id` 找钉子。改名之后 `id` 变了，`known` 里查不到，于是落到第二趟
`unique_slug(title)`。**大部分改名看起来没事**，因为那些 lesson 钉住的 slug 恰好就等于标题推导的
结果 —— 325 条里 289 条属于这种「碰巧没事」，剩下 36 条才是真的挪了地址。一个缺陷如果只在
11%（36/325）的情况下显形，它就很容易被当成偶发。

manifest 里新增 `titles` 键就是为了让这个缺陷不再依赖巧合。旧 manifest 没有这个键时
`load_title_map()` 返回 `{}`，行为与修之前逐字节相同（`tests/test_lesson_slug_pinning.py` 把这个
向后兼容的路径也钉住了）。

## 没做、但值得记一笔的

- 钉子仍然住在 `docs/.generated-pages.json` 里，不在课程文件里。要让「改名 + 改标题」也保住 URL，
  得把 slug 写进课程 frontmatter（或换一个真正稳定的身份键，如首次建页时写入的 ukey）。
  那会改 1,200 个课程文件，是另一件事，没有做。
- `LEGACY_LESSON_ALIASES` 依旧是「自动规则算不出来」的那部分兜底（目标课已经不在语料里）。修好钉子
  之后它不需要再为了改名而增长。

## 相关

- `docs/maintainer/dist-branch-cutover.md` —— 生成物为什么还在 `main` 上。
- `docs/agents/repo-operations.md` §3 —— 生成链的完整命令序列与「改名会换 URL」那一行。
- `scripts/ci/check_dist_diff.py` —— 管「`main` 上停留的生成物是否与语料一致」；它**不**管 URL 是否变了，
  所以第 3 步只能人做（或将来做成一个脚本）。
