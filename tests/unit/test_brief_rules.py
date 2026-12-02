"""Each Brief writing rule changes only its own step, and rules resolve per group."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from langchain_core.messages import AIMessage

from ui.backend.auth.schemas import BriefRunCreate, BriefSectionPrompt
from ui.backend.services import assistant_brief_writer as writer
from ui.backend.services import assistant_grounding as grounding
from ui.backend.services import assistant_research as research
from ui.backend.services.assistant_grounding import (
    BriefProseCheck,
    CitationCheck,
    CitationReview,
    CitationVerdict,
    EvidenceQuote,
    citation_issues,
    numbered_sentences,
)
from ui.backend.services.assistant_sentences import (
    draft_sentences,
    extract_section_labels,
)
from ui.backend.services.brief_rules import (
    ALL_ON,
    BRIEF_RULES,
    SWITCHABLE_KEYS,
    BriefRules,
    applying_brief_rules,
    brief_rule_on,
    brief_rules_for_groups,
    brief_rules_listing,
    validate_brief_rules,
)
from ui.backend.services.citation_fidelity import split_sentences

pytestmark = pytest.mark.unit

EVIDENCE = {
    7: {
        "global_index": 7,
        "title": "School meals evaluation",
        "doc_id": "report-7",
        "text": "Attendance rose by a tenth in 2023. Meals reached every school. "
        "The kitchen roof leaked.",
    }
}
QUOTES = {1: (7, "Attendance rose by a tenth in 2023.")}
CITED = "Attendance rose by a tenth in 2023 [1]."


def rules_off(*keys: str):
    return applying_brief_rules(BriefRules(frozenset(keys)))


def no_stream(_event):
    return None


# ---- The list, the stored setting and the groups ----


def test_brief_rules_listing_when_read_then_22_named_rules_with_known_dependencies():
    listing = brief_rules_listing()
    keys = [row["key"] for row in listing]
    assert len(keys) == len(set(keys)) == len(BRIEF_RULES) == 22
    assert {row["needs"] for row in listing} - {None} <= set(keys)
    assert [row["key"] for row in listing if row["setting"]] == ["citationCheck"]
    assert SWITCHABLE_KEYS == set(keys) - {"citationCheck"}
    assert all(row["name"] and row["whenOn"] and row["whenOff"] for row in listing)


@pytest.mark.parametrize(
    "stored", [{"noSuchRule": False}, {"cutToTarget": "off"}, ["cutToTarget"]]
)
def test_validate_brief_rules_when_unknown_or_not_on_off_then_422(stored):
    with pytest.raises(HTTPException) as caught:
        validate_brief_rules({"briefRules": stored})
    assert caught.value.status_code == 422


def test_validate_brief_rules_when_valid_or_empty_then_kept_or_removed():
    settings = {"briefRules": {"cutToTarget": False, "secondAttempt": True}}
    validate_brief_rules(settings)
    assert settings == {"briefRules": {"cutToTarget": False, "secondAttempt": True}}
    empty = {"briefRules": {}}
    validate_brief_rules(empty)
    assert empty == {}


def test_brief_rules_for_groups_when_groups_disagree_then_first_group_that_set_it_wins():
    unset = SimpleNamespace(search_settings=None)
    first = SimpleNamespace(search_settings={"briefRules": {"cutToTarget": False}})
    second = SimpleNamespace(
        search_settings={"briefRules": {"cutToTarget": True, "secondAttempt": False}}
    )
    assert brief_rules_for_groups([unset, first, second]).off == {
        "cutToTarget",
        "secondAttempt",
    }
    assert brief_rules_for_groups([second, first]).off == {"secondAttempt"}
    assert brief_rules_for_groups([]) == ALL_ON


def test_brief_rules_from_settings_when_experiment_reads_a_group_then_only_false_is_off():
    rules = BriefRules.from_settings(
        {"briefRules": {"cutToTarget": False, "secondAttempt": True}}
    )
    assert rules.off == {"cutToTarget"}
    assert BriefRules.from_settings(None) == ALL_ON


def test_applying_brief_rules_when_block_ends_then_every_rule_is_on_again():
    assert brief_rule_on("cutToTarget")
    with rules_off("cutToTarget"):
        assert not brief_rule_on("cutToTarget")
        assert brief_rule_on("secondAttempt")
    assert brief_rule_on("cutToTarget")


def test_brief_run_create_when_rules_were_off_then_run_records_them():
    run = BriefRunCreate(
        mode="generate", content="Text [1].", rules_off=["cutToTarget"]
    )
    assert run.to_run()["rulesOff"] == ["cutToTarget"]
    assert "rulesOff" not in BriefRunCreate(mode="generate", content="T").to_run()
    with pytest.raises(ValueError):
        BriefRunCreate(mode="generate", content="T", rules_off=["noSuchRule"])


# ---- What the writer is given ----


@pytest.mark.asyncio
@pytest.mark.parametrize(("off", "whole"), [((), False), (("pickedSentences",), True)])
async def test_select_brief_evidence_when_picked_sentences_off_then_writer_sees_whole_passage(
    off, whole
):
    from ui.backend.services.brief_evidence_selection import (
        BriefEvidenceSelection,
        select_brief_evidence,
    )

    selection = BriefEvidenceSelection(
        section_subject="School meals",
        passages=[{"citation": 7, "subject_line": 2, "finding_lines": [1]}],
    )
    with rules_off(*off):
        _, (excerpts, _), _ = await select_brief_evidence(
            "Write about meals", EVIDENCE, {}, AsyncMock(return_value=selection), 100
        )
    assert "Attendance rose by a tenth in 2023." in excerpts
    assert ("The kitchen roof leaked." in excerpts) is whole


def test_admit_passages_when_there_is_no_limit_then_every_passage_is_admitted():
    results = [
        {"global_index": i, "text": "A finding.", "doc_id": f"r{i}", "title": "T"}
        for i in range(20)
    ]
    assert len(research._admit_passages(results, [], 12)) == 12
    assert len(research._admit_passages(results, [], None)) == 20


@pytest.mark.parametrize(
    ("off", "brief", "expected"),
    [
        ((), True, 12),
        (("firstTwelvePassages",), True, None),
        (("firstTwelvePassages",), False, 12),
    ],
)
def test_build_research_agent_when_first_twelve_off_then_brief_takes_every_passage(
    off, brief, expected
):
    from ui.backend.services import assistant_graph

    captured = {}

    def workflow(llm, tracker, planner, writer, limits, opening, **kwargs):
        captured["limits"] = limits
        captured["rules"] = kwargs["brief_rules"]
        return object()

    section = (
        BriefSectionPrompt(outline=[{"title": "Findings"}], current=0)
        if brief
        else None
    )
    rules = BriefRules(frozenset(off))
    with (
        patch.object(assistant_graph, "build_research_workflow", workflow),
        patch.object(assistant_graph, "SearchTracker", lambda *args: object()),
    ):
        assistant_graph.build_research_agent(
            object(), "uneg", brief_section=section, brief_rules=rules
        )
    assert captured["limits"].initial_passages == expected
    assert captured["rules"] is rules


# ---- What each sentence must pass ----


@pytest.mark.parametrize(("off", "kept"), [((), False), (("dropUncited",), True)])
def test_brief_draft_text_when_drop_uncited_off_then_uncited_sentence_stays(off, kept):
    draft = f"{CITED} Teachers were pleased."
    with rules_off(*off):
        text, issues, prepared = writer._brief_draft_text(
            draft, EVIDENCE, set(), QUOTES
        )
        fitted, _ = writer._fit_section_to_target(text, None)
    assert ("Teachers were pleased." in text) is kept
    assert ("Teachers were pleased." in fitted) is kept
    assert bool(issues) is not kept
    assert list(prepared) == ["Attendance rose by a tenth in 2023 [7]."]


def test_citation_issues_when_drop_uncited_off_then_uncited_brief_sentence_is_kept():
    sentences = numbered_sentences("Teachers were pleased.")
    verdict = CitationCheck.model_validate(
        {"scope_issues": [], "sentences": [{"id": 1, "status": "non_factual"}]}
    )
    assert citation_issues(sentences, {}, verdict, brief_section=True)[1] == set()
    with rules_off("dropUncited"):
        assert citation_issues(sentences, {}, verdict, brief_section=True) == ([], {1})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("off", "matched"), [((), True), (("addMissingCitations",), False)]
)
async def test_match_draft_citations_when_rule_off_then_matcher_is_not_called(
    off, matched
):
    matcher = AsyncMock(return_value="Matched [1].")
    with patch.object(writer, "cite_missing_excerpts", matcher), rules_off(*off):
        raw, retry = await writer._match_draft_citations(
            "Unmatched.", "", QUOTES, {}, AsyncMock(), True, no_stream
        )
    assert matcher.await_count == int(matched)
    assert raw == ("Matched [1]." if matched else "Unmatched.")
    assert retry is False


def test_citation_issues_when_quotes_rule_off_then_unfound_support_is_accepted():
    sentences = numbered_sentences("The pilot reached more schools in 2023 [1].")
    evidence = {1: "The pilot reached 50 schools in 2023."}
    verdict = CitationCheck.model_validate(
        {
            "scope_issues": [],
            "sentences": [
                {
                    "id": 1,
                    "status": "supported",
                    "quotes": [{"citation": 1, "quote": "words not in the passage"}],
                }
            ],
        }
    )
    assert citation_issues(sentences, evidence, verdict, brief_section=True)[1] == set()
    with rules_off("quotesInPassage"):
        assert citation_issues(sentences, evidence, verdict, brief_section=True) == (
            [],
            {1},
        )


@pytest.mark.parametrize(("off", "copies"), [((), 1), (("dropRepeatsInSection",), 2)])
def test_brief_draft_text_when_repeats_rule_off_then_repeat_stays(off, copies):
    with rules_off(*off):
        text, _, _ = writer._brief_draft_text(
            f"{CITED} {CITED}", EVIDENCE, set(), QUOTES
        )
    assert text.count("Attendance rose") == copies


@pytest.mark.asyncio
async def test_remove_repeated_findings_when_repeats_in_section_off_then_no_check():
    from ui.backend.services.brief_repetition import remove_repeated_brief_findings

    text = "Attendance rose [1]. Attendance went up [2]."
    request = AsyncMock()
    with rules_off("dropRepeatsInSection"):
        assert await remove_repeated_brief_findings(text, {}, request, []) == text
    request.assert_not_awaited()


@pytest.mark.parametrize(
    ("off", "siblings", "earlier"),
    [
        ((), 1, 1),
        (("dropRepeatsAcrossSections",), 0, 1),
        (("dropRepeatsInSection",), 1, 0),
    ],
)
def test_compared_findings_when_repeat_rules_off_then_those_findings_are_not_compared(
    off, siblings, earlier
):
    section = BriefSectionPrompt(
        outline=[
            {"title": "Context", "content": "Rainfall failed in 2022 [3]."},
            {"title": "Findings"},
        ],
        current=1,
    )
    with rules_off(*off):
        existing, prior = writer._compared_findings(
            section, "### Findings\n\nAttendance rose [1]."
        )
    assert len(existing) == siblings
    assert bool(prior) is bool(earlier)


# ---- Checks by a second model call ----


@pytest.mark.asyncio
@pytest.mark.parametrize(("off", "scoped"), [((), True), (("scopeReview",), False)])
async def test_verify_draft_findings_when_scope_review_off_then_it_is_skipped(
    off, scoped
):
    scope = AsyncMock(return_value=(CITED, []))
    check = AsyncMock(return_value=CitationReview([], CITED))
    section = BriefSectionPrompt(outline=[{"title": "Findings"}], current=0)
    with (
        patch.object(writer, "review_finding_scope", scope),
        patch.object(writer, "check_answer_citations", check),
        rules_off(*off),
    ):
        text, _ = await writer._verify_draft_findings(
            CITED,
            {},
            [],
            "Findings",
            "",
            "",
            EVIDENCE,
            {},
            AsyncMock(),
            AsyncMock(),
            section,
        )
    assert scope.await_count == int(scoped)
    check.assert_awaited_once()
    assert text == CITED


@pytest.mark.asyncio
@pytest.mark.parametrize(("off", "kept"), [((), False), (("sourceNames",), True)])
async def test_check_answer_citations_when_source_names_off_then_named_country_is_kept(
    off, kept
):
    evidence = {1: {**EVIDENCE[7], "global_index": 1}}
    verdict = CitationVerdict(
        status="supported",
        quotes=[EvidenceQuote(citation=1, quote="Attendance rose by a tenth")],
    )
    request = AsyncMock(
        return_value=SimpleNamespace(scope_issues=[], sentence_1=verdict)
    )
    names = patch.object(
        grounding,
        "source_attribution_issues",
        lambda sentences, evidence: {1: "The report is about another country."},
    )
    with names, rules_off(*off):
        review = await grounding.check_answer_citations(
            "Attendance rose by a tenth in 2023 [1].",
            "Findings",
            "",
            evidence,
            {},
            request,
            brief_section=True,
        )
    assert bool(review.supported_text) is kept


# ---- Editorial review ----


def workflow_for_review(results=()):
    workflow = object.__new__(research.ResearchWorkflow)
    workflow.tracker = SimpleNamespace(all_results=list(results))
    workflow.limits = research.ResearchLimits(searches=1)
    return workflow


@pytest.mark.asyncio
async def test_reviewed_brief_draft_when_editorial_review_off_then_draft_is_not_reviewed():
    write = AsyncMock(return_value=CITED)
    review = AsyncMock(return_value=["The draft ignores the prompt."])
    with rules_off("editorialReview"):
        draft = await workflow_for_review()._reviewed_brief_draft(
            write, review, EVIDENCE, None
        )
    assert draft == CITED
    review.assert_not_awaited()
    write.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("off", "result"), [((), ""), (("withholdFailed",), "Revision [1].")]
)
async def test_final_brief_review_when_withhold_off_then_failed_section_is_kept(
    off, result
):
    review = AsyncMock(return_value=["Still off topic."])
    trim = AsyncMock(return_value="")
    with (
        patch.object(research, "review_remaining_prose", trim),
        patch.object(research, "get_stream_writer", lambda: no_stream),
        rules_off(*off),
    ):
        text = await research.ResearchWorkflow._final_brief_review(
            "Draft [1].", "Revision [1].", ["Off topic."], review
        )
    assert text == result
    trim.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(("off", "trimmed"), [((), 1), (("trimListedSentences",), 0)])
async def test_final_brief_review_when_trim_off_then_listed_sentences_stay(
    off, trimmed
):
    trim = AsyncMock(return_value="Trimmed [1].")
    with (
        patch.object(research, "review_remaining_prose", trim),
        patch.object(research, "get_stream_writer", lambda: no_stream),
        rules_off(*off),
    ):
        text = await research.ResearchWorkflow._final_brief_review(
            "Draft [1].", "Revision [1].", ["Off topic."], AsyncMock(return_value=["x"])
        )
    assert trim.await_count == trimmed
    assert text == ("Trimmed [1]." if trimmed else "")


@pytest.mark.asyncio
@pytest.mark.parametrize(("off", "issue"), [((), True), (("citedOpening",), False)])
async def test_review_brief_prose_when_cited_opening_off_then_uncited_opening_passes(
    off, issue
):
    request = AsyncMock(return_value=BriefProseCheck(verdict="accept", issues=[]))
    with rules_off(*off):
        issues = await grounding.review_brief_prose(
            "Teachers were pleased. Attendance rose [1].", "Findings", {}, request
        )
    assert bool(issues) is issue


# ---- Length ----


def test_length_rules_when_switched_off_then_their_limits_are_lifted():
    assert writer._cut_target(100) == 100
    assert writer._rewrite_for_length(200, 100) is True
    assert writer._length_floor(100) == 85
    assert writer._writing_attempts("") == 2
    assert writer._writing_attempts("Earlier text [1].") == 1
    with rules_off("cutToTarget", "rewriteLong", "lengthenShort", "secondAttempt"):
        assert writer._cut_target(100) is None
        assert writer._rewrite_for_length(200, 100) is False
        assert writer._length_floor(100) == 1
        assert writer._writing_attempts("") == 1


@pytest.mark.asyncio
async def test_short_section_when_lengthen_off_then_nothing_is_added():
    write, review = AsyncMock(), AsyncMock()
    with rules_off("lengthenShort"):
        result = await writer.develop_short_brief(
            CITED, 100, EVIDENCE, write, review, retrieved=[]
        )
    assert result == CITED
    write.assert_not_awaited()


@pytest.mark.asyncio
async def test_reviewed_brief_draft_when_lengthen_off_then_short_draft_is_not_rewritten():
    write = AsyncMock(return_value=CITED)
    with rules_off("lengthenShort"):
        draft = await workflow_for_review([EVIDENCE[7]])._reviewed_brief_draft(
            write, AsyncMock(return_value=[]), {}, 100
        )
    assert draft == CITED
    write.assert_awaited_once()


# ---- Headings and lists ----


def test_draft_sentences_when_numbered_headings_off_then_heading_is_split():
    text = "### 1. Coverage\n\nMeals reached every school [1]."
    assert draft_sentences(text)[0] == "### 1. Coverage"
    with rules_off("numberedHeadings"):
        assert draft_sentences(text) == split_sentences(text)
        assert draft_sentences(text)[:2] == ["### 1.", "Coverage"]


def test_extract_section_labels_when_list_introductions_off_then_line_is_a_finding():
    raw = "The programme should:\n- Extend meals to every school [1]."
    body, _ = extract_section_labels(raw)
    assert "The programme should:" not in body
    with rules_off("listIntroductions"):
        body, _ = extract_section_labels(raw)
    assert "The programme should:" in body


def test_finished_section_when_orphan_rule_off_then_introduction_without_list_stays():
    text = "The programme should:\n\nAttendance rose [1]."
    assert writer._finished_section(text) == "Attendance rose [1]."
    with rules_off("orphanIntroductions"):
        assert writer._finished_section(text) == text


@pytest.mark.asyncio
async def test_added_paragraph_when_heading_rule_off_then_it_goes_at_the_end_unreviewed():
    draft = "### Main findings\n\nThe team inspected the valve [1]."
    addition = "### Main findings\n\nThe seal had worn [3]. A spare was fitted [3]."
    write, review = AsyncMock(return_value=addition), AsyncMock(return_value=[])
    with rules_off("additionUnderHeading", "editorialReview"):
        result = await writer.develop_short_brief(
            draft, 40, {}, write, review, retrieved=[]
        )
    assert result == f"{draft}\n\n{addition}"
    review.assert_not_awaited()


# ---- Everything on, and everything off ----


async def write_section(raw: str):
    reply = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=raw)))
    selection = AsyncMock(return_value=(EVIDENCE, ("Source 7: ...", QUOTES), "Meals"))
    section = BriefSectionPrompt(outline=[{"title": "Findings"}], current=0)
    with (
        patch.object(writer, "select_brief_evidence", selection),
        patch.object(
            writer, "cite_missing_excerpts", AsyncMock(side_effect=lambda r, *a: r)
        ),
        patch.object(writer, "get_stream_writer", lambda: no_stream),
    ):
        text = await writer.write_grounded_brief(
            "Findings",
            "Findings",
            "",
            EVIDENCE,
            {},
            reply,
            None,
            section,
            review_scope=AsyncMock(),
        )
    return text, reply.ainvoke.await_count


async def write_counted(selection, raw=CITED):
    """Write a section and return its text with the writer's own counts."""
    from ui.backend.services.brief_section_outcome import SectionWriting

    writing = SectionWriting()
    reply = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=raw)))
    section = BriefSectionPrompt(outline=[{"title": "Findings"}], current=0)
    with (
        patch.object(
            writer, "select_brief_evidence", AsyncMock(return_value=selection)
        ),
        patch.object(
            writer, "cite_missing_excerpts", AsyncMock(side_effect=lambda r, *a: r)
        ),
        patch.object(writer, "get_stream_writer", lambda: no_stream),
    ):
        text = await writer.write_grounded_brief(
            "Findings",
            "Findings",
            "",
            EVIDENCE,
            {},
            reply,
            None,
            section,
            review_scope=AsyncMock(),
            writing=writing,
        )
    return text, writing, reply.ainvoke.await_count


