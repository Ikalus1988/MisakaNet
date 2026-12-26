"""Freshness decay model for MisakaNet lessons.

Implements quality decay over time to keep the knowledge base fresh.
Based on TeamMemory's model: protection period → decay → slow decay → tiers.

Usage:
    from misakanet.freshness import compute_freshness, FRESHNESS_TIERS

    score = compute_freshness(lesson)
    tier = get_tier(score)
"""

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from misakanet.console import force_utf8_streams

# ── Configurable decay parameters ──

DECAY_CONFIG = {
    "protection_days": 14,      # no decay for first 14 days after merge
    "decay_rate": 1.0,          # points per day after protection
    "slow_threshold": 50,       # below this, decay slows
    "slow_decay_rate": 0.5,     # points per day when below threshold
    "pin_exempt": True,         # pinned lessons don't decay
    "base_score": 100,          # starting freshness score
}

# ── Freshness tiers ──

FRESHNESS_TIERS = {
    "fresh":    {"min": 80, "badge": "🟢", "label": "Fresh"},
    "stable":   {"min": 60, "badge": "🔵", "label": "Stable"},
    "aging":    {"min": 40, "badge": "🟡", "label": "Aging"},
    "stale":    {"min": 20, "badge": "🟠", "label": "Stale"},
    "outdated": {"min": 0,  "badge": "🔴", "label": "Outdated"},
}

# ── Boost signals ──

BOOST_VALUES = {
    "was_used": 5,        # lesson used in faithfulness evaluation
    "helpful_vote": 3,    # user marked as helpful
    "maintainer_edit": 10, # updated/edited by maintainer
    "pinned": 100,        # reset to 100 (pinned)
}

# Scalars the YAML fallback is willing to un-string. Deliberately narrow (#1775): the old
# `val.strip("\"'")` turned *every* non-boolean into a string, so `weight: 5` arrived as `"5"`
# and consumers doing arithmetic silently coerced. Only plain integers and decimals convert —
# `2026-10-01`, `0755`, `v1.2` and anything with letters keep their string form.
_INT_RE = re.compile(r"-?[0-9]+$")
_FLOAT_RE = re.compile(r"-?[0-9]+\.[0-9]+$")


def _coerce_scalar(raw: str):
    """Return the value `raw` looks like: int, float, or the stripped string."""
    s = raw.strip().strip("\"'")
    digits = s.lstrip("-")
    if _INT_RE.match(s) and not (len(digits) > 1 and digits[0] == "0"):
        return int(s)
    if _FLOAT_RE.match(s):
        return float(s)
    return s


def get_tier(score: float) -> dict:
    """Get freshness tier for a score."""
    for tier_name, tier_info in FRESHNESS_TIERS.items():
        if score >= tier_info["min"]:
            return {"tier": tier_name, **tier_info}
    return {"tier": "outdated", **FRESHNESS_TIERS["outdated"]}


def _naive_utc(dt: datetime) -> datetime:
    """Normalize a datetime to naive UTC so arithmetic never mixes tz-aware/naive."""
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def parse_date(date_str: str) -> Optional[datetime]:
    """Parse date string (YYYY-MM-DD, ISO format, or legacy `... UTC`).

    Always returns a naive UTC datetime: tz-aware inputs (Z, +08:00, ` UTC`) are
    converted to UTC and stripped of tzinfo, matching the naive `datetime.now()`
    used by `compute_freshness`.
    """
    if not date_str:
        return None
    if isinstance(date_str, datetime):
        return _naive_utc(date_str)
    if not isinstance(date_str, str):
        return None
    raw = date_str.strip()
    # Legacy frontmatter uses `2026-06-10 00:00:00 UTC`; ISO uses `Z` or `+08:00`.
    if raw.endswith(" UTC"):
        raw = raw[:-4].rstrip() + "+00:00"
    elif raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    # Try ISO format as-is, then with fractional seconds stripped (old fallback).
    for candidate in (raw, raw.split(".")[0]):
        try:
            return _naive_utc(datetime.fromisoformat(candidate))
        except (ValueError, TypeError):
            pass
    # Fallback: plain date format.
    try:
        return _naive_utc(datetime.strptime(raw.split(".")[0], "%Y-%m-%d"))
    except ValueError:
        pass
    return None


