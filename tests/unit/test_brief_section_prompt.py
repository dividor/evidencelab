"""Unit tests for the Brief section research prompt the API writes."""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from ui.backend.auth.schemas import (
    BRIEF_PROMPT_MAX_CHARS,
    BRIEF_RUN_CONTENT_MAX_CHARS,
    VOICE_INSTRUCTIONS_MAX_CHARS,
    AssistantChatRequest,
    BriefSectionPrompt,
    BriefSurveyPrompt,
)
from ui.backend.services.assistant_settings import AssistantSettings
from ui.backend.services.brief_rules import ALL_ON, BriefRules
from ui.backend.services.brief_section_prompt import (
    BriefSectionScope,
    apply_brief_section_scope,
    brief_citation_check_for_groups,
    brief_section_prompt_default,
    brief_section_prompt_for_groups,
    brief_section_research_focus,
    brief_section_scope_request,
    build_section_prompt,
    build_survey_prompt,
    outline_context,
    validate_brief_citation_check,
    validate_brief_section_prompt,
)
from ui.backend.services.group_settings import merge_group_settings


def test_brief_author_guidance_can_select_one_lettered_part_of_a_question():
    section = BriefSectionPrompt(
        outline=[
            {"title": "School meal outcomes", "level": 1},
            {"title": "Education outcomes", "level": 2},
            {"title": "Nutrition outcomes", "level": 2},
            {"title": "Gender and inclusion outcomes", "level": 2},
        ],
        current=3,
        instructions=(
            "Synthesize the evaluations.\n\n"
            "1. Which school meal outcomes did SBC address?\n"
            "   a. Education: girls' attendance.\n"
            "   b. Nutrition: dietary diversity and handwashing.\n"
            "   c. Inclusion: access for displaced pupils."
        ),
    )
    system, request, common, choices = brief_section_scope_request(section)
    assert len(choices) == 4
    assert "Select every instruction block relevant" in system
    assert "access for displaced pupils" in request
    scoped = apply_brief_section_scope(
        section, common, choices, BriefSectionScope(selected=[4])
    )
    assert scoped.instructions == (
        "Synthesize the evaluations.\n\n"
        "1. Which school meal outcomes did SBC address?\n"
        "c. Inclusion: access for displaced pupils."
    )


OUTLINE = [
    {"title": "Context and scope", "level": 1},
    {
        "title": "What the evidence shows",
        "level": 1,
        "content": "# What the evidence shows\n\nCash transfers improved food "
        "consumption [1].",
    },
    {"title": "Effectiveness", "level": 1},
    {"title": "Cost efficiency", "level": 2},
    {"title": "Outcomes", "level": 2},
]


def test_brief_prompt_is_editable_and_resolved_for_research_only():
    settings = {
        "briefSectionPrompt": "  Explain the method.  ",
        "briefTargetWords": 300,
    }
    validate_brief_section_prompt(settings)
    groups = [SimpleNamespace(search_settings=settings)]
    assert brief_section_prompt_for_groups(groups) == "Explain the method."
    assert merge_group_settings(groups) == {"briefTargetWords": 300}
    settings["briefSectionPrompt"] = " "
    validate_brief_section_prompt(settings)
    assert brief_section_prompt_for_groups(groups) is None
    assert "finished section in clear prose" in brief_section_prompt_default()


@pytest.mark.parametrize("value", [False, "x" * 12001])
def test_invalid_brief_prompt_is_rejected(value):
    with pytest.raises(HTTPException) as error:
        validate_brief_section_prompt({"briefSectionPrompt": value})
    assert error.value.status_code == 422


@pytest.mark.asyncio
async def test_brief_overrides_are_resolved_only_for_brief_research():
    from ui.backend.routes import assistant

    group = SimpleNamespace(
        search_settings={
            "briefSectionPrompt": "Explain the method.",
            "briefCitationCheck": False,
            "briefRules": {"cutToTarget": False},
        }
    )
    user = SimpleNamespace(id="test-user")
    session = object()
    section = AssistantChatRequest(
        query="Write the findings",
        usage_context="brief",
        brief_section=BriefSectionPrompt(outline=OUTLINE, current=1),
    )
    get_groups = AsyncMock(return_value=[group])
    with (
        patch.object(assistant, "_USER_MODULE", True),
        patch.object(assistant, "user_groups", get_groups),
    ):
        assert await assistant._research_preferences(
            section, user, session, AssistantSettings(citationCheck=True)
        ) == (
            "Explain the method.",
            False,
            BriefRules(frozenset({"cutToTarget"})),
        )
        assert await assistant._research_preferences(
            AssistantChatRequest(query="What works?"),
            user,
            session,
            AssistantSettings(citationCheck=False),
        ) == (None, False, ALL_ON)
    get_groups.assert_awaited_once_with(session, user.id)


