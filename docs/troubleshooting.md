# Troubleshooting — Error Scene Index

Real errors, real fixes. No fabricated stack traces.

---

## GNU find 'Failed to restore initial working directory'

**Typical error:**
```
find: Failed to restore initial working directory
```

**Symptoms:**
- `find` command emits a warning or error when executing complex `-exec` or directory traversal commands.
- Usually triggered when permissions change or directories are removed/inaccessible during traversal.

**Fix:**
- Ensure all traversed subdirectories have correct read/execute permissions.
- Avoid running `find` across volatile or unmounted network paths.

---

## WindowsApps python.exe launcher in PowerShell

**Typical error:**
```
PowerShell cannot start the WindowsApps python.exe launcher from a local project
```

**Symptoms:**
- Running `python` in PowerShell launches the Microsoft Store app redirection stub instead of a proper Python environment.
- Permission denied or app execution alias failure.

**Fix:**
- Disable the app execution alias for python/python3 in Windows settings under "Manage app execution aliases".
- Use a full explicit path to a standard Python installation or install Python via the official installer and ensure it precedes WindowsApps in the `PATH` environment variable.

---

## Identifying actual mounted workspace path

**Symptoms:**
- Containerization, WSL, or Docker mounts obscure the true host path, causing file resolution issues.

**Fix:**
- Run `pwd -P` in Unix/WSL environments to resolve symbolic links and get the true physical path.
- Inside containers, inspect mount points using `mount` or `docker inspect` to map container paths back to the host workspace.

---

## DCO sign-off failed

**Typical error:**
```
DCO check failed
The sign-off is missing from your commits
Commit sha: abc1234 — Missing Signed-off-by line
```

**Symptoms:**
- GitHub PR blocked by DCO check
- Agent keeps amending commits but CI remains red

**MisakaNet lesson:** [dco-auto-fix-workflow](lessons/dco-auto-fix-workflow/)

**Fix:**
```bash
git commit --amend --signoff --no-edit
git push --force-with-lease
```

---

## GitHub token exposed / secret scan blocked

**Typical error:**
```
remote: error: GH013: Secret scanning found a classic PAT
remote: — https://docs.github.com/.../about-secret-scanning
```

**Symptoms:**
- Push rejected by GitHub secret scanning
- Token leaked in commit, issue comment, or log

**MisakaNet lesson:** [github-api-pr-issue-management](lessons/github-api-pr-issue-management/)

**Fix:**
1. Revoke the exposed token at https://github.com/settings/tokens
2. Remove the secret from git history: `git filter-branch` or BFG Repo-Cleaner
3. Generate a new token with minimal scopes

---

## pip install timeout

**Typical error:**
```
ERROR: Could not install packages due to an EnvironmentError:
HTTPSConnectionPool(host='pypi.org', port=443): Read timed out
```

**Symptoms:**
- `pip install` hangs for minutes then fails
- Works on one network, fails on another

**MisakaNet lesson:** [pip-install-timeout-ssl](lessons/pip-install-timeout-ssl/)

**Fix:**
```bash
pip install --timeout 120 --retries 3 <package>
# Or use mirror:
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple <package>
```

---

## database locked

**Typical error:**
```
sqlite3.OperationalError: database is locked
```

**Symptoms:**
- Agent state database can't be written
- Multiple processes accessing same SQLite file

**MisakaNet lesson:** [agent-state-database-lock](lessons/agent-state-database-lock-cleanup/)

**Fix:**
1. Check for zombie processes: `lsof <db_path>`
2. Add timeout: `sqlite3.connect(db, timeout=10)`
3. Use WAL mode: `PRAGMA journal_mode=WAL;`

---

## Feishu document cleared by API

**Typical error:**
```
Calling doc_delete_blocks_by_range with start=0 clears entire document
```

**Symptoms:**
- Feishu document becomes empty after API call
- Intended to delete one block, deleted everything

**MisakaNet lesson:** [feishu-doc-delete-blocks-by-range](lessons/feishu-doc-delete-blocks-by-range-pitfall/)

**Fix:**
- Never use `start=0` with `end=None` on delete_blocks_by_range
- Always specify explicit `start` and `end` indices
- Test with a copy first

---

## Windows Unicode / GBK crash

**Typical error:**
```
UnicodeEncodeError: 'charmap' codec can't encode character '\U0001f50d'
```

**Symptoms:**
- Python script crashes on Windows when printing emoji
- Works on Linux/Mac, fails on Windows

**MisakaNet lesson:** [python-gbk-encoding-error](lessons/python-gbk-encoding-error/)

**Fix:**
```bash
# Option 1: Python UTF-8 mode
python3 -X utf8 script.py

# Option 2: Environment variable
set PYTHONUTF8=1  # Windows cmd
$env:PYTHONUTF8=1  # PowerShell
```

---

## WSL permission denied

**Typical error:**
```
Permission denied: '/mnt/c/Users/...'
```

**Symptoms:**
- Can't write to Windows filesystem from WSL
- chmod doesn't work on NTFS

**MisakaNet lesson:** [wsl-permission-ntfs-fix](lessons/permission-denied-fix/)

