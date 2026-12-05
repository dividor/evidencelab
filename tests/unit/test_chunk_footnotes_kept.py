"""Every footnote stays in at least one chunk.

Post-processing moves a footnote into the chunk that refers to it. It used to
remove a footnote from its own chunk whenever that chunk didn't refer to it,
even when no chunk did. A reference is only found when its number follows a
full stop or comma and a space, or is written ^N; markers joined to the word
("programme,2", "work11") or lost in parsing went unfound. On 3 December 2026
that took 17 of 140 footnotes out of every chunk of one evaluation report, 33
of 162 of another, and so out of search.
"""

import pytest
from docling_core.types.doc import DocItemLabel, DoclingDocument

from pipeline.processors.indexing.chunker_post import post_process_chunks

pytestmark = pytest.mark.unit


def _doc(*footnotes):
    doc = DoclingDocument(name="report")
    for text in footnotes:
        doc.add_text(label=DocItemLabel.FOOTNOTE, text=text)
    return doc


def _text(text):
    return {"element_type": "text", "label": "text", "text": text, "page": 1}


def _footnote(text, page=1):
    return {
        "element_type": "text",
        "label": "footnote",
        "text": text,
        "is_reference": True,
        "page": page,
        "position_hint": 900,
    }


def _chunk(index, *elements):
    return {
        "text": "",
        "chunk_elements": list(elements),
        "headings": [],
        "page_num": 1,
        "chunk_index": index,
    }


FOOTNOTE_2 = "2 USDA Local and Regional Procurement (LRP-441-2019-011-00)"
FOOTNOTE_5 = "5 Interview with provincial government staff."


def test_post_process_when_no_chunk_refers_to_a_footnote_then_it_stays_in_its_chunk():
    # The marker is joined to the word, so no reference to footnote 2 is found.
    chunks = [
        _chunk(0, _text("The Local and Regional Procurement programme,2 which")),
        _chunk(1, _text("Schools received meals."), _footnote(FOOTNOTE_2)),
    ]

    post_process_chunks(_doc(FOOTNOTE_2), chunks)

    assert "USDA Local and Regional Procurement" in chunks[1]["text"]


def test_post_process_when_another_chunk_refers_to_a_footnote_then_it_moves_there():
    chunks = [
        _chunk(0, _text("Officials were interviewed. 5 They said")),
        _chunk(1, _text("Schools received meals."), _footnote(FOOTNOTE_5)),
    ]

    post_process_chunks(_doc(FOOTNOTE_5), chunks)

    assert "Interview with provincial government staff" in chunks[0]["text"]
    assert "Interview with provincial government staff" not in chunks[1]["text"]


def test_post_process_when_a_chunk_refers_to_its_own_footnote_then_it_stays():
    chunks = [
        _chunk(
            0,
            _text("Officials were interviewed. 5 They said"),
            _footnote(FOOTNOTE_5),
        ),
    ]

    post_process_chunks(_doc(FOOTNOTE_5), chunks)

    assert "Interview with provincial government staff" in chunks[0]["text"]


def test_post_process_when_footnotes_are_unreferenced_then_none_is_lost():
    footnotes = [f"{n} Source number {n}." for n in range(1, 6)]
    chunks = [
        _chunk(n, _text(f"Paragraph {n} without a marker."), _footnote(text))
        for n, text in enumerate(footnotes)
    ]

    post_process_chunks(_doc(*footnotes), chunks)

    all_text = "\n".join(chunk["text"] for chunk in chunks)
    for n in range(1, 6):
        assert f"Source number {n}." in all_text
