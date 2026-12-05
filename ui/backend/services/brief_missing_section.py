"""The result of a Brief experiment case that produced no section."""

import time
from typing import Any, Dict, List

from ui.backend.auth.testing_models import RESULT_ERROR, RESULT_FAIL


def missing_brief_result(
    output: Dict[str, Any],
    expectations: List[Dict[str, Any]],
    started: float,
    usage: Dict[str, Any],
) -> Dict[str, Any]:
    """A failed result when the writer withheld the section, else an error.

    A section the writer withheld because it failed the writer's own review is
    a failed result: the system worked and the draft fell short. Without such a
    reason, no section means something did not work: an error. ``usage`` is the
    case's token and cost totals.
    """
    issues = [str(i) for i in output.get("editorial_issues") or [] if str(i).strip()]
    withheld = bool(issues) and not output.get("written")
    if withheld:
        message = (
            "The writer withheld this section because it did not pass the "
            "writer's own review: " + " ".join(issues)
        )
    else:
        message = "No Brief section was generated."
    return {
        "status": RESULT_FAIL if withheld else RESULT_ERROR,
        "score": 0.0 if withheld else None,
        "error_message": message,
        "actual_output": output,
        "assertion_results": [
            {
                **check,
                "not_run": True,
                "message": "There was no generated section to grade.",
            }
            for check in expectations
        ],
        "latency_ms": int((time.time() - started) * 1000),
        **usage,
    }
