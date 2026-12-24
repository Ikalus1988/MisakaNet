# DCO Commit Sign-off Quickstart for Windows Contributors

This guide helps Windows contributors resolve **Developer Certificate of Origin (DCO)** failures on their pull requests.

## ❓ What is the DCO failure?

MisakaNet enforces the Developer Certificate of Origin (DCO) to ensure all code contributions are legally authorized. Every commit in your Pull Request must contain a `Signed-off-by:` line at the bottom of the commit message matching the git commit author's name and email.

If your PR shows a failed DCO check, it is usually because you didn't commit with the `--signoff` (or `-s`) flag.

---

## 🕒 "Required DCO context missing" — is that the same as a DCO failure?

No. `dco-context-watch.yml` opens a tracking issue titled **"Required DCO context missing on a pull
request"** when an open PR's head commit carries no `DCO / Signed-off-by` check run. That does **not**
always mean your commits are unsigned.

The DCO verdict is the **job name** of the `dco` job in `pr-checks.yml`, so it only appears once that
`pull_request` workflow has actually run. GitHub can **hold** that workflow instead of running it:

* **First-time contributor** — a maintainer has to approve the run first; until then it sits at
  `conclusion: action_required`, publishes **no** check run, and the head looks empty.
* **Environment / deployment protection** — the job waits as `status: waiting` / `pending`.
* **Queued behind such an approval** — `status: requested`.

A **held** run is not a missing DCO context: the check is on its way, it is only waiting to be
allowed to run. Since issue **#6871** the watcher reads the `pr-checks.yml` run's own state and lists
held PRs separately ("held, not missing"), so they are **not** reported as missing. The only
remaining false alarm is a branch pushed with `GITHUB_TOKEN` rather than a PAT: GitHub creates **no
workflow run at all**, so nothing is held and nothing is produced — re-push with a PAT.

**What to do:** if your DCO check is missing but your PR is held, ask a maintainer to approve the
pending run (same-repo branches only — fork PRs stay held on purpose). If the check ran and is red,
that is a real sign-off failure — use the fix commands below.

---

## 🚀 Copy-Paste Fix Commands for Windows

To fix existing commits that failed the DCO check, open your terminal (Git Bash, Command Prompt, or PowerShell) in your repository directory and run the following commands:

### 1. For the most recent commit

If you only need to sign off your **latest** commit:

```bash
# Add the sign-off trailer to the last commit
git commit --amend --signoff --no-edit

# Force-push to update your Pull Request
git push --force-with-lease
```

### 2. For multiple commits

If you need to sign off **multiple** commits in your branch, you can perform an interactive rebase:

```bash
# Start an interactive rebase for the last N commits (replace N with your number of commits)
git rebase -i HEAD~N
```

In the editor that opens:
1. Change `pick` to `edit` (or `e`) for all the commits you need to sign off.
2. Save and exit the editor.
3. For each commit, Git will pause. Run the following:
   ```bash
   git commit --amend --signoff --no-edit
   git rebase --continue
   ```
4. Once completed, force push:
   ```bash
   git push --force-with-lease
   ```

---

## 🛠️ Configure Git on Windows to Auto-Sign (Optional)

You can configure Git on Windows to automatically sign off or template your commit messages:

### Set up Git Identity
Ensure your name and email are configured correctly (this email must match the one in your `Signed-off-by:` line):

```bash
git config --global user.name "Your Real Name"
git config --global user.email "your.email@example.com"
```

### Always Use the `-s` Flag
Remember to append `-s` whenever you make a commit:
```bash
git commit -s -m "docs: add Windows DCO quickstart"
```
