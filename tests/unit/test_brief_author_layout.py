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
async def test_malformed_repetition_batch_keeps_context_and_requires_proof():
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
