"""Exercise author-specified presentation alongside source checks."""

import pytest

from ui.backend.services.assistant_brief_writer import _fit_section_to_target
from ui.backend.services.assistant_sentences import (
    drop_orphan_lead_ins,
    extract_section_labels,
    merge_brief_addition,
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


NUMBERED_DRAFT = (
    "### 1. Operating hours\n\nThe clinic opens at noon [1]. It closes at six [2]. "
    "Staff like the rota [3].\n\n### 2. Access\n\nVisits rose by a third [4]."
)


def test_draft_sentences_when_heading_is_numbered_then_heading_stays_whole():
    from ui.backend.services.assistant_sentences import (
        draft_sentences,
        numbered_sentences,
    )

    expected = [
        "### 1. Operating hours",
        "The clinic opens at noon [1].",
        "It closes at six [2].",
        "Staff like the rota [3].",
        "### 2. Access",
        "Visits rose by a third [4].",
    ]
    assert draft_sentences(NUMBERED_DRAFT) == expected
    assert [row["text"] for row in numbered_sentences(NUMBERED_DRAFT)] == expected
    assert draft_sentences("**1. Hours**\n\nIt opens at noon [1].") == [
        "**1. Hours**",
        "It opens at noon [1].",
    ]


def test_draft_sentences_when_there_is_no_label_then_same_as_shared_splitter():
    from ui.backend.services.assistant_sentences import draft_sentences
    from ui.backend.services.citation_fidelity import split_sentences

    text = (
        "The clinic opens at noon [1]. It closes at six [2]!\n\n"
        "1. Add an evening shift [3].\n2. Publish the rota [4].\n\nDid visits rise? Yes [5]."
    )
    assert draft_sentences(text) == split_sentences(text)


def test_retain_supported_sentences_when_headings_are_numbered_then_headings_stay_whole():
    from ui.backend.services.assistant_sentences import (
        numbered_sentences,
        retain_supported_sentences,
    )

    rows = numbered_sentences(NUMBERED_DRAFT)
    kept = {row["id"] for row in rows if row["text"] != "Staff like the rota [3]."}
    assert retain_supported_sentences(NUMBERED_DRAFT, rows, kept) == (
        "### 1. Operating hours\n\nThe clinic opens at noon [1]. It closes at six [2]."
        "\n\n### 2. Access\n\nVisits rose by a third [4]."
    )


@pytest.mark.asyncio
async def test_review_brief_prose_when_draft_opens_with_numbered_heading_then_opening_passes():
    from unittest.mock import AsyncMock

    from ui.backend.services.assistant_grounding import (
        BriefProseCheck,
        review_brief_prose,
    )

    review = AsyncMock(return_value=BriefProseCheck(verdict="accept", issues=[]))
    for heading in ("### 1. Operating hours", "**1. Operating hours**", "## 2. Hours"):
        draft = f"{heading}\n\nThe clinic opens at noon [1]."
        assert (
            await review_brief_prose(draft, "Describe the schedule.", {}, review) == []
        )


@pytest.mark.asyncio
async def test_review_brief_prose_when_opening_under_numbered_heading_is_uncited_then_issue():
    from unittest.mock import AsyncMock

    from ui.backend.services.assistant_grounding import (
        BriefProseCheck,
        review_brief_prose,
    )

    review = AsyncMock(return_value=BriefProseCheck(verdict="accept", issues=[]))
    draft = "### 1. Operating hours\n\nThe clinic is popular. It opens at noon [1]."
    issues = await review_brief_prose(draft, "Describe the schedule.", {}, review)
    assert issues == [
        "The opening sentence needs a finding supported by a citation "
        "from the retrieved evidence."
    ]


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


def test_list_lead_in_stays_uncited_above_the_items_it_introduces():
    raw = (
        "### Recommendation\n\n"
        "The evaluations suggest that the programme should: [3, 5].\n\n"
        "- Train local processors [3].\n"
        "- Fund school gardens [5].\n\n"
        "These steps are specific to the country [3]."
    )
    body, labels = extract_section_labels(raw)
    assert "should" not in body
    assert restore_section_labels(body.strip(), labels) == (
        "### Recommendation\n\n"
        "The evaluations suggest that the programme should:\n\n"
        "- Train local processors [3].\n\n"
        "- Fund school gardens [5].\n\n"
        "These steps are specific to the country [3]."
    )


def test_list_lead_in_goes_when_none_of_its_items_survive():
    raw = (
        "Costs fell [1].\n\nThe programme should:\n\n"
        "- Train processors [3].\n\nWork continued [2]."
    )
    body, labels = extract_section_labels(raw)
    # The checker rebuilds the paragraphs it keeps, as _brief_draft_text does.
    kept = body.replace("Train processors [3].", "").split("\n")
    verified = "\n\n".join(line for line in kept if line.strip())
    assert restore_section_labels(verified, labels) == (
        "Costs fell [1].\n\nWork continued [2]."
    )


def test_sentence_ending_in_a_colon_without_a_list_is_still_a_finding():
    raw = "The review reached one conclusion: [4].\n\nCosts fell [1]."
    body, _ = extract_section_labels(raw)
    assert "The review reached one conclusion: [4]." in body


def test_lead_in_left_without_items_is_removed():
    text = (
        "Costs fell [1].\n\nThe programme should:\n\n"
        "- Train processors [3].\n\nThe programme should also:"
    )
    assert drop_orphan_lead_ins(text) == (
        "Costs fell [1].\n\nThe programme should:\n\n- Train processors [3]."
    )
    assert drop_orphan_lead_ins("**Progress:**\n\nCosts fell [1].") == (
        "**Progress:**\n\nCosts fell [1]."
    )


def test_added_paragraph_joins_its_existing_heading():
    draft = (
        "## Shock response\n\n### Main findings\n\nFloods cut access [1].\n\n"
        "### Recommendation\n\nThe programme should plan earlier [2]."
    )
    addition = "### Shock response\n\n### Main findings\n\nCash arrived late [3]."
    assert merge_brief_addition(draft, addition) == (
        "## Shock response\n\n### Main findings\n\nFloods cut access [1].\n\n"
        "Cash arrived late [3].\n\n"
        "### Recommendation\n\nThe programme should plan earlier [2]."
    )


def test_added_paragraph_under_a_new_heading_keeps_that_heading_once():
    draft = "### Main findings\n\nFloods cut access [1]."
    addition = "### Vulnerable groups\n\nWomen waited longer [3].\n\nChildren too [4]."
    assert merge_brief_addition(draft, addition) == (
        "### Main findings\n\nFloods cut access [1].\n\n"
        "### Vulnerable groups\n\nWomen waited longer [3].\n\nChildren too [4]."
    )


def test_added_items_join_the_list_whose_lead_in_they_repeat():
    draft = (
        "### Main findings\n\nFloods cut access [1].\n\n"
        "### Recommendation\n\nThe programme should:\n\n- Plan earlier [2]."
    )
    addition = "### Recommendation\n\nThe programme should:\n\n- Track coverage [3]."
    assert merge_brief_addition(draft, addition) == (
        "### Main findings\n\nFloods cut access [1].\n\n"
        "### Recommendation\n\nThe programme should:\n\n"
        "- Plan earlier [2].\n\n- Track coverage [3]."
    )


def test_added_paragraph_goes_under_its_own_theme_when_labels_repeat():
    draft = (
        "### Theme A\n\n**Finding**\n\nA first finding [1].\n\n"
        "### Theme B\n\n**Finding**\n\nB first finding [2]."
    )
    addition = "### Theme A\n\n**Finding**\n\nA second finding [3]."
    assert merge_brief_addition(draft, addition) == (
        "### Theme A\n\n**Finding**\n\nA first finding [1].\n\n"
        "A second finding [3].\n\n"
        "### Theme B\n\n**Finding**\n\nB first finding [2]."
    )


def test_added_paragraph_under_a_new_theme_brings_its_own_labels():
    draft = (
        "### Theme A\n\n**Finding**\n\nA first finding [1].\n\n"
        "### Theme B\n\n**Finding**\n\nB first finding [2]."
    )
    addition = "### Theme C\n\n**Finding**\n\nC first finding [3]."
    assert merge_brief_addition(draft, addition) == f"{draft}\n\n{addition}"


def test_added_label_missing_from_its_theme_is_added_inside_that_theme():
    draft = (
        "### Theme A\n\n**Finding**\n\nA first finding [1].\n\n"
        "### Theme B\n\n**Finding**\n\nB first finding [2].\n\n"
        "**Lesson**\n\nB first lesson [3]."
    )
    addition = "### Theme A\n\n**Lesson**\n\nA first lesson [4]."
    assert merge_brief_addition(draft, addition) == (
        "### Theme A\n\n**Finding**\n\nA first finding [1].\n\n"
        "**Lesson**\n\nA first lesson [4].\n\n"
        "### Theme B\n\n**Finding**\n\nB first finding [2].\n\n"
        "**Lesson**\n\nB first lesson [3]."
    )