@pytest.mark.asyncio
async def test_write_grounded_brief_when_no_passage_is_kept_then_counts_say_so():
    text, writing, calls = await write_counted(({}, ("", {}), "Meals"))

    assert text == ""
    assert writing.offered == set(EVIDENCE)
    assert writing.picked == set()
    assert (writing.drafts, calls) == (0, 0)


@pytest.mark.asyncio
async def test_write_grounded_brief_when_a_draft_is_written_then_counts_the_passages_used():
    text, writing, calls = await write_counted(
        (EVIDENCE, ("Source 7: ...", QUOTES), "Meals")
    )

    assert text
    assert writing.picked == set(EVIDENCE)
    assert writing.drafts == calls >= 1


@pytest.mark.asyncio
async def test_write_grounded_brief_when_every_rule_is_on_then_uncited_sentence_is_dropped():
    # A numbered subheading. The section's own title, "Findings", would be
    # dropped as a repeat (test_brief_repeated_title.py).
    raw = f"### 1. Attendance\n\n{CITED} Teachers were pleased."
    with applying_brief_rules(ALL_ON):
        text, calls = await write_section(raw)
    assert text == "### 1. Attendance\n\nAttendance rose by a tenth in 2023 [7]."
    assert calls == 1


@pytest.mark.asyncio
async def test_write_grounded_brief_when_every_rule_is_off_then_a_section_is_still_written():
    raw = f"### 1. Attendance\n\n{CITED} Teachers were pleased. {CITED}"
    with rules_off(*SWITCHABLE_KEYS):
        text, calls = await write_section(raw)
    assert text.startswith("### 1. Attendance\n\n")
    assert "Teachers were pleased." in text
    assert text.count("Attendance rose") == 2
    assert calls == 1
