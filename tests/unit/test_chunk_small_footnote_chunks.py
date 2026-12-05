"""A page's last footnotes reach search even when the chunker puts them alone.

The chunker sometimes puts the last footnotes of a page in a chunk of their
own. Chunks shorter than min_substantive_size were dropped before footnotes
were placed, so those footnotes reached no chunk, even the one citing them.
On 5 December 2026 that lost footnotes 105 and 106 of a synthesis report:
their chunk held 97 characters, under the 100-character minimum. A chunk made
only of footnotes that passes the minimum had the opposite problem: once its
footnotes were copied to the chunk citing them, it stayed in search as a copy.
"""

from unittest.mock import patch

import pytest
from docling_core.types.doc import DocItemLabel, DoclingDocument

from pipeline.processors.indexing import chunker as chunker_mod
from pipeline.processors.indexing.chunker import KEPT_FOR_FOOTNOTES, Chunker

pytestmark = pytest.mark.unit

FOOTNOTE_5 = "5 Malawi (200087), Mozambique (200355)"
FOOTNOTE_6 = "6 Lesotho (200369), Zimbabwe (200453)"
BODY = (
    "Two evaluations found that the agency had planned for handover but over-estimated "
    "national capacities. 5 Three others found too little planning for handover. "
    "6 This held even where conditions were good."
)


def _text(text):
    return {"element_type": "text", "label": "text", "text": text, "page": 1}


def _footnote(text):
    return {
        "element_type": "text",
        "label": "footnote",
        "text": text,
        "is_reference": True,
        "page": 1,
        "position_hint": 900,
    }


def _chunk(*elements):
    return {
        "text": "\n\n".join(e["text"] for e in elements),
        "chunk_elements": list(elements),
        "headings": [],
        "page_num": 1,
    }


def _run(tmp_path, chunks, footnotes, min_size=100):
    """Run Chunker.chunk_document on prepared chunks, skipping only the parsing."""
    doc = DoclingDocument(name="report")
    for text in footnotes:
        doc.add_text(label=DocItemLabel.FOOTNOTE, text=text)
    json_path = tmp_path / "report.json"
    json_path.write_text("{}")
    chunker = Chunker(min_substantive_size=min_size)
    loaded = {
        "doc": doc,
        "text_map": {},
        "images_by_page": {},
        "table_images_meta": {},
    }
    with patch.object(
        Chunker, "_load_document_and_metadata", return_value=loaded
    ), patch.object(
        chunker_mod, "build_text_elements_map", return_value=({}, {})
    ), patch.object(
        chunker_mod, "build_table_index_map", return_value={}
    ), patch.object(
        Chunker, "_chunk_with_hybrid_chunker", return_value=list(range(len(chunks)))
    ), patch.object(
        Chunker,
        "_process_single_chunk",
        side_effect=lambda _d, _c, idx, *_a: chunks[idx],
    ):
        return chunker.chunk_document(str(json_path))


def test_chunk_document_when_cited_footnotes_sit_alone_in_a_small_chunk_then_citer_gets_them(
    tmp_path,
):
    chunks = [_chunk(_text(BODY)), _chunk(_footnote(FOOTNOTE_5), _footnote(FOOTNOTE_6))]

    result = _run(tmp_path, chunks, [FOOTNOTE_5, FOOTNOTE_6])

    assert len(result) == 1
    assert "Malawi (200087), Mozambique (200355)" in result[0]["text"]
    assert "Lesotho (200369), Zimbabwe (200453)" in result[0]["text"]
    assert KEPT_FOR_FOOTNOTES not in result[0]


def test_chunk_document_when_uncited_footnotes_sit_alone_in_a_small_chunk_then_the_chunk_stays(
    tmp_path,
):
    body = BODY.replace(" 5 ", " ").replace(" 6 ", " ")
    chunks = [_chunk(_text(body)), _chunk(_footnote(FOOTNOTE_5))]

    result = _run(tmp_path, chunks, [FOOTNOTE_5])

    assert len(result) == 2
    assert "Malawi (200087), Mozambique (200355)" in result[1]["text"]
    assert all(KEPT_FOR_FOOTNOTES not in chunk for chunk in result)


def test_chunk_document_when_a_small_chunk_has_no_footnotes_then_it_is_still_dropped(
    tmp_path,
):
    chunks = [_chunk(_text(BODY)), _chunk(_text("Page 23"))]

    result = _run(tmp_path, chunks, [])

    assert [chunk["text"] for chunk in result] == [BODY]


def test_chunk_document_when_a_short_chunk_loses_cited_footnotes_then_its_own_text_stays(
    tmp_path,
):
    # Long enough with its footnote, short without it: it was kept before and is still.
    chunks = [
        _chunk(_text(BODY)),
        _chunk(
            _text("Handover was not planned."),
            _footnote(FOOTNOTE_5 + " " * 2 + "x" * 80),
        ),
    ]

    result = _run(tmp_path, chunks, [FOOTNOTE_5])

    assert any("Handover was not planned." in chunk["text"] for chunk in result)


def test_chunk_document_when_a_footnote_only_chunk_is_long_enough_then_no_copy_is_left(
    tmp_path,
):
    # 50 characters is the stock config.json minimum: the footnote chunk passes it.
    chunks = [_chunk(_text(BODY)), _chunk(_footnote(FOOTNOTE_5), _footnote(FOOTNOTE_6))]

    result = _run(tmp_path, chunks, [FOOTNOTE_5, FOOTNOTE_6], min_size=50)

    all_text = "\n".join(chunk["text"] for chunk in result)
    assert len(result) == 1
    assert all_text.count("Malawi (200087), Mozambique (200355)") == 1
    assert all_text.count("Lesotho (200369), Zimbabwe (200453)") == 1
