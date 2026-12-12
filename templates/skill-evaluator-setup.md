<!--
  This is a reusable comment template for the MisakaNet bounty questions
  about installing and verifying NVIDIA SkillEvaluator on Alpine Linux.
  Copy the content below into the comment thread of the relevant issue.
-->

# NVIDIA SkillEvaluator – Alpine Linux Installation & Verification

> **Prerequisites**
> - An Alpine Linux system (v3.20 or later) with `apk` package manager.
> - A working NVIDIA GPU and the official NVIDIA driver installed.
> - `curl` or `wget` for downloading the SkillEvaluator package.
> - Sudo privileges (or root access).

## 1. Install the NVIDIA driver

```bash
# Update the package index
sudo apk update

# Install the NVIDIA driver (replace <driver-version> with the desired one)
# For example, to install driver 535.54.03:
sudo apk add nvidia-driver-535.54.03

# Verify the driver is loaded
lsmod | grep nvidia
```

> **Tip:** If you are using a custom kernel or a different driver version, adjust the package name accordingly.

## 2. Install the SkillEvaluator package

The SkillEvaluator is distributed as a `.tar.gz` archive. Download the latest release from the official GitHub releases page:

```bash
# Create a directory for the package
mkdir -p ~/skill-evaluator
cd ~/skill-evaluator

# Download the latest release (replace <tag> with the actual tag, e.g., v1.2.3)
curl -L https://github.com/NVIDIA/SkillEvaluator/releases/download/<tag>/SkillEvaluator-<tag>.tar.gz -o SkillEvaluator.tar.gz

# Extract the archive
tar -xzf SkillEvaluator.tar.gz
```

> **Screenshot placeholder** – Add a screenshot of the extracted directory structure here.

## 3. Verify the installation

### 3.1. Check the binary

```bash
# The main executable should be in the `bin` directory
ls -l bin/skill-evaluator
```

You should see an executable file named `skill-evaluator`.

### 3.2. Run a quick self‑check

```bash
# Execute the self‑check command
./bin/skill-evaluator --self-check
```

The output should resemble:

```
[INFO] NVIDIA SkillEvaluator v<version>
[INFO] GPU detected: <GPU model>
[INFO] Self‑check passed: All dependencies satisfied.
```

> **Screenshot placeholder** – Add a screenshot of the self‑check output here.

## 4. Verify installed skill directories

SkillEvaluator expects skill modules to be placed under `/opt/skill-evaluator/skills`. To confirm that all expected directories are present:

```bash
# List the skill directories
ls -d /opt/skill-evaluator/skills/*
```

You should see a list of directories, one per skill, e.g.:

```
/opt/skill-evaluator/skills/skill_a
/opt/skill-evaluator/skills/skill_b
/opt/skill-evaluator/skills/skill_c
```

If any directories are missing, copy the corresponding skill package from the extracted archive:

```bash
sudo cp -r ~/skill-evaluator/skills/* /opt/skill-evaluator/skills/
```

## 5. Troubleshooting

| Symptom | Likely Cause | Fix |
|---------|--------------|-----|
| `nvidia-smi` reports no GPU | Driver not loaded | Re‑install driver, ensure `nvidia` module is loaded (`modprobe nvidia`). |
| `skill-evaluator: command not found` | Binary not in PATH | Add `~/skill-evaluator/bin` to `PATH` or run with full path. |
| Self‑check fails with missing libraries | Dependencies missing | Install required packages (`libc`, `libstdc++`, etc.) via `apk add`. |
| Skill directories missing | Extraction failed | Re‑download and re‑extract the archive. |

## 6. Final sanity check

Run a simple skill evaluation to ensure everything works end‑to‑end:

```bash
./bin/skill-evaluator --run-sample
```

You should see output indicating the skill was executed successfully.

---

**If you encounter any issues not covered above, please provide the exact error messages and logs so we can assist further.**