def test_brief_citation_check_defaults_on_and_rejects_non_boolean_overrides():
    assert brief_citation_check_for_groups([]) is True
    settings = {"briefCitationCheck": False}
    validate_brief_citation_check(settings)
    assert (
        brief_citation_check_for_groups([SimpleNamespace(search_settings=settings)])
        is False
    )
    with pytest.raises(HTTPException) as error:
        validate_brief_citation_check({"briefCitationCheck": "false"})
    assert error.value.status_code == 422


def _prompt(current=0, outline=None, **parts) -> str:
    return build_section_prompt(
        BriefSectionPrompt(
            outline=outline if outline is not None else OUTLINE,
            current=current,
            **parts,
        )
    )


def _context(current: int, outline=None) -> str:
    return outline_context(
        BriefSectionPrompt(outline=outline or OUTLINE, current=current)
    )


@pytest.mark.unit
class TestBuildSectionPrompt:
    def test_prompt_when_topic_set_then_names_section_and_topic(self):
        prompt = _prompt(0, topic="girls education in Kenya")
        assert '"Context and scope"' in prompt
        assert 'on "girls education in Kenya"' in prompt
        assert "Search the document library" in prompt

    def test_prompt_when_sub_section_then_scoped_to_parent_heading(self):
        prompt = _prompt(4, topic="cash")
        assert 'parent section "Effectiveness"' in prompt
        assert "avoid repeating material that belongs in sibling sections" in prompt

    def test_prompt_when_top_level_section_then_no_parent(self):
        assert "parent section" not in _prompt(2)

    def test_prompt_when_guidance_and_focus_then_both_included(self):
        prompt = _prompt(
            0,
            topic="girls education in Kenya",
            instructions="prioritise RCTs since 2018",
            focus="emphasise rural areas",
        )
        assert "Overall brief guidance: prioritise RCTs since 2018" in prompt
        assert "Focus for this section: emphasise rural areas" in prompt

    def test_prompt_when_single_section_without_topic_then_names_the_assignment(self):
        prompt = _prompt(0, outline=[{"title": "Background", "level": 1}])
        assert prompt.startswith(
            'Write the "Background" section of an evidence brief. '
            "Search the document library for evidence relevant to this specific "
            "section and cite a source for every claim."
        )
        assert "The assigned section is “Background”." in prompt
        assert (
            "Apply the document instructions, then the more specific section instructions"
            in prompt
        )

    def test_research_focus_keeps_scoped_guidance_and_leaves_out_the_draft(self):
        section = BriefSectionPrompt(
            outline=OUTLINE,
            current=1,
            instructions="Find the share of covered schools.",
            focus="  Find rural coverage ",
            instruction=" Check uptake ",
            draft="The original draft.",
        )
        assert (
            brief_section_research_focus(section)
            == "Find the share of covered schools.\nFind rural coverage\nCheck uptake"
        )
        assert (
            brief_section_research_focus(BriefSectionPrompt(outline=OUTLINE, current=1))
            is None
        )

    def test_prompt_when_update_then_keeps_draft_and_dates_search(self):
        prompt = _prompt(
            1,
            topic="girls education",
            mode="update",
            draft="Enrolment rose sharply [1].",
            instruction="prioritise enforcement",
            published_after="2023-05-01T00:00:00.000Z",
        )
        assert "Enrolment rose sharply [1]." in prompt
        assert "Preserve its wording, structure and citations" in prompt
        assert "PUBLISHED AFTER 2023-05-01 " in prompt
        assert "Additional instruction: prioritise enforcement" in prompt
        assert "sequential [n] citation markers" in prompt

    def test_prompt_when_update_without_draft_then_writes_section(self):
        prompt = _prompt(1, mode="update")
        assert 'Write the "What the evidence shows" section' in prompt
        assert "Preserve its wording" not in prompt

    def test_prompt_when_outline_then_follows_the_section_instructions(self):
        prompt = _prompt(2, topic="cash transfers")
        assert prompt.index("Write") < prompt.index("full outline of the brief")

    def test_parent_section_assignment_introduces_its_child_headings(self):
        prompt = _prompt(2, topic="cash transfers")
        assert "Related child sections: Cost efficiency, Outcomes" in prompt
        assert "Use the outline to locate the assigned subject" in prompt

    def test_assigned_parent_answers_its_own_question_with_children_in_outline(self):
        prompt = _prompt(2, focus="Compare the share of each intervention category.")

        assert (
            "Focus for this section: Compare the share of each intervention category."
            in prompt
        )
        assert "more specific section instructions" in prompt
        assert "  - Cost efficiency" in prompt
        assert "short introduction" not in prompt

    def test_prompt_when_voice_then_includes_voice_before_the_assignment(self):
        prompt = _prompt(0, voice_instructions="Plain, short sentences.")
        assert (
            "Voice & tone profile — write the section in this style: "
            "Plain, short sentences.\n\nThe assigned section is"
        ) in prompt


