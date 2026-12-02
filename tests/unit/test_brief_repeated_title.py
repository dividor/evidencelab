"""A Brief section's text never repeats the section's own heading.

The page shows the heading above the text. In Demo E2E, GPT-4.1 mini sometimes
began its draft with the heading itself ("### Warning signs of collusion in bid
submissions"), and the reader saw it twice. The writer now drops such a first
line before the draft is checked.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from langchain_core.messages import AIMessage

from ui.backend.auth.schemas import BriefSectionPrompt
from ui.backend.services import assistant_brief_writer as writer

pytestmark = pytest.mark.unit

HEADING = "Warning signs of collusion in bid submissions"
EVIDENCE = {
    7: {
        "global_index": 7,
        "title": "Fraud and Corruption Awareness Handbook",
        "doc_id": "report-7",
        "text": "Bids that are a fixed percentage apart are a red flag. "
        "Losing bidders were hired as subcontractors.",
    }
}
QUOTES = {1: (7, "Bids that are a fixed percentage apart are a red flag.")}
FINDING = "Bids that are a fixed percentage apart are a red flag [1]."
# The writer numbers each citation by its passage, here passage 7.
WRITTEN = "Bids that are a fixed percentage apart are a red flag [7]."


def _no_stream(_event):
    return None


async def _write(raw: str, heading: str = HEADING) -> str:
    reply = SimpleNamespace(ainvoke=AsyncMock(return_value=AIMessage(content=raw)))
    selection = AsyncMock(return_value=(EVIDENCE, ("Source 7: ...", QUOTES), "Bids"))
    section = BriefSectionPrompt(
        outline=[{"title": "Digital detection"}, {"title": heading}], current=1
    )
    with (
        patch.object(writer, "select_brief_evidence", selection),
        patch.object(
            writer, "cite_missing_excerpts", AsyncMock(side_effect=lambda r, *a: r)
        ),
        patch.object(writer, "get_stream_writer", lambda: _no_stream),
    ):
        return await writer.write_grounded_brief(
            heading,
            heading,
            "",
            EVIDENCE,
            {},
            reply,
            None,
            section,
            review_scope=AsyncMock(),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "first_line",
    [
        f"### {HEADING}",
        f"## {HEADING}",
        f"**{HEADING}**",
        HEADING,
        f"1. {HEADING}",
        f"### {HEADING.upper()}",
    ],
)
async def test_section_when_draft_repeats_its_heading_then_it_is_dropped(first_line):
    text = await _write(f"{first_line}\n\n{FINDING}")

    assert text == WRITTEN


@pytest.mark.asyncio
async def test_section_when_draft_opens_with_another_heading_then_it_is_kept():
    # A heading the author asked for is part of the section's body.
    text = await _write(f"### Price patterns\n\n{FINDING}")

    assert text == f"### Price patterns\n\n{WRITTEN}"
