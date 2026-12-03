"""Build saved Brief check data for tests, as the check runner stores it."""

import uuid

from ui.backend.services import brief_claim_records as records
from ui.backend.services import saved_brief_evaluation as saved
from ui.backend.services.brief_citations_convert import convert_legacy


def brief_content(section_count=1):
    """A brief with SECTION_COUNT researched sections, each citing one source."""
    source = dict(
        index=1,
        title="Meter log",
        text="Output rose by a third.",
        chunkId="c",
        docId="d1",
    )
    sections = [
        dict(
            id=f"s{n}",
            title=f"Results {n}",
            level=1,
            status="done",
            content="Output rose [1].",
            sources=[source],
        )
        for n in range(1, section_count + 1)
    ]
    return convert_legacy(dict(query="Output", title="Readings", sections=sections))[0]


def graded_section(position=0, content=None):
    """A graded section with two claims, bound as the check runner binds it.

    The first claim's quote is in its source; the second's is not. The quote
    results are not stored yet: see ``records.attach_quote_checks``.
    """
    inputs = list(saved.section_inputs(content or brief_content(position + 1), {}))
    draft, section_id, _ = inputs[position]
    draft.update(
        summary="Output rose [1]. Losses fell [2].",
        sources=[
            dict(index=1, text="Output rose by a third.", docId="d1"),
            dict(index=2, text="Losses fell sharply.", docId="d2"),
        ],
    )
    grades = [
        dict(
            claim=1,
            score=1,
            passed=True,
            reason="In the log.",
            supporting_quotes=[dict(citation=1, quote="Output rose by a third")],
        ),
        dict(
            claim=2,
            score=0,
            passed=False,
            reason="Not there.",
            supporting_quotes=[dict(citation=2, quote="never written anywhere")],
        ),
    ]
    section = saved.section_result(
        draft, [dict(type="brief_factual", claim_grades=grades)], section_id
    )
    records.bind_claims(section, uuid.uuid4(), position * 2)
    section["latency_ms"] = 10
    return section


def claim_grades(section):
    return records._factual(section)["claim_grades"]
