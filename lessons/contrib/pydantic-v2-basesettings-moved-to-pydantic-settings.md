---
domain: "python"
title: "Pydantic v2: PydanticImportError when importing BaseSettings from pydantic"
tags:
  - "pydantic"
  - "pydantic-v2"
  - "pydantic-settings"
  - "python"
  - "migration"
status: "draft"
evidence_level: "E2"
source: "https://docs.pydantic.dev/latest/migration/#basesettings-has-moved-to-pydantic-settings"
summary_plain: "Upgrading to Pydantic v2 breaks BaseSettings imports because it moved to the separate pydantic-settings package."
trigger: "PydanticImportError: BaseSettings has been moved to the pydantic-settings package"
verify: "python -c 'from pydantic_settings import BaseSettings; print(BaseSettings.__module__)' exits 0 and prints pydantic_settings.main"
---

# Pydantic v2: PydanticImportError when importing BaseSettings from pydantic

## Problem

Importing `BaseSettings` directly from `pydantic` after upgrading from Pydantic 1.x to Pydantic 2.x fails immediately with `PydanticImportError` (exit code 1):

```text
pydantic.errors.PydanticImportError: `BaseSettings` has been moved to the `pydantic-settings` package. See https://docs.pydantic.dev/2.0/migration/#basesettings-has-moved-to-pydantic-settings for more details.
```

**Environment**: Python 3.8–3.12, `pydantic >= 2.0.0` (upgraded from `pydantic 1.x`), Linux / macOS / Windows.

## Root Cause

In Pydantic v2, settings management (`BaseSettings` and related configuration utilities) was split out of the core `pydantic` package into a separate, optional package named `pydantic-settings`. Core `pydantic` retains a stub that raises `PydanticImportError` when `from pydantic import BaseSettings` is executed.

## Solution

### Step 1

Install the `pydantic-settings` package in your environment:

```bash
pip install pydantic-settings
```

### Step 2

Update your Python imports from `pydantic` to `pydantic_settings`:

```python
# Before (Pydantic v1)
# from pydantic import BaseSettings

# After (Pydantic v2)
from pydantic_settings import BaseSettings
```

## Verification

Run the following command to confirm `BaseSettings` imports cleanly from `pydantic_settings`:

```bash
python -c "from pydantic_settings import BaseSettings; print(BaseSettings.__module__)"
```

Expected output: `pydantic_settings.main` with exit code `0`.

## Notes

- **Source**: [Pydantic v2 Migration Guide](https://docs.pydantic.dev/latest/migration/#basesettings-has-moved-to-pydantic-settings)
- **Deduplication**: Searched `python search_knowledge.py "PydanticImportError BaseSettings pydantic-settings" --lessons` and grepped `lessons/` for `BaseSettings|PydanticImportError|pydantic-settings` (0 matches). The closest existing Pydantic lesson is `lessons/contrib/compile-interface-board-not-applied-three-boards-same-hex-pydantic-extra-ignore.md`, which covers `extra=ignore` silently dropping misspelled fields, not the v2 `BaseSettings` package split.
- **Collection**: Submitted for standing public failure collection issue #6971.