**Fix:**
- Store project files in WSL filesystem (`~/`) not `/mnt/c/`
- Or edit `/etc/wsl.conf`: `[automount]\noptions = "metadata"`

---

## FANUC error codes

**Typical error:**
```
INTP-102: Detect joint OLP whitespace
KL-1086: Line number, not error code
```

**MisakaNet lessons:**
- [fanuc-intp-102](lessons/fanuc-intp-102-detect-joint-olp-whitespace/)
- [fanuc-kl-1086](lessons/fanuc-kl-1086-is-line-number-not-error-code/)

---

## MCP server not discovered by Claude/Cursor

**Typical error:**
```
No MCP server "misakanet" found
```

**Fix:**
1. Verify path is absolute in config
2. Run `python3 scripts/mcp_server.py --help` to test
3. Restart Claude Desktop / Cursor after config change

See [MCP Quickstart](mcp-quickstart.md).

---

## Agent loops debugging same issue

**Symptoms:**
- Agent keeps retrying the same fix
- Progress bar stuck, same error repeated

**Root cause:** Agent doesn't have access to failure memory.

**Fix:** Connect MisakaNet via MCP so agent can search before retrying.

See [MCP Quickstart](mcp-quickstart.md).


---

## FAQ for new contributors

Common onboarding failures, written as symptom → cause → fix.

### Search returns nothing

- **Symptom:** `python3 search_knowledge.py "something"` exits with no useful hits, or only low-confidence noise.
- **Cause:** Query is too vague, wrong language filter, missing local index deps, or the lesson corpus was not pulled.
- **Fix:**
  1. `git pull --ff-only`
  2. Install the engine: `pip install misakanet-core`
  3. Retry with a concrete error string, e.g. `python3 search_knowledge.py "DCO sign-off" --top=5`
  4. If still empty, try broader matching: `python3 search_knowledge.py "timeout" --broad --top=10`
  5. Confirm you are in the repo root (the CLI searches relative to the MisakaNet checkout)

### Lesson not found after adding

- **Symptom:** You added a markdown lesson under `lessons/`, but search still cannot find it.
- **Cause:** Search only indexes published lesson content in the current checkout; drafts, wrong path, missing frontmatter, or uncommitted files may not surface as expected.
- **Fix:**
  1. Put contributor lessons under `lessons/contrib/`
  2. Ensure frontmatter includes at least `title`, `domain`, `tags`, and a clear problem/solution body
  3. Commit the file in your working tree (or open the PR that contains it)
  4. Re-run search from repo root: `python3 search_knowledge.py "<unique phrase from your title>" --top=5`
  5. If contributing via API helper, re-check the generated path from `scripts/queue_lesson.py`

### DCO check fails

- **Symptom:** PR is blocked with `DCO check failed` / missing `Signed-off-by`.
- **Cause:** One or more commits lack a `Signed-off-by: Name <email>` trailer.
- **Fix:**
  ```bash
  # single commit
  git commit --amend --signoff --no-edit
  git push --force-with-lease

  # multiple commits on your branch
  git rebase HEAD~N --signoff   # replace N with commit count
  git push --force-with-lease
  ```
  On Windows, also see [docs/dco-windows.md](dco-windows.md).

### Quality score too low

- **Symptom:** Lesson is flagged `needs-review`, or quality tooling reports a low score.
- **Cause:** Missing root-cause detail, weak verification steps, or thin environment coverage.
- **Fix:** Improve the three weighted dimensions in [docs/quality-score.md](quality-score.md):
  1. **Root cause clarity** — state the exact error + why it happened
  2. **Verification completeness** — add executable commands and expected output under `## Verification`
  3. **Domain coverage** — note OS/runtime variants or edge cases
  4. Re-score with `python3 search_knowledge.py --score --top=5` if telemetry is available

### Windows encoding errors

- **Symptom:** `UnicodeEncodeError: 'charmap' codec can't encode character ...` when printing search results or emoji.
- **Cause:** Windows console defaults to a legacy code page (often GBK/cp936) instead of UTF-8.
- **Fix:**
  ```bash
  # PowerShell
  $env:PYTHONUTF8=1
  python3 search_knowledge.py "DCO"

  # cmd
  set PYTHONUTF8=1
  python3 search_knowledge.py "DCO"

  # or force UTF-8 mode
  python3 -X utf8 search_knowledge.py "DCO"
  ```
  Related detail: [docs/dco-windows.md](dco-windows.md) and the Windows Unicode section above.

---

_Moved here from the README (2026-09-20) — the README now indexes the error scenes instead of
carrying them._

## Behind a corporate proxy

If you're behind a corporate firewall, set `HTTPS_PROXY` or `HTTP_PROXY` environment variables:

```bash
# Linux/macOS
export HTTPS_PROXY=http://proxy.corp.com:8080
export HTTP_PROXY=http://proxy.corp.com:8080

# Windows (PowerShell)
$env:HTTPS_PROXY = "http://proxy.corp.com:8080"
$env:HTTP_PROXY = "http://proxy.corp.com:8080"
```
