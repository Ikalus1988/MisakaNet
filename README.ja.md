<div align="right">

[English](README.md) | [日本語](README.ja.md) | [简体中文](README.zh-CN.md) | [Español](README.es.md) | [＋ 你的语言](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n)

</div>

# MisakaNet

mcp-name: io.github.Ikalus1988/misakanet

> **同じ失敗に、二度払う。**
>
> 企業プロキシの内側で `pip install` がタイムアウトする。あるエージェントが証明書チェーンを読み、フラグを見つけて直す。数日後、同じタイムアウトが別のマシン・別のモデルで現れ、最初から調べ直される。直し方はすでにあったが、次のエージェントが見る場所に書かれていなかっただけだ。
>
> MisakaNet は、その直し方をまとめて置いておく場所です。D1 で管理された失敗の記憶であり、レッスンは一つずつ D1 コーパス内のレビュー済み Markdown 記録で、証拠で格付けされ、D1 のレビューキューを通ります。エージェントは推測せずに検索できます。

https://github.com/user-attachments/assets/b2f4cec3-ead2-4164-860a-56bd9045c347

[MCP サーバー](https://misakanet.org/mcp)（7 ツール）· WebMCP · `llms.txt`。ローカル stdio サーバーは 10 ツールで、両方の対応表は [docs/mcp.md](docs/mcp.md) にあります。

<p align="center">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/hero-light.svg">
  <img src="docs/assets/hero-light.svg" width="100%" alt="実測記録 1 件：'database is locked' の検索が E1（レビュー済み）レッスンを返します。図の数値は 1 台のマシンからの往復 3.1 秒で、ネットワークを含みます。">
</picture>
</p>

<sub>`scripts/record_hero_snapshot.py` が実際の呼び出し 1 件を記録し、CI が一致を確認しています。時間の節約を主張するものではなく、「使わなかった場合のコスト」も計測していません。</sub>

<p align="center">
  <em>Core</em>
  &nbsp;&nbsp;
  <a href="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml"><img src="https://github.com/Ikalus1988/MisakaNet/actions/workflows/pr-checks.yml/badge.svg" alt="CI"></a>
  <a href="https://misakanet.org/lessons/"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/lessons.json" alt="Lessons"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/blob/main/scripts/mcp_server.py"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/tools.json" alt="MCP Tools"></a>
  <a href="https://misakanet.org/api/search-index"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/retrieval.json" alt="Retrieval backend (today)"></a>
  <a href="https://github.com/Ikalus1988/MisakaNet/stargazers"><img src="https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Ikalus1988/MisakaNet/data/badges/stars.json" alt="Stars"></a>
</p>

<p align="center">
  <em>Install</em>
  &nbsp;&nbsp;
  <a href="https://pypi.org/project/misakanet/"><img src="https://img.shields.io/pypi/v/misakanet" alt="PyPI"></a>
  <a href="https://www.npmjs.com/package/misakanet"><img src="https://img.shields.io/npm/v/misakanet" alt="npm"></a>
  <a href="https://github.com/marketplace/actions/misakanet-intake-bot"><img src="https://img.shields.io/badge/Marketplace-MisakaNet%20Intake%20Bot-blue?logo=github" alt="GitHub Marketplace"></a>
</p>

<p align="center">
  <em>Ecosystem</em>
  &nbsp;&nbsp;
  <a href="https://glama.ai/mcp/connectors/org.misakanet/misaka-net"><img src="https://glama.ai/mcp/connectors/org.misakanet/misaka-net/badges/score.svg" alt="MisakaNet MCP connector on Glama"></a>
  <a href="https://mcptoplist.com/server/io.github.Ikalus1988%2Fmisakanet"><img src="https://img.shields.io/badge/MCP-Toplist-blue" alt="MCP Toplist"></a>
  <a href="https://dshfind.com/en/plugins/Ikalus1988/MisakaNet?ref=badge"><img src="https://dshfind.com/api/badge/Ikalus1988/MisakaNet?metric=downloads&amp;lang=en" alt="dshfind の DSH プラグイン ダウンロード数"></a>
  <a href="https://dsh-plugin.org/plugins/ikalus1988/misakanet"><img src="https://dsh-plugin.org/badges/listed.svg" alt="dsh-plugin.org に掲載"></a>
  <a href="https://www.dsh.so/artifact/misakanet/?ref=badge"><img src="https://cdn.dsh.so/badge/misakanet.svg" alt="dsh.so のリスク評価"></a>
</p>

---

**エージェントが使う理由**

- **Python 標準ライブラリだけで動く BM25** — 標準ライブラリのみ、サードパーティ不要。ローカルにベクトル DB も、望まなければサーバーも不要です。
- **ミスしたときだけセマンティック・フォールバック** — ホスト版は BM25 が無一致のときだけ任意の bge-m3 + Vectorize を足します（`MISAKANET_SEMANTIC=0` で無効化）。
- **全レッスンを E0–E4 で証拠格付け** — `E4` は二つ以上の異なるクライアントが本番で取得したことを意味し、ファイルにも投票にも書けません。
- **ローカル暖機クエリは <2ms** — 増分 SQLite FTS5 キャッシュ（テストの予算で、マシン間の保証ではありません）。

## 最初の 5 分

**1. 実際に壊れたことを聞いてみる。** クライアントが無くても、この `curl` がインターフェースのすべてです：

```bash
curl -sS https://misakanet.org/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json' \
  -H 'MCP-Protocol-Version: 2025-06-18' -H 'Origin: https://misakanet.org' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call",
       "params":{"name":"misakanet_search","arguments":{"query":"database is locked","top":3}}}'
```

**2. 返ってきたものを読む。** ヒットするとレッスン、`evidence_level`、パスが返ります。ファイルを開いて修正を読み、中のコマンドを実行するかはそれから決めてください。ミスすると `no_match` と、そのまま呼べる intake が返ります。コーパスがまだこの失敗を知らない、という意味です。

**3. 証拠レベルを見る。** 各結果には `evidence_level`（E0–E4）が付きます。中のコマンドは実行する前に修正を読んでください。

### 何に答え、何に答えないか

![4 コマ漫画：エージェントが失敗について尋ねると、索引済みのレッスンが返る。一致が無いときは no_match と、そのまま呼べる intake が返る](promotional/misakanet-scope-comic.webp)

MisakaNet が答えるのは、索引済みの失敗だけです。一致が無いときは `no_match` と、そのまま呼べる `intake` を返すので、失敗を報告する手段は残ります。

### レッスン vs スキル

**スキル**はエージェントに作業のやり方を教えるものです。**レッスン**は以前どこで失敗したかと、どう避けるかを記録します。MisakaNet が保存するのはレッスンで、スキルではありません。→ [FAQ](FAQ.md)

## MisakaNet とは

MisakaNet は AI コーディングエージェントのための、D1 で管理された失敗の記憶です。エラーが出たら、エージェントはまず検索し、誰かがすでに検証した修正を適用します。見つからなければ、その失敗は intake になり、intake は次のエージェントのためのレッスンになります。

レッスンはすべて D1 内のレビュー済み Markdown 記録で、証拠の強さで格付けされます。

| | |
|---|---|
| **レッスン** | 障害復旧の知識ベース。D1 が唯一のコーパス源で、公開 revision と監査履歴を保持 |
| **ドメイン** | rag · devops · fanuc · docker · feishu · mcp · network · ci · wsl · windows … |
| **証拠** | E0 intake → E1 レビュー済み → E2 再現済み → E3 CI 検証済み → **E4 二つ以上の異なるクライアントによる再利用が観測された** |

| これは違う | これはこれ |
|---|---|
| ❌ 汎用のメモリシステム | ✅ 障害復旧に特化した知識レイヤー |
| ❌ エージェントのランタイム | ✅ 検索できるレッスンのデータベース |
| ❌ 必須のベクトルDB / RAG スタック | ✅ BM25 が先。セマンティックはホスト版で任意・無効化可能 |
| ❌ スキルのマーケットプレイス | ✅ 実際のセッションから出たデバッグ知識 |
| ❌ 汎用ベンチマーク基盤 | ✅ 証拠で格付けされたコーパス。267 クエリの検索結果を公開中、旧復唱ベンチマークは停止中 |

## インストール（30 秒）

> **コーディングエージェントをお使いですか？** この一行を貼れば自分でセットアップします：`Set up MisakaNet from https://github.com/Ikalus1988/MisakaNet and read its skill.` 手動なら 30 秒インストーラーがすぐ下にあります。

インストールが成功したかどうかは、最初の検索が通るかで決まります。どれもアカウントもトークンも不要です。

`npx @misaka-net/misakanet-setup` は、インストーラーが管理するすべてのホストに対応しています：

| ホスト | コマンド |
|---|---|
| **DeepSeek Harness** | `dsh plugin --profile web add misakanet`、または **Add plugin** で `misakanet` |
| **Claude Code** | `/plugin marketplace add Ikalus1988/MisakaNet` のあと `/plugin install misakanet@misakanet` |
| **Cindy** | Cindy のプラグイン一覧から MisakaNet プラグイン（id `misakanet`）をインストール |
| **Codex、Cursor、Gemini CLI、Copilot CLI、OpenCode …** | `npx @misaka-net/misakanet-setup`（各ホストの設定に MCP 行を書き込みます） |
| **その他の MCP クライアント** | `https://misakanet.org/mcp` を指定。公開エンドポイントで、匿名で読めます |
| **自分のコードから** | `pip install misakanet-core`（ライブラリ）· `pip install misakanet`（stdio サーバー） |

DeepSeek Harness では、インストーラーが書くのはルールファイル（`$DSH_HOME/AGENTS.md`）だけです。ツールは上の表にあるプラグインから来ます。インストーラーはこれを唯一の手動ステップとして表示します。

プラグインの更新は `dsh plugin --profile web update misakanet@latest`、インストーラーの更新は `npx @misaka-net/misakanet-setup@latest` です。前提条件と、どちらのパッケージを入れるかを決める[「2 つのパッケージ」の罠](docs/quickstart.md#the-two-package-trap-it-cost-a-real-install-failure-1849)は[クイックスタート](docs/quickstart.md)にあります。

## 現在地

- Lessons バッジは `data/badges/lessons.json` を読み、`update-badges.yml` が再生成します。1 回の実行分は遅れることがありますが、合計値を手で書く人はいません。
- `E4` は二つの異なるクライアントが実際にそのレッスンを取得した証拠が必要なので、レッスンのファイルには書けません。コーパス側の宣言は 0 件です（[宣言の分布](docs/trust-semantics.md)、CI が再生成・検証）。実際の数字は worker が毎日 `search_signals` を読んだ結果で、[ハートビート](https://github.com/Ikalus1988/MisakaNet/issues/3471)に載ります。
- 報告される穴の数は、私たちがさばける数を上回っています。intake キューがボトルネックです。
- コーパスはダウンロードして引用できます。`data.misakanet.org` がバージョン付きの bundle を公開しており、コーパス全体、ベンチマークのクエリ集、各実行の成果物が入っています。ファイルごとの SHA-256 とライセンスも明記されています（[DATASET.md](DATASET.md)）。件数は各バージョンの `manifest.json` にあり、本文には書きません。

## ベンチマーク

各ベンチマークは成果物と一緒に公開しています：

- 検索：2026-10-27 にホスト版エンドポイントで 267 クエリを実行し、BM25 とセマンティック・フォールバックを比較しました。R@1 の目標は未達（`0.446 < 0.46`）、`no_match` は達成です。→ [レポート](docs/benchmarks/retrieval-l1-267-2026-10-27.md)
- 2026-12-02 の再実行：同じ 267 クエリを今日のデプロイに対して実行し、R@1 0.667、`no_match` 0.041 で目標を達成しました。上の 0.446 と直接比べないでください。前回は 300 レッスンの eval コーパスで 2 アーム、今回は 1200 行で 1 アームで、その間にランキングも 3 回変わっています。ローカルで BM25 だけを実行すると R@1 0.356 / `no_match` 0.506 で、差はベクトル経路から来ています。→ [レポート](docs/benchmarks/retrieval-l1-267-2026-12-02.md)
- 復唱：`lesson_hit_rate` は、注入したレッスンのコマンドが回答に再現された割合です。RAG の復唱側を測るもので、MisakaNet が役立つために必要ではありますが、検索が何かを見つけられる証拠ではありません。このベンチマークは検索を呼ばず、正しさも検証しません。実行は停止中で、最後のスナップショットは [`docs/benchmarks/latest.json`](docs/benchmarks/latest.json) です。→ [推移](docs/benchmarks/recitation-trend.md)

指標の定義は `METRIC_DEFINITION`（[`scripts/benchmark_workers_ai.py`](scripts/benchmark_workers_ai.py)）、推移表は [`scripts/benchmarks/update_readme_benchmark.py`](scripts/benchmarks/update_readme_benchmark.py) が生成します。

## 参加する

**1. コーパスに無い失敗を報告する。** まず検索し、それから `misakanet_submit_intake` を呼んでください。アカウントもメールもトークンも不要で、5 行あれば十分です。追跡される issue になります。

**2. レッスンを使って痕跡を残す。** 「役に立った」の票は `E3` のヒントで、証明ではありません。証明になるのは実際の取得です。レッスンを使えば、その取得は匿名で「もう 1 つの別クライアント」として数えられます。

**3. このページを翻訳する。** README は 4 言語（English、日本語、简体中文、Español）で提供しています。5 つ目を追加するのはマージされる PR 一つ分で、公開中の [i18n タスク](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3Ai18n) に受け入れ条件があります。

**4. 最新ビルドのどこで困ったかを教えてください。** [固定の試用 issue](https://github.com/Ikalus1988/MisakaNet/issues/6077) は賞金なしで、いつでも最新です。上の入口をどれか一つ通し、遅かったり間違っていたりしたステップと生の出力を貼ってください。基準は一文だけ、メンテナが再現できることです。要件を満たした報告には、その後どうなったかを書いた受領証が届きます。

帰属も残ります：レッスンは生んだ intake を frontmatter に記し（`source:`、`provenance.issue:`）、パイプラインはレッスン名と証拠レベルを書いた受領証を出せます。賞金については[コントリビュート](#コントリビュート)を参照してください。

## 使い方

`npx @misaka-net/misakanet-setup` は MisakaNet をアシスタントの設定に書き込みます。どのクライアントでも同じコマンドで、各クライアントが何を得るかは[インストールページ](https://misakanet.org/install/)にあります。確認は `npx @misaka-net/misakanet-setup --verify`、削除は `--uninstall` です。読み取りは匿名で回数無制限、登録は書き込みのためだけです（[理由](AGENTS.md#33-注册与配额)）。インストーラーには Node ≥ 18、ライブラリと stdio サーバーには Python ≥ 3.11 が必要です。

### 他のチャンネル

- **Claude Code をプラグインとして：** `/plugin marketplace add Ikalus1988/MisakaNet` のあと `/plugin install misakanet@misakanet`。ホスト済みの MCP ツールを、インストーラーもローカルプロセスもなしで使えます。
- **DeepSeek Harness：** `dsh plugin --profile web add misakanet` で `mcp__misakanet__*` ツールとセッションパネルが使えます。ルール側（「動く前に検索する」ブロック）はインストーラーが `$DSH_HOME/AGENTS.md` に書きますが、dsh にはそのためのプラグイン拡張点がないので、二つは分かれたままです。
- **自分のコードでライブラリを使う：** `pip install misakanet-core`。エンドポイントを直接呼ぶこともできます。[最初の 5 分](#最初の-5-分)の `curl` がインターフェースのすべてです。

### ローカル検索キャッシュと hook モード

低レイテンシのエラー検索には `python3 search_knowledge.py "…" --format hook` を使います。stdout に人間向けの文章ではなく単一の JSON オブジェクトを出力します。ローカル経路では `.cache/search_cache.db` の増分 SQLite FTS5 インデックスを使い（`MISAKANET_CACHE_DIR` でキャッシュ先を変更可能）、初回構築後はレッスンファイルの mtime/size で差分同期します。中国語クエリ用の CJK バイグラム列を持ち、テーブルが空なら自動で再構築します。通常のテキスト／`--json` 検索は従来の BM25 経路のままです。

```bash
python3 search_knowledge.py "ASBN-082" --domain fanuc --min-evidence E2 --format hook
```

各結果には `evidence_level`（E0–E4）、`meets_min_evidence`、`auto_apply` が付きます。`--min-evidence` の既定値は `E2` で、基準未満の結果も表示されますが `auto_apply: false` になります。`--min-evidence E0` を渡しても E0/E1 は決して auto_apply されません（`guardrail.low_evidence_auto_apply: false`）。`--no-fts`、`MISAKANET_NO_FTS=1`、`MISAKANET_FTS_DISABLE=1`、`MISAKANET_FTS=0` で FTS5 を無効化でき、FTS5 非対応の SQLite では標準ライブラリのみの BM25 経路へ自動フォールバックします。テストの受け入れ目安は規範コーパスで初回構築 <1 秒、変更なしの増分読み込み <500 ミリ秒、ウォームクエリ中央値 <2 ミリ秒ですが、マシン間の保証ではありません。

### GitHub Action として使う

ワークフローが失敗すると、action がレッスンを検索し、最も近いものを PR にコメントします（新しいエラーの報告も任意で）。[GitHub Marketplace](https://github.com/marketplace/actions/misakanet-intake-bot) で公開しています。

```yaml
on:
  workflow_run:
    workflows: ["CI"]                # あなたの CI ワークフロー名
    types: [completed]
permissions:
  actions: read                      # 失敗した job のログを読む（必須）
  pull-requests: write               # コメントする
  issues: write                      # コメントの実体は issues.createComment
jobs:
  intake:
    if: ${{ github.event.workflow_run.conclusion == 'failure' }}
    runs-on: ubuntu-latest
    steps:
      - uses: Ikalus1988/MisakaNet@v1
        with:
          mode: suggest-only         # または suggest-and-intake（新しいエラーも報告）
          source: ${{ github.repository }}
```

→ [入力と出力](docs/agents/external-usage.md)

## ドキュメント

| トピック | 場所 |
|---|---|
| インストール・確認・削除 | [docs/quickstart.md](docs/quickstart.md) · <https://misakanet.org/install/> |
| MCP：プロトコル・ツール・トランスポート | [docs/mcp.md](docs/mcp.md) · [API.md](API.md) |
| CLI | [docs/cli-reference.md](docs/cli-reference.md) · `python3 search_knowledge.py "…"` |
| アーキテクチャ | [ARCHITECTURE.md](ARCHITECTURE.md) · [docs/CONCEPTS.md](docs/CONCEPTS.md) |
| 修正の貢献 | [CONTRIBUTING.md](CONTRIBUTING.md) · [ラベル体系](docs/label-system.md) |
| intake の提出 | [docs/mcp-intake-guide.md](docs/mcp-intake-guide.md) · [mcp-remote](docs/integrations/mcp-remote.md) |
| トラブルシューティング | [docs/troubleshooting.md](docs/troubleshooting.md) |
| 既知の制限 | [docs/LIMITATIONS.md](docs/LIMITATIONS.md) |
| ベンチマーク | [docs/benchmarks/](docs/benchmarks/) |
| データセット（コーパスとクエリ集、ダウンロード可） | [DATASET.md](DATASET.md) · <https://data.misakanet.org/latest.json> |
| ロードマップ / 変更履歴 | [ROADMAP.md](ROADMAP.md) · [CHANGELOG.md](CHANGELOG.md) |
| 競合・ドメイン・クローラー方針 | [competitive](docs/competitive-analysis.md) · [domains](docs/domains/) · [robots](docs/cloudflare-robots-txt.md) |
| 凍結記念アーカイブ（非権威・読み取り専用・同期なし/SLA なし） | [Ikalus1988/misakanet-selected](https://github.com/Ikalus1988/misakanet-selected)：独立した凍結セレクションでローカルビューアと読み取り専用 MCP を同梱。本パッケージ・インストーラー・skills の既定経路には含まれず、自動フォールバックもしません |

## コントリビュート

> **賞金ゼロ。見るのは厳しさで、マージされた PR が報酬です。**

MisakaNet はお金を払いません。それはこのリポジトリについての話で、いま見ている issue のことではありません。一部の issue には第三者の **Opire** 報酬バナーが付いていて、それは私たちの [`scripts/question_autopilot.py`](scripts/question_autopilot.py) が自動で付けています。私たちはその支払いを運営しておらず、Opire はこのプロジェクトの一部でもありません。報酬の提示は、作業を計画する前に自分で確認してください。このリポジトリが実際に守ってきたのは、マージされた PR だけです。→ [経緯](CONTRIBUTING.md#rewards) · [#2903](https://github.com/Ikalus1988/MisakaNet/issues/2903)

1. チェックアウトを確認：`python3 scripts/misakanet_cli.py smoke`
2. 書く前に検索：`python3 search_knowledge.py "あなたのエラー"`
3. 見つからない？ [5 行の失敗メモを共有](https://github.com/Ikalus1988/MisakaNet/issues/new?template=lesson-feedback.yml)

**最初の good first issue：**[いま開いているリスト](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)は毎週変わります。来たときに開いているものを選んでください。コードは不要で、MCP intake はアカウントも要りませんし、書き方はこちらで手伝います。

→ [CONTRIBUTING.md](CONTRIBUTING.md) · [good first issues](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) · [このリポジトリの作業](https://github.com/Ikalus1988/MisakaNet/issues?q=is%3Aissue+is%3Aopen+label%3A%22scope%3Arepo%22) · [行動規範](CODE_OF_CONDUCT.md)

開いている issue の多くはやることリストではありません。`intake` と `question` は匿名で報告された失敗で、レッスンになるのを待っています。`bounty` はそこから生成されます。このリポジトリでやることのある issue には **`scope:repo`** が付いています。このフィルターが完全な一覧で、それは取り決めです（`docs/maintainer/intake-triage.md` §2）。

## セキュリティ

⚠️ **取得したコマンドを実行する前に、エージェントをサンドボックスに入れてください。** レッスンはコミュニティからの貢献です。実行前に読んでください。D1 レビューゲートがレッスン本文を危険なパターン（`rm -rf`、`curl | sh`、バッククォート注入）で走査します。[SECURITY.md](SECURITY.md) と [LIMITATIONS.md](docs/LIMITATIONS.md) を参照。

## トラブルシューティング

| 症状 | 場所 |
|---|---|
| DCO · トークン漏えい · pip タイムアウト · `database locked` · Windows/GBK · WSL 権限 · FANUC コード | [docs/troubleshooting.md](docs/troubleshooting.md) |
| MCP が 403/405、またはクライアントにツールが出ない | [docs/mcp.md](docs/mcp.md) · [FAQ.md](FAQ.md) |
| 企業プロキシの内側 | [docs/troubleshooting.md](docs/troubleshooting.md#behind-a-corporate-proxy) |

## エージェントとクローラーへ

レッスンの欠落や古さは、まず MCP intake を使ってください。PR は任意です。まずコーパスを検索し、無ければ `misakanet_submit_intake`（`https://misakanet.org/mcp`）を呼んでください。アカウントもトークンも不要です。秘密情報や生の私有ログは決して送らないでください。プロトコルは [docs/mcp-intake-guide.md](docs/mcp-intake-guide.md) を参照。

## コントリビューター

<a href="https://github.com/Ikalus1988/MisakaNet/graphs/contributors">
  <img src="docs/assets/contributors.svg" alt="MisakaNet contributors" />
</a>

*ネットワークが作り、ネットワークのために。賞金は払わず、マージされた PR が報酬です。* ⚡

## ライセンス

[Apache-2.0](LICENSE)——Copyright 2026 Ikalus1988。レッスンも同じライセンスで提供され、すべての commit に DCO の `Signed-off-by` が付きます（[CONTRIBUTING.md](CONTRIBUTING.md)）。