def compute_freshness(
    lesson: dict,
    config: Optional[dict] = None,
    today: Optional[datetime] = None,
) -> dict:
    """Compute freshness score for a lesson.

    Args:
        lesson: Lesson dict with frontmatter fields
        config: Override DECAY_CONFIG defaults
        today: Override current date (for testing)

    Returns:
        dict with score, tier, days_since_merge, is_pinned, boosts_applied
    """
    cfg = {**DECAY_CONFIG, **(config or {})}
    today = _naive_utc(today) if today else datetime.now()

    # Check if pinned
    is_pinned = lesson.get("pinned", False) or lesson.get("pin", False)
    if is_pinned and cfg["pin_exempt"]:
        tier = get_tier(cfg["base_score"])
        return {
            "score": cfg["base_score"],
            "tier": tier,
            "days_since_merge": 0,
            "is_pinned": True,
            "boosts_applied": [],
            "protected": False,
        }

    # Get merge date from provenance or created field
    merge_date = None
    provenance = lesson.get("provenance", {})
    if isinstance(provenance, dict):
        merge_date = parse_date(provenance.get("merged_at"))
    if not merge_date:
        merge_date = parse_date(lesson.get("created"))

    if not merge_date:
        # No date found — assume old, apply full decay
        score = max(0, cfg["base_score"] - 365 * cfg["decay_rate"])
        tier = get_tier(score)
        return {
            "score": round(score, 1),
            "tier": tier,
            "days_since_merge": 365,
            "is_pinned": False,
            "boosts_applied": [],
            "protected": False,
        }

    days_since_merge = (today - merge_date).days

    # Apply boosts first
    score = cfg["base_score"]
    boosts_applied = []

    boost_events = lesson.get("freshness_boosts", [])
    if isinstance(boost_events, list):
        for event in boost_events:
            # Degrade, don't crash (#1775). The old `event if isinstance(event, str) else
            # event.get("type")` raised AttributeError on an int/None and TypeError on an
            # unhashable `type`, and one malformed entry then aborted freshness for the whole
            # lesson. A boost list is advisory: skip what cannot be read, apply what can.
            if isinstance(event, str):
                event_type = event
            elif isinstance(event, dict):
                raw_type = event.get("type")
                event_type = raw_type if isinstance(raw_type, str) else None
            else:
                continue
            if event_type in BOOST_VALUES:
                boost_value = BOOST_VALUES[event_type]
                score = min(100, score + boost_value)
                boosts_applied.append({"type": event_type, "value": boost_value})

    # Protection period
    if days_since_merge <= cfg["protection_days"]:
        return {
            "score": round(score, 1),
            "tier": get_tier(score),
            "days_since_merge": days_since_merge,
            "is_pinned": False,
            "boosts_applied": boosts_applied,
            "protected": True,
        }

    # Calculate decay
    decay_days = days_since_merge - cfg["protection_days"]
    decay_points = 0

    if score > cfg["slow_threshold"]:
        # Normal decay until threshold
        days_at_normal = min(decay_days, (score - cfg["slow_threshold"]) / cfg["decay_rate"])
        decay_points += days_at_normal * cfg["decay_rate"]
        remaining_days = decay_days - days_at_normal
        if remaining_days > 0:
            decay_points += remaining_days * cfg["slow_decay_rate"]
    else:
        # Already below threshold, slow decay
        decay_points = decay_days * cfg["slow_decay_rate"]

    final_score = max(0, score - decay_points)
    tier = get_tier(final_score)

    return {
        "score": round(final_score, 1),
        "tier": tier,
        "days_since_merge": days_since_merge,
        "is_pinned": False,
        "boosts_applied": boosts_applied,
        "protected": False,
    }


def compute_freshness_from_file(filepath: Path, config: Optional[dict] = None) -> dict:
    """Compute freshness for a lesson file."""
    content = filepath.read_text(encoding="utf-8", errors="replace")
    return compute_freshness_from_content(content, config)


def compute_freshness_from_content(content: str, config: Optional[dict] = None) -> dict:
    """Compute freshness for lesson content string."""
    fm = _extract_frontmatter(content)
    if fm is None:
        fm = {}
    return compute_freshness(fm, config)


