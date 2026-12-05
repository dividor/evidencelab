"""Which chunk items have no element, so a chunk holding them keeps its text."""

import pytest
from docling_core.types.doc import BoundingBox, DocItem, DocItemLabel, ProvenanceItem

from pipeline.processors.indexing.chunker import _text_without_geometry

pytestmark = pytest.mark.unit


def _item(label, with_bbox):
    prov = (
        [
            ProvenanceItem(
                page_no=1, bbox=BoundingBox(l=0, t=10, r=10, b=0), charspan=(0, 1)
            )
        ]
        if with_bbox
        else []
    )
    return DocItem(self_ref="#/texts/0", label=label, prov=prov)


@pytest.mark.parametrize(
    "label", [DocItemLabel.TEXT, DocItemLabel.FOOTNOTE, DocItemLabel.LIST_ITEM]
)
def test_text_without_geometry_when_word_text_item_then_true(label):
    # The chunker hands items over as plain DocItems, without their text.
    assert _text_without_geometry(_item(label, with_bbox=False))


def test_text_without_geometry_when_pdf_text_item_then_false():
    assert not _text_without_geometry(_item(DocItemLabel.TEXT, with_bbox=True))


@pytest.mark.parametrize("label", [DocItemLabel.TABLE, DocItemLabel.PICTURE])
def test_text_without_geometry_when_table_or_picture_then_false(label):
    assert not _text_without_geometry(_item(label, with_bbox=False))
