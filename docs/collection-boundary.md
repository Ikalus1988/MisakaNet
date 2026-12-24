# Collection boundary

What MisakaNet collects, and what a crawler may do with it. This is the reader-facing half of the
rules in [`robots.txt`](https://misakanet.org/robots.txt) and [`llms.txt`](https://misakanet.org/llms.txt);
both files are checked by CI so this page cannot silently drift from them.

## In five bullets

- **What we collect:** published failure lessons (a problem, root cause, fix and verification) and
  the public GitHub identity of the people who wrote them.
- **What we do not collect:** accounts, email addresses, private repositories, credentials, or any
  content a reader has not chosen to publish.
- **What a crawler may do:** fetch every lesson and documentation page, index it, and reuse it —
  the content signal is `ai-train=yes, search=yes, ai-input=yes`.
- **What stays closed:** the `/api/` endpoints and the `/js/` assets — behaviour and code, not answer
  content.
- **Where the rules live:** `robots.txt` for crawlers, `llms.txt` for agents, and `sitemap.xml` for URLs.

## Check it yourself

Paste this and compare the output with the block printed below it:

```bash
{ curl -s https://misakanet.org/robots.txt | grep -E '^(Sitemap:|Content-Signal:)'
  curl -s https://misakanet.org/robots.txt | grep -oE '^Disallow: [^ #]+' | sort -u; }
```

Expected output (only the lines the command prints):

```
Sitemap: https://misakanet.org/sitemap.xml
Content-Signal: ai-train=yes, search=yes, ai-input=yes
Disallow: /api/
Disallow: /js/
```

If a line above is missing from your output, this page and `robots.txt` have drifted apart — the one
failure mode `tests/test_collection_boundary_page.py` exists to catch.