def _extract_frontmatter(content: str) -> Optional[dict]:
    """Extract JSON or YAML-like frontmatter from lesson content."""
    m = re.match(r"^---\s*\n(.*?)\n---", content, re.DOTALL)
    if not m:
        return None
    raw = m.group(1).strip()
    # Try JSON first
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    # YAML-like fallback
    try:
        fm = {}
        current_key = None
        current_list = None
        current_nested = None
        for line in raw.split("\n"):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            # List item — including the list-of-mappings form (`- type: x`), which the
            # nested-object branch below used to swallow as `{"- type": "x"}`. That made every
            # list-of-mappings field parse as a dict, so `isinstance(value, list)` checks
            # downstream never held and `freshness_boosts` was silently a no-op (#1775).
            if stripped.startswith("- ") and current_key is not None:
                if current_list is None:
                    current_list = []
                item = stripped[2:].strip()
                if ":" in item and not item.startswith(("http://", "https://")):
                    mk, _, mv = item.partition(":")
                    current_list.append({mk.strip(): mv.strip().strip("\"'")})
                else:
                    current_list.append(item.strip("\"'"))
                continue
            # Continuation line of the mapping item we just started (indented deeper than the dash).
            if (current_list and isinstance(current_list[-1], dict) and ":" in stripped
                    and not stripped.startswith("- ") and line[:4] == "    "):
                mk, _, mv = stripped.partition(":")
                current_list[-1][mk.strip()] = mv.strip().strip("\"'")
                continue
            # Only now a nested object. This has to come *after* the `- ` branches: an indented
            # `- key: value` looks identical to a nested object by indentation alone, and when
            # this ran first it both mis-keyed the item as `"- type"` and left `current_list`
            # empty, which the flush below then wrote over the real value — so a list of
            # mappings arrived as `[]` and every `isinstance(x, list)` check downstream was
            # dead. Order is the fix, not just the pattern (#1775).
            # Nested object (2-space indent)
            if line.startswith("  ") and ":" in stripped and current_key:
                if current_nested is None:
                    current_nested = {}
                nk, _, nv = stripped.partition(":")
                nk, nv = nk.strip(), nv.strip()
                if nv:
                    current_nested[nk] = _coerce_scalar(nv)
                continue
            # Save nested if we're leaving it
            if current_nested and current_key:
                fm[current_key] = current_nested
                current_nested = None
                # The same field cannot also be a list. Without this the `Key: value` branch
                # below saw the still-pending empty `current_list` and wrote it over the object
                # it had just stored, so every nested map arrived as `[]` (pre-existing on
                # 2026-09-21, and the reason a nested `freshness_boosts` could never be read).
                current_list = None
            # Key: value
            if ":" in line:
                key, _, val = line.partition(":")
                key, val = key.strip(), val.strip()
                if current_key and current_list is not None:
                    fm[current_key] = current_list
                    current_list = None
                if val == "":
                    current_key, current_list = key, []
                elif val.startswith("[") and val.endswith("]"):
                    fm[key] = [v.strip().strip("\"'") for v in val[1:-1].split(",")]
                    current_key = None
                elif val.lower() in ("true", "false"):
                    fm[key] = val.lower() == "true"
                    current_key = None
                else:
                    # Coerce to the type the text looks like (#1775). This used to be
                    # `val.strip("\"'")` unconditionally, so every non-boolean arrived as a
                    # string and `weight: 5` was `"5"`.
                    fm[key] = _coerce_scalar(val)
                    current_key = None
        # Flush remaining
        if current_nested and current_key:
            fm[current_key] = current_nested
        elif current_key and current_list is not None:
            fm[current_key] = current_list
        return fm if fm else None
    except Exception:
        return None


# ── CLI interface ──

def main():
    """CLI entry point for freshness scoring."""
    force_utf8_streams()
    import sys

    args = sys.argv[1:]
    if not args or "--help" in args:
        print("Usage: python3 -m misakanet.freshness <lesson_path> [--json]")
        print("       python3 -m misakanet.freshness --all [--json]")
        sys.exit(0)

    repo = Path(__file__).resolve().parent.parent
    lessons_dir = repo / "lessons"
    use_json = "--json" in args
    show_all = "--all" in args

    if show_all:
        results = []
        for md_file in sorted(lessons_dir.rglob("*.md")):
            if md_file.name.startswith("."):
                continue
            try:
                result = compute_freshness_from_file(md_file)
                result["file"] = str(md_file.relative_to(repo))
                results.append(result)
            except Exception as e:
                if not use_json:
                    print(f"Error: {md_file}: {e}", file=sys.stderr)

        if use_json:
            print(json.dumps(results, indent=2, ensure_ascii=False))
        else:
            for r in results:
                tier = r["tier"]
                print(f"{tier['badge']} {r['score']:5.1f}  {r['file']}")
    else:
        filepath = Path(args[0])
        if not filepath.exists():
            print(f"Error: {filepath} not found", file=sys.stderr)
            sys.exit(1)
        result = compute_freshness_from_file(filepath)
        if use_json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            tier = result["tier"]
            print(f"Freshness: {result['score']:.1f} {tier['badge']} {tier['label']}")
            print(f"Days since merge: {result['days_since_merge']}")
            if result["is_pinned"]:
                print("Pinned: exempt from decay")
            if result["boosts_applied"]:
                print(f"Boosts: {result['boosts_applied']}")


if __name__ == "__main__":
    main()
