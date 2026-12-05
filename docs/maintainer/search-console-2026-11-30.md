# What people actually typed to reach this site (Search Console, 28 days to 2026-12-03)

> Read on 2026-12-05, the first pull since `scripts/gsc_pull.py` was written on 2026-10-27. It had
> no caller until then, so **this is the first time this data has been read at all.**

The headline is not the traffic — 139 queries, 1,379 impressions, **4 clicks** in 28 days is small in
every direction. The headline is the **shape**, because it says what kind of first impression this
site makes, and that decides what is worth writing next.

## 1. Most of the search traffic is not looking for failure lessons

| bucket | impressions | share |
|---|---:|---:|
| generic developer queries (`docker compose networks`, `gh auth login --web --git-protocol https`) | 702 | **50.9%** |
| the project's own name (`misaka network`, `misakanet`) | 334 | 24.2% |
| everything else | 343 | 24.9% |

And of the 139 queries, **20 have a failure-shaped word in them** (`error`, `timeout`, `failed`,
`报错`…) — together **3.3% of impressions**.

The single largest entry:

```
503 imp   0 clk   pos 5.5   docker compose networks
```

One page (`/lessons/docker-compose-basics/`) ranks **5th** for a broad, high-volume query, and earns
zero clicks. That is 36% of all impressions on this property pointing at a page that is on the first
page of Google and still not chosen.

## 2. What that means, stated plainly

The corpus is 1,236 lessons about **specific failures** — `sqlite3.OperationalError: database is
locked`, `gbk codec can't decode`. The queries that reach the site are mostly **not that**. Two
different explanations fit, and they call for different work:

* **The landing page is not winning the click it is shown.** Rank 5.5 with 0 clicks is a
  title/snippet problem, not a ranking problem. This is cheap to test: change the `<title>` and
  description of the page that ranks, and watch CTR on the same impressions.
* **The corpus ranks for its topic, not its subject.** `docker compose networks` is a tutorial query;
  a lesson about a Docker networking *failure* is the wrong document to win it. If that is what the
  page is, the impression is a distraction and the honest move is to stop chasing it.

Nothing here says how many of the 4 clicks came from a human. Nothing here is a demand signal: 503
impressions of a tutorial query is Google testing a page, not 503 people asking.

## 3. The index numbers moved, and the number that moved most is the one to watch

| | 2026-11-23 | 2026-11-30 |
|---|---:|---:|
| indexed | 555 | **692** |
| crawled, not indexed | **154** | **406** |

#5971 (2026-11-29) took orphan pages from 573 to 0. The next reading shows indexing up 137 — the fix
worked. It also shows `crawled_not_indexed` up 252: the crawler now reaches pages it never could and
judges 406 of them not worth indexing. That is a **content** verdict rather than a linking one, and
it is a different problem from the one #5971 closed.

The 154 that this repository has been tracking since #5971 was the *pre-fix* sample, not the steady
state. Anything aimed at "get crawled_not_indexed back under 154" is aimed at a number that stopped
existing the moment the graph opened.

## 4. What is worth doing with this

Ordered by how cheaply the claim can be falsified:

1. **The 0-click, rank-5 page.** Pick the one page that ranks on page one, change only its title and
   description, and read CTR again in 14 days on the same impressions. One file, one measurement.
2. **Stop ranking for tutorial queries, if that is what is happening.** Check whether
   `/lessons/docker-compose-basics/` is a failure lesson or a tutorial. If it is a tutorial, the 503
   impressions are not a win and the page should say what it is for.
3. **Do not chase `crawled_not_indexed` back to 154.** That number is now measuring the post-#5971
   site. The question is why 406 of 692+406 pages are judged thin — a content question with no
   cheap answer, and not the same work as linking.

Not on this list, deliberately: adding meta cards to more pages (they cannot change a search
ranking), and translating the README into more languages (the queries above are 50.9% generic English
and the corpus is 691 CJK / 585 Latin — a fifth README does not meet either population).

## How to read this again

```bash
python3 scripts/gsc_pull.py --oauth-credentials .cache/misakanet/gsc-oauth.json \
    --days 28 --dimension query
```

The output lands in `data/gsc/` and is **git-ignored on purpose** — a weekly series of dated snapshots
is the shape that doubles the repository and adds no measurement. Re-read it, then update this file
by hand: the file is the record, the snapshots are scratch.

The coverage figures (`indexed` / `crawled_not_indexed`) are **not** in the API. They are in the
Search Console UI, and `scripts/seo_baseline.py` records them.
