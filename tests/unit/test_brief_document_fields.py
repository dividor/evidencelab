"""Document fields distinguish evidence when titles and passages are ambiguous."""

import json

import pytest

from ui.backend.services.assistant_graph import _format_search_result
from ui.backend.services.assistant_grounding import (
    MalformedAssistantToolResponse,
    TruncatedAssistantResponse,
    render_evidence,
)
from ui.backend.services.brief_evidence_selection import select_brief_evidence
from ui.backend.services.brief_repetition import remove_repeated_brief_findings

pytestmark = [pytest.mark.asyncio, pytest.mark.unit]


async def test_brief_selection_carries_configured_fields_through_to_the_writer():
    fields = {"src_probe_model": "Probe model", "src_temperature": "Test temperature"}
    evidence = {}
    for index, version in enumerate(["Alpha", "Beta"], start=1):
        result = _format_search_result(
            {
                "title": "Calibration log",
                "text": "The display drifted during calibration.",
                "src_probe_model": version,
                "src_temperature": 0,
                "internal_note": "private",
            },
            fields,
        )
        result["global_index"] = index
        evidence[index] = result

    async def review(system, prompt, history, config, schema):
        assert '"Probe model": "Alpha"' in prompt
        assert '"Probe model": "Beta"' in prompt
        assert '"Test temperature": 0' in prompt
        assert "private" not in prompt
        return schema.validate_python(
            {
                "section_subject": "Beta probe",
                "passages": [{"citation": 2, "subject_line": 0, "finding_lines": [1]}],
            }
        )

    selected, (notes, quotes), _ = await select_brief_evidence(
        "Summarise calibration of Beta probes", evidence, {}, review, None
    )
    assert list(selected) == [2]
    assert quotes == {1: (2, "The display drifted during calibration.")}
    assert '"Probe model": "Beta"' in notes
    assert '"Probe model": "Beta"' in render_evidence(list(selected.values()))


async def test_repetition_requires_evidence_for_every_clause_before_removing_a_finding():
    draft = "The sensor was calibrated [1]. It also drifted under load [1]."
    earlier = [("Setup", "The sensor was calibrated.")]

    async def review(system, request, history, config, schema):
        assert len(json.loads(request)["new_section"]) == 2
        return schema.validate_python(
            {
                "duplicates": [
                    {
                        "id": 1,
                        "pairs": [
                            {
                                "new_clause": "The sensor was calibrated",
                                "existing_clause": "The sensor was calibrated",
                            }
                        ],
                    },
                    {
                        "id": 2,
                        "pairs": [
                            {
                                "new_clause": "It also drifted under load",
                                "existing_clause": "",
                            }
                        ],
                    },
                ]
            }
        )

    kept = await remove_repeated_brief_findings(draft, {}, review, earlier)
    assert kept == "It also drifted under load [1]."


@pytest.mark.parametrize(
    "error_type", [MalformedAssistantToolResponse, TruncatedAssistantResponse]
)
async def test_single_finding_is_compared_with_all_prior_text_after_provider_failure(
    error_type,
):
    earlier = [
        ("Setup", "Earlier readings. " * 120),
        ("Results", "Another reading. " * 120),
    ]
    calls = []

    async def review(system, request, history, config, schema):
        previous = json.loads(request)["previous_sections"]
        calls.append(previous)
        if len(previous) > 1:
            raise error_type("The provider did not complete the comparison")
        return schema.validate_python({"duplicates": []})

    draft = "Temperatures increased [1]."
    assert await remove_repeated_brief_findings(draft, {}, review, earlier) == draft
    assert calls == [[e[1] for e in earlier], [earlier[0][1]], [earlier[1][1]]]


@pytest.mark.parametrize("count", [1, 7])
@pytest.mark.parametrize(
    "error_type", [TruncatedAssistantResponse, MalformedAssistantToolResponse]
)
async def test_unusable_selection_reduces_only_the_affected_request(count, error_type):
    seen = []
    evidence = {
        n: {"title": "Probe readings", "text": f"Sampling interval was {n} minutes."}
        for n in range(1, count + 1)
    }

    async def review(system, prompt, history, config, schema):
        labels = json.loads(prompt.split("Available labels: ")[1].splitlines()[0])
        seen.append(labels)
        if len(labels) > 3 or count == 1:
            raise error_type("The provider could not return this selection")
        return schema.validate_python(
            {
                "section_subject": "Sampling interval",
                "passages": [
                    {"citation": n, "subject_line": 0, "finding_lines": [1]}
                    for n in labels
                ],
            }
        )

    pending = select_brief_evidence(
        "How often were samples taken?", evidence, {}, review, None
    )
    if count == 1:
        with pytest.raises(error_type):
            await pending
        assert seen == [[1]]
    else:
        selected, (_, quotes), _ = await pending
        assert list(selected) == list(evidence)
        assert [citation for citation, _ in quotes.values()] == list(evidence)
        assert seen[0] == list(evidence)


def test_passages_without_findings_do_not_invalidate_selected_evidence():
    from ui.backend.services.brief_evidence_selection import (
        BriefEvidenceSelection,
        _check_selection,
    )

    selection = BriefEvidenceSelection.model_validate(
        {
            "section_subject": "Clinic opening hours",
            "passages": [
                {"citation": 1, "subject_line": 0, "finding_lines": []},
                {"citation": 2, "subject_line": 0, "finding_lines": [1]},
            ],
        }
    )
    selected, issues = _check_selection(
        selection,
        {1: ["Survey"], 2: ["Clinic schedule", "Weekday hours are 08:00 to 16:00."]},
    )
    assert selected == {2: ["Clinic schedule", "Weekday hours are 08:00 to 16:00."]}
    assert issues == []


def test_check_selection_when_finding_line_missing_then_names_valid_range():
    from ui.backend.services.brief_evidence_selection import (
        BriefEvidenceSelection,
        _check_selection,
    )

    selection = BriefEvidenceSelection.model_validate(
        {
            "section_subject": "Clinic opening hours",
            "passages": [{"citation": 4, "subject_line": 0, "finding_lines": [1, 9]}],
        }
    )
    _, issues = _check_selection(
        selection, {4: ["Clinic schedule", "Weekday hours", "Weekend hours"]}
    )
    assert issues == ["Select finding lines from 1 to 2 in [4]."]
