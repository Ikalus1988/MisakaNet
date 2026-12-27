---
domain: "python"
title: "Python argparse: parse_args() fails with unrecognized arguments on intermixed positional and optional arguments"
tags:
  - "python"
  - "argparse"
  - "cli"
  - "parse-intermixed-args"
  - "unrecognized-arguments"
status: "published"
evidence_level: "E1"
provenance:
  source: "claude-code"
  issue: "#6914"
summary_plain: "Use parse_intermixed_args() instead of parse_args() when variable positional arguments are intermixed with options."
trigger: "argparse parse_args unrecognized arguments intermixed positional option parse_intermixed_args"
verify: "python -c \"import argparse; p=argparse.ArgumentParser(); p.add_argument('pos', nargs='*'); p.add_argument('--f'); print(p.parse_intermixed_args(['A','--f','X','B']))\""
---

# Python argparse: parse_args() fails with unrecognized arguments on intermixed positional and optional arguments

## Problem

Invoking a Python CLI with variable positional arguments (`[pos ...]`) intermixed with an option that takes a value—for example `python app.py ALPHA --opt val BETA`—fails with:

```text
error: unrecognized arguments: BETA
```

The process exits with code `2`. However, placing all positional arguments before the option (`python app.py ALPHA BETA --opt val`) parses without error.

## Root Cause

`argparse.ArgumentParser.parse_args()` uses non-intermixed parsing by default. When a positional argument is followed by an option with a value and then another positional argument, `parse_args()` stops consuming positional arguments at the option and rejects the trailing positional argument as `unrecognized arguments`.

This specifically affects variable positional arguments (`nargs='*'` or `nargs='+'`), which are intended to absorb multiple positional values. For tools with only a single required positional argument or `nargs='?'`, rejecting extra positional arguments is expected behavior.

## Solution

Replace `parser.parse_args()` with `parser.parse_intermixed_args()` (available since Python 3.7):

```python
import argparse

parser = argparse.ArgumentParser()
parser.add_argument("pos", nargs="*")
parser.add_argument("--opt")

# Before: fails on ['ALPHA', '--opt', 'val', 'BETA']
# args = parser.parse_args()

# After: supports intermixed positional and optional arguments
args = parser.parse_intermixed_args()
```

`parse_intermixed_args()` is a superset for non-intermixed invocations, so existing calls such as `ALPHA BETA --opt val` produce the exact same result.

## Verification

Run the following command to confirm `parse_intermixed_args()` parses intermixed arguments while `parse_args()` rejects them:

```bash
python -c "import argparse; p = argparse.ArgumentParser(); p.add_argument('pos', nargs='*'); p.add_argument('--f'); print(p.parse_intermixed_args(['A', '--f', 'X', 'B']))"
```

Expected output: `Namespace(pos=['A', 'B'], f='X')` (exit code `0`). Calling `p.parse_args(['A', '--f', 'X', 'B'])` exits with code `2` and `error: unrecognized arguments: B`.
