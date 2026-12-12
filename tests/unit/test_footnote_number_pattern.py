"""FOOTNOTE_NUMBER reads a footnote's number, and takes no time on any text."""

import time

import pytest

from pipeline.processors.indexing.chunker_post import FOOTNOTE_NUMBER

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "text,number",
    [
        ("[^12] The source.", "12"),
        ("[12] The source.", "12"),
        ("^3 The source.", "3"),
        ("<sup>4</sup> The source.", "4"),
        ("<sup>4</sup>: The source.", "4"),
        ("[[^5]] The source.", "5"),
        ("[^^7] The source.", "7"),
        ("[^[^9] The source.", "9"),
        ("12 The source.", "12"),
    ],
)
def test_footnote_number_when_text_starts_with_one_then_reads_it(text, number):
    match = FOOTNOTE_NUMBER.match(text)
    assert match and match.group(1) == number


@pytest.mark.parametrize("text", ["[^x] 1", "1234 too long", "[^1]:no space"])
def test_footnote_number_when_no_number_at_the_start_then_no_match(text):
    assert FOOTNOTE_NUMBER.match(text) is None


def test_footnote_number_when_many_prefixes_then_answers_at_once():
    # The old pattern took 2.7 s on 24 "[^" and doubled with each one more.
    start = time.perf_counter()
    assert FOOTNOTE_NUMBER.match("[^" * 5000 + "x") is None
    assert time.perf_counter() - start < 0.5
