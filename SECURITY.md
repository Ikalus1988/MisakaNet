# Security Policy

## Supported Versions

| Version | Supported |
|---------|-----------|
| v4.x    | ✅ Active development |
| < 4.0   | ❌ Unsupported |

The current major line (`v4.x`) receives security fixes. Releases before `4.0` are no longer
supported and will not receive patches; please upgrade to the latest `v4.x` release.

## Security Advisories

Published security advisories for this repository are listed at:

- <https://github.com/Ikalus1988/MisakaNet/security/advisories>

This index is the authoritative source for which advisories exist and what they cover. It does
**not** imply that any particular advisory has a CVE assigned or has been closed — check each
advisory for its own status.

## Reporting a Vulnerability

If you discover a security vulnerability in Misaka Network, please report it:

1. **Privately, for anything exploitable** — [GitHub Security Advisories](https://github.com/Ikalus1988/MisakaNet/security/advisories/new)
   (private vulnerability reporting is enabled on this repository; the report stays between you and
   the maintainer until an advisory is published).
2. **In the open, for non-critical issues** — a GitHub issue with the `security` label.

The machine-readable version of this page is served at
<https://misakanet.org/.well-known/security.txt> (source: `docs/.well-known/security.txt`), with the
same two contact channels, an `Expires` date and this policy's URL.

We will acknowledge receipt within 48 hours and provide an estimated timeline for a fix.

## Known Security Notes

### Content-Security-Policy: where it is, and where it is not

`_headers` ships a `default-src 'none'` policy on the **521 of 532** HTML pages that
cannot execute script. Measured 2026-10-06: those pages carry no inline `on*` handler,
no executable inline `<script>`, and no `url(...)` anywhere in their inline CSS.
Because `script-src` falls through to `default-src`, script is denied on all of them.

The **eleven pages that do run script have no CSP**: `/`, `/start.html`,
`/connect.html`, `/journey/`, `/search/`, `/search/danmaku-widget.html` and
`/insights/*.html`. That is a known, accepted gap, written down because it is real:

- `docs/index.html` alone carries 47 inline `on*` handlers and an 82.9 KB inline
  `<script>`. A policy strict enough to matter would have to rewrite that markup, and
  this repository has **no browser test for the homepage**, so the rewrite could not be
  verified before shipping. Shipping an unverified rewrite to close a header gap is a
  worse outcome than leaving the gap open.
- `_headers` merges every matching rule and comma-joins a repeated header name, so a
  CSP written under `/*` cannot be relaxed for those eleven pages without shipping an
  unparseable `Content-Security-Policy: a, b`. The policy is therefore written only on
  the paths that can take it.

`tests/test_site_csp.py` keeps this honest. It fails if a page grows script *under* a
CSP rule (the policy would silently break it), if a script page appears outside the
eleven named above (the gap is growing), if a covered page reaches for a host the
policy forbids, and if the rules are deleted or loosened. Closing the remaining eleven
means adding a real browser test first and rewriting the inline handlers as
`addEventListener` second — that order is deliberate.

The homepage's text sanitizer is pinned and gated separately: DOMPurify 3.4.16 with a
recorded SRI hash in `data/external_assets.json`, checked offline on every PR and
against the live CDN weekly. See #2672, #2683 and #2730.

### Registration tokens
There is **no public PAT shipped in this repository**. Registration is handled by the Worker/MCP
`misakanet_register` endpoint (the public registration page calls the Worker API without a GitHub
token). The returned node token is a pseudonymous credential for the caller's own client:

- Reads and `misakanet_submit_intake` work anonymously; registration is optional (it raises the
  per-address burst window and gives receipts a stable pseudonym).
- Send node tokens only in the `Authorization: Bearer <token>` header; never commit them, paste
  them into issues, or put them in a `client_id`.
- Tokens expire (~30 days) and can be renewed with the same `client_id` + current token.

### What we do NOT expose
- No database credentials
- No cloud service keys
- No user passwords or personal data
- No access to other repositories

## Best Practices

- Keep node tokens in the client's own config/env and rotate them if exposed
- Review new lesson contributions for hardcoded secrets
- Use environment variables for any local credentials
