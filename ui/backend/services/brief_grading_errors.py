"""Explain which Brief checks errored and which returned a failing grade.

A check *fails* when it was graded and the brief did not meet it, including
evidence that cannot be verified. A check *errors* only when the system could
not grade it (the judge timed out, or its answer was unreadable or cut off).
"""

from pydantic import ValidationError

_CHECK_NAMES = {
    "brief_overlap": "Cross-section repetition",
    "brief_intro_scope": "Introduction scope",
    "brief_relevance": "Relevance to the template and section",
    "brief_factual": "Factual support from citations",
    "brief_writing": "Writing quality",
    "brief_voice": "Selected voice and tone profile",
    "brief_structure": "Format and citations",
    "brief_length": "Word count",
    "brief_paragraphs": "One-sentence paragraphs",
    "llm_judge": "Custom grading criterion",
}


def section_outcome(checks):
    """'fail' when any graded check failed, else 'error' when a check could not
    be graded (the result is then unknown), else 'pass'.

    A failed check decides the section: a check the system could not grade
    cannot turn a failure into a pass, so it does not hide the failure.
    """
    if any(c.get("passed") is False and not c.get("error") for c in checks):
        return "fail"
    if any(c.get("error") for c in checks):
        return "error"
    return "pass"


def grading_error_reason(exc):
    if isinstance(exc, ValidationError):
        return "The judge returned a response that did not match the required grading format."
    if isinstance(exc, TimeoutError):
        return "The judge timed out before returning a grade."
    return "The check ended before it could return a grade."


# Longest error detail kept with a result; a judge reply quoted in a
# validation error can be very long.
_DETAIL_LIMIT = 4000


def grading_error_detail(exc):
    """The error behind a check that could not be graded, for whoever looks
    into it: each exception's type and message, from the one raised back to
    its cause. Never a traceback."""
    lines, seen = [], set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        text = str(exc).strip()
        lines.append(f"{type(exc).__name__}: {text}" if text else type(exc).__name__)
        exc = exc.__cause__ or exc.__context__
    detail = "\n".join(lines)
    if len(detail) > _DETAIL_LIMIT:
        return detail[:_DETAIL_LIMIT] + " …"
    return detail


def _check_name(check):
    return check.get("label") or _CHECK_NAMES.get(check["type"], check["type"])


def _failed_check(check):
    numbers = [
        str(g["claim"])
        for g in check.get("claim_grades", [])
        if g.get("passed") is False
    ]
    if not numbers:
        return _check_name(check)
    noun = "claim" if len(numbers) == 1 else "claims"
    return f"{_check_name(check)} ({noun} {', '.join(numbers)})"


def brief_grading_error(checks):
    errors = [
        f"{_check_name(check)}: {check['message']}"
        for check in checks
        if check.get("error")
    ]
    if not errors:
        return None
    failed = [
        _failed_check(c)
        for c in checks
        if c.get("passed") is False and not c.get("error")
    ]
    if failed:
        errors.append(f"Also failed: {'; '.join(failed)}.")
    return " ".join(errors)
