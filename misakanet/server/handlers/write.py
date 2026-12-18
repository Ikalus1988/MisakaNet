"""Write lesson handler for MisakaNet MCP server."""
from __future__ import annotations

_REQUIRED_FIELDS = ("title", "domain", "problem", "root_cause", "fix")
_OPTIONAL_TEXT_FIELDS = ("verification", "source")


def _tag_text(value) -> str:
    """`tags` as the comma-separated string the hosted schema advertises.

    The two surfaces used to disagree here (#4383's gate found it): the hosted `write_lesson` takes
    a string (`tags: {type: "string"}`) and interpolates it into the issue, while this one took an
    array and did `", ".join(tags)` — so an agent that read the hosted schema and passed
    `"pip, network"` got `p, i, p, ,, ...` in the queued lesson. Accept both now: the schema says
    string (the hosted contract), and an array is still tolerated because this surface advertised
    one for months. Anything else becomes empty rather than being stringified into a tag list.
    """
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item).strip() for item in value if str(item).strip())
    if isinstance(value, str):
        return ", ".join(part.strip() for part in value.split(",") if part.strip())
    return ""


def _invalid_arguments_response() -> dict:
    return {
        "submitted": False,
        "error": "arguments must be an object",
        "hint": "write_lesson requires a JSON object with title, domain, problem, root_cause, fix.",
    }


def _invalid_fields_response(invalid: list[str]) -> dict:
    return {
        "submitted": False,
        "error": (
            "Invalid field types: "
            + ", ".join(f"{field} must be a string" for field in invalid)
        ),
        "hint": (
            "write_lesson requires title, domain, problem, root_cause, and fix as non-empty "
            "strings."
        ),
    }


def handle_write_lesson(args: dict) -> dict:
    """Submit a structured lesson via registered agent token."""
    if not isinstance(args, dict):
        return _invalid_arguments_response()

    from scripts.contribution_queue import submit_contribution

    raw_values = {
        field: args.get(field, "")
        for field in _REQUIRED_FIELDS + _OPTIONAL_TEXT_FIELDS
    }
    invalid = [
        field
        for field, value in raw_values.items()
        if value is not None and not isinstance(value, str)
    ]
    tags_raw = args.get("tags", "")
    if tags_raw is not None and not isinstance(tags_raw, (str, list, tuple)):
        invalid.append("tags")
    if invalid:
        return _invalid_fields_response(invalid)

    missing = [
        field
        for field in _REQUIRED_FIELDS
        if not (isinstance(raw_values[field], str) and raw_values[field].strip())
    ]
    if missing:
        return {
            "submitted": False,
            "error": f"Missing required fields: {', '.join(missing)}",
            "hint": (
                "write_lesson requires title, domain, problem,"
                " root_cause, and fix."
            ),
        }

    token_raw = args.get("token", "")
    if token_raw is not None and not isinstance(token_raw, str):
        return {
            "submitted": False,
            "error": "Registered agent token required (token must be a string)",
            "hint": (
                "Use misakanet_submit_intake for anonymous submissions."
                " write_lesson requires a registered agent token."
            ),
        }
    token = (token_raw or "").strip()
    if not token or token.startswith("anon:"):
        return {
            "submitted": False,
            "error": "Registered agent token required",
            "hint": (
                "Use misakanet_submit_intake for anonymous submissions."
                " write_lesson requires a registered agent token."
            ),
        }

    title = raw_values["title"].strip()
    domain = raw_values["domain"].strip()
    problem = raw_values["problem"].strip()
    root_cause = raw_values["root_cause"].strip()
    fix = raw_values["fix"].strip()
    verification = (raw_values["verification"] or "").strip()
    tags = _tag_text(tags_raw if tags_raw is not None else "")
    source = (raw_values["source"] or "mcp-agent").strip() or "mcp-agent"

    # Build structured message
    parts = [
        f"# {title}",
        f"Domain: {domain}",
        f"Tags: {tags or 'none'}",
        "",
        "## Problem",
        problem,
        "",
        "## Root Cause",
        root_cause,
        "",
        "## Fix",
        fix,
    ]
    if verification:
        parts.extend(["", "## Verification", verification])
    message = "\n".join(parts)

    result = submit_contribution(
        contrib_type="lesson",
        user=token,
        title=title,
        message=message,
        problem=problem,
        root_cause=root_cause,
        fix=fix,
        verification=verification,
        source=source,
    )

    if "error" in result:
        return {
            "submitted": False,
            "error": result["error"],
            "message": result.get("message", ""),
            "existing_id": result.get("existing_id", ""),
        }

    quality_score = result.get("quality_score", 0)
    if quality_score < 75:
        return {
            "submitted": False,
            "error": (
                f"Quality score too low: {quality_score}/100"
                " (minimum 75)"
            ),
            "quality_score": quality_score,
            "quality_notes": result.get("quality_notes", []),
            "hint": (
                "Improve problem description, root cause analysis,"
                " or add verification steps."
            ),
        }

    return {
        "submitted": True,
        "lesson_id": result["id"],
        "status": "pending_review",
        "quality_score": quality_score,
        "quality_notes": result.get("quality_notes", []),
        "redactions_applied": result.get("redactions_applied", 0),
        "receipt": (
            f"Lesson {result['id']} queued for review."
            f" Quality: {quality_score}/100."
        ),
    }
