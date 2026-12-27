# CLI User-Agent / version headers: stop reporting `dev` (2026-12-27)

The PyPI-installed `misakanet` CLI sent `User-Agent: misakanet-cli/dev` on every remote MCP call:
`misakanet/remote.py` read `MISAKANET_CLI_VERSION` with a `dev` default, and nothing in the
repository ever set that environment variable. The worker derives its client label from the
`User-Agent` (and stores `client_version` from `X-MisakaNet-Version`), so every pip CLI user landed
in the same client bucket and `client_version` was always empty.

## The fix

`misakanet/remote.py` now resolves the reported version in this order:

1. `MISAKANET_CLI_VERSION` — still an override for local builds and tests;
2. `importlib.metadata.version("misakanet")` — the installed distribution version (the normal
   `pip install` path);
3. `misakanet.__version__` — optional fallback for source-run packages that expose it;
4. `"dev"` — only when none of the above exists.

Every `tools/call` request now carries:

- `User-Agent: misakanet-cli/<version>`;
- `X-MisakaNet-Agent: misakanet-cli`;
- `X-MisakaNet-Version: <version>`.

The header names match the worker's existing parsing in `workers/register-proxy-sw.js`
(`X-MisakaNet-Agent` → `agent`, `X-MisakaNet-Version` → `client_version`); no worker change was
made. Both values remain self-declared analytics hints, never identity or authorization inputs.

## Regression coverage

`tests/test_cli_remote_surface.py` asserts that the default request reports the installed package
version (not `dev`) in both the UA and `X-MisakaNet-Version`, includes `X-MisakaNet-Agent`, and that
`MISAKANET_CLI_VERSION` still overrides all three.