@pytest.mark.unit
class TestOutlineContext:
    def test_context_when_writing_a_section_then_lists_and_marks_it(self):
        ctx = _context(0)
        assert "Context and scope ← the section you are writing" in ctx
        assert "- What the evidence shows" in ctx
        assert "  - Cost efficiency" in ctx
        assert "do NOT repeat or pre-empt material" in ctx

    def test_context_when_section_written_then_gist_without_markup(self):
        ctx = _context(0)
        assert (
            "already written; covers: What the evidence shows Cash transfers "
            "improved food consumption" in ctx
        )
        assert "[1]" not in ctx
        assert "#" not in ctx

    def test_context_when_written_section_is_long_then_gist_is_cut(self):
        outline = [
            {"title": "A", "level": 1},
            {"title": "B", "level": 1, "content": "word " * 100},
        ]
        gist = _context(0, outline).split("covers: ")[1].split(")")[0]
        assert gist.startswith("word word")
        assert gist.endswith("…")
        assert len(gist) == 180 + len("…")

    def test_context_when_heading_has_sub_sections_then_asks_for_introduction(self):
        ctx = _context(2)
        assert "  - Cost efficiency" in ctx and "  - Outcomes" in ctx
        assert "high-level introduction" not in ctx

    def test_context_when_sub_section_or_leaf_then_no_introduction_rule(self):
        assert "high-level introduction" not in _context(3)
        assert "high-level introduction" not in _context(0)

    def test_context_when_single_section_then_empty(self):
        assert _context(0, [OUTLINE[0]]) == ""


@pytest.mark.unit
class TestBriefSectionPromptSchema:
    def test_schema_when_current_outside_outline_then_rejected(self):
        with pytest.raises(ValidationError):
            BriefSectionPrompt(outline=OUTLINE, current=len(OUTLINE))

    def test_schema_when_outline_empty_then_rejected(self):
        with pytest.raises(ValidationError):
            BriefSectionPrompt(outline=[], current=0)

    def test_schema_when_heading_empty_then_accepted(self):
        prompt = _prompt(0, outline=[{"title": "", "level": 1}])
        assert 'Write the "" section' in prompt

    def test_schema_when_long_update_draft_then_accepted(self):
        """A section draft is limited like a stored run, not like a question."""
        draft = "x" * BRIEF_RUN_CONTENT_MAX_CHARS
        prompt = _prompt(0, mode="update", draft=draft)
        assert draft in prompt

    @pytest.mark.parametrize("field", ["instructions", "focus"])
    def test_schema_when_guidance_is_at_its_limit_then_accepted(self, field):
        guidance = "x" * BRIEF_PROMPT_MAX_CHARS
        assert guidance in _prompt(0, **{field: guidance})

    @pytest.mark.parametrize(
        "parts",
        [
            {"draft": "x" * (BRIEF_RUN_CONTENT_MAX_CHARS + 1)},
            {"voice_instructions": "x" * (VOICE_INSTRUCTIONS_MAX_CHARS + 1)},
            {"instructions": "x" * (BRIEF_PROMPT_MAX_CHARS + 1)},
            {"focus": "x" * (BRIEF_PROMPT_MAX_CHARS + 1)},
            {"instruction": "x" * (BRIEF_PROMPT_MAX_CHARS + 1)},
            {"outline": [{"title": "t", "level": 1}] * 101},
            {"outline": [{"title": "t" * 501, "level": 1}]},
            {"outline": [{"title": "t", "level": 3}]},
            {"mode": "edit"},
        ],
    )
    def test_schema_when_part_over_its_limit_then_rejected(self, parts):
        fields = {"outline": OUTLINE, "current": 0, **parts}
        with pytest.raises(ValidationError):
            BriefSectionPrompt(**fields)

    def test_chat_request_when_brief_section_then_question_stays_capped(self):
        """The brief's parts do not widen the chat question's own limit."""
        section = {"outline": OUTLINE, "current": 0, "draft": "x" * 50_000}
        request = AssistantChatRequest(query="Heading", brief_section=section)
        assert request.brief_section is not None
        with pytest.raises(ValidationError):
            AssistantChatRequest(query="x" * 5001, brief_section=section)

    def test_chat_request_when_survey_at_limits_then_question_stays_short(self):
        """Longest topic and instructions go in their own fields, not the question."""
        survey = {
            "topic": "t" * 2000,
            "instructions": "x" * BRIEF_PROMPT_MAX_CHARS,
        }
        request = AssistantChatRequest(query=survey["topic"], brief_survey=survey)
        assert request.brief_survey is not None
        assert len(build_survey_prompt(request.brief_survey)) > 5000

    def test_schema_when_survey_instructions_over_limit_then_rejected(self):
        with pytest.raises(ValidationError):
            BriefSurveyPrompt(
                topic="t", instructions="x" * (BRIEF_PROMPT_MAX_CHARS + 1)
            )


