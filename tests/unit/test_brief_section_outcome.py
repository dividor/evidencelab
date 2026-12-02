"""Tests for the sentence that says why a Brief section ended with no text."""

import pytest

from ui.backend.services.brief_section_outcome import SectionWriting

pytestmark = pytest.mark.unit


class TestUnwrittenReason:
    def test_reason_when_search_found_nothing_then_points_at_sources_and_settings(
        self,
    ):
        assert SectionWriting().unwritten_reason() == (
            "Nothing was written: the search found no passages for this section. "
            "Check the brief's sources and search settings."
        )

    def test_reason_when_no_passage_was_kept_then_says_how_many_were_found(self):
        writing = SectionWriting(offered=set(range(78)))
        assert writing.unwritten_reason() == (
            "Nothing was written: the search found 78 passages, and none fit this "
            "section's instructions. Check that the section's guidance matches "
            "the brief's topic and sources."
        )

    def test_reason_when_one_passage_was_found_then_it_is_singular(self):
        reason = SectionWriting(offered={4}).unwritten_reason()
        assert "the search found 1 passage, and none fit" in reason

    def test_reason_when_the_draft_failed_its_checks_then_says_how_many_were_used(
        self,
    ):
        writing = SectionWriting(offered=set(range(78)), picked={3, 9}, drafts=2)
        assert writing.unwritten_reason() == (
            "Nothing was written: the search found 78 passages and the writer "
            "used 2, but no sentence of its draft passed the Brief's checks."
        )

    def test_passages_given_to_several_passes_then_each_counts_once(self):
        writing = SectionWriting()
        writing.offered.update({1, 2})
        writing.offered.update({2, 3})
        assert len(writing.offered) == 3
