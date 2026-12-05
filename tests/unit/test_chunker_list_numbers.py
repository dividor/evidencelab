"""A list item's number appears once in chunk text.

Building the chunker's text map used to write each list item's number into the
document's own item text. Docling's chunker writes the number again when it
builds the chunk text, so a Word report's chunks read "1.1. 1.1. Training
modules...": 136 doubled numbers in one report's 199 chunks on 4 December 2026,
and 9 in a PDF's.
"""

import pytest
from docling.chunking import HierarchicalChunker
from docling_core.types.doc import DocItemLabel, DoclingDocument

from pipeline.processors.indexing.chunker import PAGE_HEIGHT
from pipeline.processors.indexing.chunker_maps import build_text_elements_map

pytestmark = pytest.mark.unit


def _outputs_doc():
    doc = DoclingDocument(name="report")
    doc.add_text(label=DocItemLabel.TEXT, text="The outputs under Outcome 1 are:")
    outputs = doc.add_list_group()
    for marker, text in [
        ("1.1.", "Training modules for government officials are established."),
        ("1.2.", "Development Agents support adaptation practices."),
    ]:
        doc.add_list_item(text=text, enumerated=True, marker=marker, parent=outputs)
    return doc


def test_build_text_elements_map_when_list_item_then_document_text_unchanged():
    doc = _outputs_doc()

    build_text_elements_map(doc, PAGE_HEIGHT)

    items = [t for t in doc.texts if t.label == DocItemLabel.LIST_ITEM]
    assert items[0].text == "Training modules for government officials are established."


def test_build_text_elements_map_when_list_item_then_map_text_has_its_number():
    doc = _outputs_doc()

    _, fixed_text_map = build_text_elements_map(doc, PAGE_HEIGHT)

    assert "1.2. Development Agents support adaptation practices." in (
        fixed_text_map.values()
    )


def test_chunk_text_when_map_built_first_then_each_number_appears_once():
    doc = _outputs_doc()

    build_text_elements_map(doc, PAGE_HEIGHT)
    text = "\n".join(chunk.text for chunk in HierarchicalChunker().chunk(doc))

    assert text.count("1.1.") == 1
    assert text.count("1.2.") == 1
    assert "1.1. Training modules" in text