@pytest.mark.unit
class TestBuildSurveyPrompt:
    def test_survey_when_no_instructions_then_topic_only(self):
        survey = BriefSurveyPrompt(topic="school meals")
        assert build_survey_prompt(survey) == (
            "Research the document library to inform an evidence brief on "
            '"school meals".'
        )

    def test_survey_when_instructions_then_exact_text(self):
        survey = BriefSurveyPrompt(topic="school meals", instructions="focus on Kenya")
        assert build_survey_prompt(survey) == (
            "Research the document library to inform an evidence brief on "
            '"school meals". Follow these author instructions closely and let them '
            "drive what you search for — focus your queries on the specific angles, "
            "sectors, regions, populations and outcomes the instructions call for, "
            "not just generic restatements of the topic: focus on Kenya"
        )


@pytest.mark.unit
class TestReviseInstructionLimit:
    """The Edit box's instruction has the same limit as the other prompts."""

    async def _revise(self, instruction: str, **extra):
        from starlette.requests import Request

        from ui.backend.routes import brief as brief_routes
        from ui.backend.schemas import BriefReviseRequest
        from ui.backend.utils.app_limits import limiter

        limiter.enabled = False
        request = Request(
            {
                "type": "http",
                "method": "POST",
                "path": "/brief/revise",
                "headers": [],
                "client": ("1.1.1.1", 1),
                "app": None,
            }
        )
        body = BriefReviseRequest(
            content="Text [1].", instruction=instruction, data_source="wfp", **extra
        )
        # No model configured: a request that clears the limit stops with 503.
        with patch.object(
            brief_routes, "settle_data_source", AsyncMock(return_value="wfp")
        ), patch.object(brief_routes, "_validate_data_source"), patch.object(
            brief_routes, "_resolve_configured_model", return_value=None
        ):
            with pytest.raises(HTTPException) as err:
                await brief_routes.revise_section(request, body, None, None)
        return err.value

    @pytest.mark.asyncio
    async def test_revise_when_instruction_at_limit_then_clears_the_check(self):
        err = await self._revise("x" * BRIEF_PROMPT_MAX_CHARS)
        assert err.status_code == 503

    @pytest.mark.asyncio
    async def test_revise_when_instruction_over_limit_then_rejected(self):
        err = await self._revise("x" * (BRIEF_PROMPT_MAX_CHARS + 1))
        assert err.status_code == 400
        assert err.detail == "instruction is too long"

    @pytest.mark.asyncio
    async def test_revise_when_page_sends_voice_text_then_refused(self):
        err = await self._revise("Shorter", voice_instructions="Plain English.")
        assert err.status_code == 400
        assert "Reload" in err.detail

    @pytest.mark.asyncio
    async def test_revise_when_voice_profile_signed_out_then_refused(self):
        err = await self._revise("Shorter", voice_profile_id=uuid.uuid4())
        assert err.status_code == 400
        assert "Sign in" in err.detail
