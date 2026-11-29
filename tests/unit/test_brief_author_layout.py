"""Exercise author-specified presentation alongside source checks."""

import pytest

from ui.backend.services.assistant_brief_writer import _fit_section_to_target
from ui.backend.services.assistant_sentences import (
    extract_section_labels,
    restore_section_labels,
)
from ui.backend.services.brief_experiment import structure_result

pytestmark = pytest.mark.unit


def test_section_labels_follow_surviving_claims():
    raw = (
        "### Context\n\nThe old line [1]. Another finding [2].\n\n"
        "### Next steps\n\n> The team should act [3].\n\n### Unrequested"
    )
    body, labels = extract_section_labels(raw)
    assert "### Unrequested" not in body
    assert "### Context" not in body
    verified, _ = _fit_section_to_target(body.replace("The old line [1]. ", ""), None)
    assert restore_section_labels(verified, labels) == (
        "### Context\n\nAnother finding [2].\n\n### Next steps\n\n> The team should act [3]."
    )


def test_author_heading_allowed_but_opening_claim_still_needs_a_source():
    output = {
        "summary": "### Results\n\nService expanded [1].",
        "sources": [{"index": 1}],
        "assignment": {"guidance": "Use a Results heading."},
        "written": True,
        "words": 3,
    }
    assert structure_result(output)["passed"]
    output["summary"] = "### Results\n\nService expanded.\n\nCosts fell [1]."
    assert not structure_result(output)["passed"]


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_labels", [False, True])
async def test_malformed_repetition_batch_keeps_context_and_requires_proof(
    invalid_labels,
):
    from ui.backend.services.assistant_grounding import MalformedAssistantToolResponse
    from ui.backend.services.brief_repetition import (
        BriefRepetitionCheck,
        _check_repeated_findings,
    )

    rows = [{"id": 1, "text": "The pumps ran."}, {"id": 2, "text": "Both pumps ran."}]
    calls = []

    async def request(system, prompt, history, config, schema):
        calls.append(prompt)
        if len(calls) == 1:
            if invalid_labels:
                return BriefRepetitionCheck.model_validate(
                    {"duplicates": [{"id": 99, "pairs": []}]}
                )
            raise MalformedAssistantToolResponse()
        if len(calls) == 2:
            return BriefRepetitionCheck(duplicates=[])
        assert "The pumps ran." in prompt
        return BriefRepetitionCheck.model_validate(
            {"duplicates": [{"id": 2, "pairs": []}]}
        )

    assert await _check_repeated_findings(rows, [], {}, request) == set()
    assert len(calls) == 3


def test_experiment_keeps_document_and_section_instructions_separate():
    from ui.backend.services.brief_experiment import _case_assignment

    _, section = _case_assignment(
        {
            "query": "Service access",
            "heading": "Operating hours",
            "instructions": "Cover all sites, using plain English.",
            "guidance": "List the two shifts in order.",
            "target_words": 150,
        }
    )
    assert section.instructions == "Cover all sites, using plain English."
    assert section.focus == "List the two shifts in order."


def test_bold_findings_and_their_examples_need_their_own_citations():
    raw = "**Hours**\n\n**Access improved.** The clinic added an evening shift [2]."
    body, labels = extract_section_labels(raw)
    assert "**Access improved**. The clinic added an evening shift [2]." in body
    _, layout = extract_section_labels("**Hours**\n\n**Access improved.** [1].")
    assert restore_section_labels("**Access improved** [1].", layout) == (
        "**Hours**\n\n**Access improved** [1]."
    )
    assert restore_section_labels(
        "The clinic added an evening shift [2].", labels
    ).startswith("**Hours**")


@pytest.mark.asyncio
async def test_an_affirmative_editorial_verdict_keeps_the_supported_draft():
    from unittest.mock import AsyncMock

    from ui.backend.services.assistant_grounding import (
        BriefProseCheck,
        review_brief_prose,
    )

    review = AsyncMock(
        return_value=BriefProseCheck(
            verdict="accept",
            issues=["The draft meets the assignment. There are no issues."],
        )
    )
    draft = "**Operating hours**\n\nThe clinic opens at noon [1]."
    assert (
        await review_brief_prose(
            draft, "Describe the schedule.", {}, review, final=True
        )
        == []
    )
    system, prompt = review.await_args.args[:2]
    assert "basic readability" in system
    assert "Describe the schedule." not in prompt and draft.splitlines()[0] in prompt


def test_parallel_research_compares_distinct_terms_with_shared_context():
    from pydantic import ValidationError

    from ui.backend.services.assistant_research_plan import ResearchStream, StreamPlan

    query = "measured effects of weekday clinic hours on attendance in rural districts"
    weekday = ResearchStream(topic="Weekdays", query=query)
    weekend = ResearchStream(
        topic="Weekends", query=query.replace("weekday", "weekend")
    )
    assert StreamPlan(streams=[weekday, weekend]).streams == [weekday, weekend]
    with pytest.raises(ValidationError, match="distinct search"):
        StreamPlan(
            streams=[weekday, ResearchStream(topic="Other", query=query.upper())]
        )


@pytest.mark.asyncio
async def test_relevance_grades_the_authors_question_for_this_heading(monkeypatch):
    from unittest.mock import AsyncMock

    from ui.backend.services import test_runner
    from ui.backend.services.brief_experiment import judge_brief

    output = {
        "written": True,
        "summary": "Patients booked by phone [1].",
        "sources": [],
        "siblings": [],
        "assignment": {
            "heading": "Booking",
            "outline_headings": ["Booking", "Waiting times"],
            "guidance": "Answer question 2 here.",
            "instructions": "Use plain English.\n1. Measure waiting times.\n2. Describe booking.",
        },
        "reference_standard": {},
    }
    call = AsyncMock(
        side_effect=[
            ('{"selected":[2]}', {"prompt_tokens": 3}),
            (
                '{"positives":["Answered."],"negatives":[],"score":1}',
                {"prompt_tokens": 4},
            ),
        ]
    )
    monkeypatch.setattr(test_runner, "_judge_call", call)
    await judge_brief(
        output,
        [{"type": "brief_relevance", "rubric": "Check the assigned question."}],
        "model",
    )
    select_prompt, grade_prompt = [c.args[0] for c in call.await_args_list]
    assert "Answer question 2 here." in select_prompt
    assert "Use plain English." in grade_prompt and "Describe booking." in grade_prompt
    assert "Measure waiting times." not in grade_prompt
    assert [item["prompt_tokens"] for item in output["judge_usage"]] == [3, 4]
