"""A failed check is a failure; "error" only when the system could not grade."""

from unittest.mock import AsyncMock

import pytest

from ui.backend.services import saved_brief_evaluation as saved
from ui.backend.services import test_runner as runner
from ui.backend.services.brief_grading_errors import (
    grading_error_reason,
    section_outcome,
)
from ui.backend.services.brief_template_evaluation import TemplateSection

pytestmark = pytest.mark.unit

TIMED_OUT = grading_error_reason(TimeoutError())
FAILED = dict(type="brief_voice", passed=False, score=0.3, message="Too dense.")
PASSED = dict(type="brief_writing", passed=True, score=0.9, message="Clear.")
ERRORED = dict(type="brief_overlap", error=True, message=TIMED_OUT)


@pytest.mark.parametrize(
    ("checks", "expected"),
    [
        ([PASSED, FAILED, ERRORED], "fail"),
        ([ERRORED, FAILED], "fail"),
        ([PASSED, ERRORED], "error"),
        ([PASSED], "pass"),
        ([FAILED], "fail"),
    ],
)
def test_section_outcome_when_checks_mix_then_a_failure_decides(checks, expected):
    assert section_outcome(checks) == expected
    assert saved.section_status(checks) == expected


def test_saved_section_metrics_when_failed_with_ungraded_check_then_scores_and_names_it():
    metrics = saved.section_metrics(
        dict(status="fail", assertion_results=[PASSED, FAILED, ERRORED])
    )
    assert metrics["score"] == 0.3
    assert "Cross-section repetition: The judge timed out" in metrics["error_message"]
    assert "Also failed: Selected voice and tone profile." in metrics["error_message"]


def test_saved_section_metrics_when_only_ungraded_then_no_score():
    metrics = saved.section_metrics(
        dict(status="error", assertion_results=[PASSED, ERRORED])
    )
    assert metrics["score"] is None and "timed out" in metrics["error_message"]


def _template_case():
    # evaluate_case only needs to recognise a template section; the runner below
    # supplies the written section, so the template itself is never read.
    return TemplateSection.__new__(TemplateSection)


def _judges(scores):
    """A judge factory: a number grades the rubric, an exception cannot grade it."""

    async def factory(_output, assertions):
        outcome = scores[assertions[0]["rubric"]]
        if isinstance(outcome, Exception):
            raise outcome
        return lambda _draft, _rubric: (outcome, f"Scored {outcome}.")

    return factory


WRITTEN = {"capability": "brief", "written": True, "summary": "Coverage rose [1]."}


@pytest.mark.asyncio
async def test_evaluate_case_when_one_check_fails_and_one_cannot_be_graded_then_fail():
    result = await runner.evaluate_case(
        _template_case(),
        [{"type": "llm_judge", "rubric": "A"}, {"type": "llm_judge", "rubric": "B"}],
        AsyncMock(return_value=dict(WRITTEN)),
        _judges({"A": 0.2, "B": TimeoutError()}),
    )
    assert result["status"] == "fail"
    assert result["score"] == 0.2  # from the check that was graded
    assert "timed out" in result["error_message"]
    assert [bool(r.get("error")) for r in result["assertion_results"]] == [False, True]


@pytest.mark.asyncio
async def test_evaluate_case_when_nothing_fails_but_a_check_cannot_be_graded_then_error():
    result = await runner.evaluate_case(
        _template_case(),
        [{"type": "llm_judge", "rubric": "A"}, {"type": "llm_judge", "rubric": "B"}],
        AsyncMock(return_value=dict(WRITTEN)),
        _judges({"A": 1.0, "B": TimeoutError()}),
    )
    assert result["status"] == "error" and result["score"] is None


@pytest.mark.asyncio
async def test_evaluate_case_when_no_section_and_no_reason_then_error():
    output = {
        "capability": "brief",
        "written": False,
        "summary": "",
        "editorial_issues": [],
    }
    result = await runner.evaluate_case(
        _template_case(), [{"type": "brief_voice"}], AsyncMock(return_value=output)
    )
    assert result["status"] == "error" and result["score"] is None
    assert result["error_message"] == "No Brief section was generated."
