# Search Console reading — 2026-12-25 (28 days to 2026-12-23)

> Pulled with the repo's own `scripts/gsc_pull.py` after re-authorizing the Search Console
> OAuth credential (the stored refresh token had expired: `invalid_grant`, Dec 16 → Dec 25).
> Window: **2026-11-26 → 2026-12-23**, `dataState=final`.
>
> Two dimensions were pulled **without the 200-row cap**: `page` (612 rows) and `query`
> (266 rows). Query rows undercount because Google withholds low-volume queries; page rows are
> the closer ground truth. URL Inspection API was then used on the top 20 pages to check
> coverage and crawl freshness.

## 1. Headline

| dimension | rows | clicks | impressions | CTR |
|---|---:|---:|---:|---:|
| `page` | 612 | 50 | 15,765 | 0.32% |
| `query` | 266 | 11 | 7,046 | 0.16% |

`docker compose networks` alone accounts for **5,631 of 7,046** query-dimension impressions
(80%), and **5,723 of 15,765** page-dimension impressions land on
`/lessons/docker-compose-basics/` — with **zero clicks** at average position **5.3**.

But the more important finding is that this traffic **ended on 2026-12-10**, five days before
the 2026-12-16 title/description experiment was merged. And Google has **not recrawled** the
page since 2026-11-30, so the experiment has not even been seen yet.

## 2. The docker-compose spike is gone — and it was not the title change

Daily impressions for `/lessons/docker-compose-basics/` (page dimension):

```
2026-12-01    17    2026-12-07   506    2026-12-13     0
2026-12-02    84    2026-12-08   474    2026-12-14     0
2026-12-03   413    2026-12-09   497    2026-12-15     0
2026-12-04  1285    2026-12-10    74    2026-12-16     0
2026-12-05  1331    2026-12-11     0    2026-12-17     0
2026-12-06  1042    2026-12-12     0    2026-12-18     0
```

- The query `docker compose networks` has the identical shape: 5,631 impressions over the
  28-day window, all Dec 3–10, **zero from Dec 11 onward**.
- The SEO override (`seo_title` / `seo_description`) landed **2026-12-16** (#6761). The drop
  started **2026-12-11**, five days earlier, so the title change cannot be its cause.
- URL Inspection for the page on 2026-12-25:
  - verdict `PASS`, coverageState `Submitted and indexed`
  - `lastCrawlTime: 2026-11-30T23:33:57Z` — **before** the Dec 16 change
  - Google/user canonical both `https://misakanet.org/lessons/docker-compose-basics/`
  - robots ALLOWED, indexing ALLOWED, breadcrumb rich result PASS.

So the 5.6k impressions were a short, single-query tutorial-intent spike that Google stopped
showing — exactly the "Google testing a page, not 503 people asking" caveat in
`search-console-2026-11-30.md` §2, now with a resolution. The 0-click-at-position-5 problem
was real while it lasted, but **the title/description experiment cannot be judged until the
page is recrawled**.

## 3. The other SEO override is also waiting for a recrawl

`chinese-powershell-5-1-script-saved-as-utf-8-without-bom-is.md` received its intent-matching
meta on **2026-12-22** (#6864). Its top-page row is 730 impressions / 0 clicks / pos 6.3 over
the 28 days, and URL Inspection says `lastCrawlTime: 2026-11-21` — again before the change.

Top 20 pages all report `Submitted and indexed`; crawl dates range **2026-10-30 → 2026-12-24**.
Freshness, not indexability, is the constraint on both experiments.

## 4. What the rest of the site gets

Without the docker spike, the site still receives roughly 160–340 impressions/day through
Dec 20, then **28 / 25 / 28** on Dec 21–23 (site-wide, all queries). The 28-day top pages:

| page | imp | clk | pos |
|---|---:|---:|---:|
| docker-compose-basics | 5,723 | 0 | 5.3 |
| chinese-powershell-51…gbk | 730 | 0 | 6.3 |
| gh-auth-login-times-out… | 729 | 5 | 8.7 |
| `/` | 512 | 4 | 8.9 |
| powershell-51-decodes-bom-less… | 457 | 0 | 8.5 |
| powershell-51-bom-less…ansi… | 316 | 0 | 5.7 |
| nodejs-built-in-zstd… | 294 | 2 | 5.8 |
| v100-strata-moe… | 215 | 1 | 9.0 |
| alembic-upgrade-fails… | 184 | 0 | 17.3 |
| yt-dlp-cannot-download-bilibili… | 174 | 5 | 8.5 |

Every page above that ranks ~5–9 with **0 clicks** (docker-compose, both PowerShell pages,
alembic via low position) is a snippet/title candidate; the two pages that already received
overrides are not yet recrawled. Do not batch-apply `seo_title` before a recrawl read.

## 5. What to do next

1. **Request indexing** for
   `/lessons/docker-compose-basics/` and
   `/lessons/chinese-powershell-5-1-script-saved-as-utf-8-without-bom-is/` in Search Console
   (URL Inspection → Request indexing), then poll URL Inspection API until `lastCrawlTime`
   moves past Dec 16 / Dec 22. Start the 14-day CTR clock from **the recrawl date**, not the
   merge date.
2. **Re-pull page + query** data once the recrawl lands, compare the same query set / page
   CTR. The earlier baseline in `search-console-2026-11-30.md` is still the right pre-change
   reference for snippet questions; ignore the disappeared docker spike when computing trend.
3. **Watch the Dec 21–23 drop** (28/25/28 impressions/day site-wide vs ~200–300 before). If it
   persists in the next reading (7-day rolling), it is a separate traffic/indexing question
   from the title experiments; do not attribute it to the meta changes.
4. **Coverage baseline (Page indexing, UI reading 2026-12-25; GSC data updated 2026-12-21):**
   **Indexed 1,180** (was 1,150 on 2026-12-11, +30), **Not indexed 404** (was 405),
   of which **crawled — not indexed 163** (was 167, −4). Full breakdown: redirect 188,
   noindex 19, 404 16, robots 11, soft 404 3, alternate/canonical 2, other 4xx 1,
   duplicate 1 (the last four non-primary buckets are folded into `other: 23`).
   Recorded with `scripts/seo_baseline.py --indexed 1180 --crawled-not-indexed 163`
   (`measured_on: 2026-12-25`).
5. **URL Inspection after the two Request indexing clicks** still shows the old
   `lastCrawlTime` (2026-11-30 / 2026-11-21) as of this reading; re-check in a few days
   before reading the CTR experiment.

## How to read this again

```bash
python3 scripts/gsc_pull.py --oauth-credentials .cache/misakanet/gsc-oauth.json \
    --days 28 --dimension page
python3 scripts/gsc_pull.py --oauth-credentials .cache/misakanet/gsc-oauth.json \
    --days 28 --dimension query
```

The script asks for `rowLimit: 200`; for a full page/query table, a one-off call with a larger
`rowLimit` (25000) is needed, as done for this reading. The credential is a user OAuth refresh
token (scope `webmasters.readonly`), git-ignored under `.cache/misakanet/gsc-oauth.json`.
It was refreshed 2026-12-25 after the previous copy expired; if it answers `invalid_grant`
again, re-run `--login` (loopback consent) and approve.
