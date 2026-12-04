"""A Word document's footnotes go into the body after the paragraph citing them.

Docling puts them, unnumbered, at the end of the document in the furniture
layer, which the chunker leaves out, so no Word footnote reached search.
"""

import zipfile

import pytest
from docling.datamodel.base_models import InputFormat
from docling.document_converter import DocumentConverter
from docling_core.types.doc import ContentLayer, DocItemLabel, TableItem

from pipeline.processors.parsing.word_footnotes import place_word_footnotes

pytestmark = pytest.mark.unit

_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
)
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_TYPES = "application/vnd.openxmlformats-officedocument.wordprocessingml"


def _para(text, note=None, kind="footnote"):
    ref = (
        f'<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr>'
        f'<w:{kind}Reference w:id="{note}"/></w:r>'
        if note
        else ""
    )
    return f"<w:p><w:r><w:t>{text}</w:t></w:r>{ref}</w:p>"


def _notes(kind, notes):
    separators = (
        f'<w:{kind} w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r>'
        f'</w:p></w:{kind}><w:{kind} w:type="continuationSeparator" w:id="0">'
        f"<w:p><w:r><w:continuationSeparator/></w:r></w:p></w:{kind}>"
    )
    body = "".join(
        f'<w:{kind} w:id="{note_id}">{_para(text)}</w:{kind}>'
        for note_id, text in notes
    )
    return f'<?xml version="1.0"?><w:{kind}s {_NS}>{separators}{body}</w:{kind}s>'


def _write_docx(path, body, footnotes, endnotes=()):
    rels = (
        f'<Relationship Id="rId1" Type="{_REL}/footnotes" Target="footnotes.xml"/>'
        f'<Relationship Id="rId2" Type="{_REL}/endnotes" Target="endnotes.xml"/>'
    )
    with zipfile.ZipFile(path, "w") as docx:
        docx.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/'
            'package/2006/content-types"><Default Extension="rels" ContentType='
            '"application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{_TYPES}.'
            'document.main+xml"/><Override PartName="/word/footnotes.xml" '
            f'ContentType="{_TYPES}.footnotes+xml"/><Override PartName='
            f'"/word/endnotes.xml" ContentType="{_TYPES}.endnotes+xml"/></Types>',
        )
        docx.writestr(
            "_rels/.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats'
            f'.org/package/2006/relationships"><Relationship Id="rId1" Type="{_REL}/'
            'officeDocument" Target="word/document.xml"/></Relationships>',
        )
        docx.writestr(
            "word/_rels/document.xml.rels",
            '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats'
            f'.org/package/2006/relationships">{rels}</Relationships>',
        )
        docx.writestr(
            "word/document.xml",
            f'<?xml version="1.0"?><w:document {_NS}><w:body>{body}</w:body>'
            "</w:document>",
        )
        docx.writestr("word/footnotes.xml", _notes("footnote", footnotes))
        docx.writestr("word/endnotes.xml", _notes("endnote", endnotes))


def _table(cell_text, note):
    cell = f"<w:tc>{_para(cell_text, note)}</w:tc>"
    return f"<w:tbl><w:tr>{cell}<w:tc>{_para('2021')}</w:tc></w:tr></w:tbl>"


@pytest.fixture
def report(tmp_path):
    path = tmp_path / "report.docx"
    # Footnote 7 is cited first, so Word numbers it 1; footnote 3 is 2.
    _write_docx(
        path,
        body=(
            _para("Economy grew strongly over the last decade.", note=7)
            + _para("Livestock is mostly privately owned in the country.", note=3)
            + _table("Yield per hectare in the pilot areas", note=9)
            + _para("Water use per person is very high.", note=2, kind="endnote")
            + _para("A closing paragraph with no notes at all.")
        ),
        footnotes=[
            (3, "The livestock subsector is dominated by the private sector."),
            (7, "World Bank (2014): Diversifying the Turkmen Economy."),
            (9, "Ministry of Agriculture survey, 2015."),
        ],
        endnotes=[(2, "Twice the regional average.")],
    )
    return path


def _convert(path):
    converter = DocumentConverter(allowed_formats=[InputFormat.DOCX])
    return converter.convert(source=str(path)).document


def _inside_table(doc, item):
    parent = item.parent.resolve(doc) if item.parent else None
    while parent is not None:
        if isinstance(parent, TableItem):
            return True
        parent = parent.parent.resolve(doc) if parent.parent else None
    return False


def _body_sequence(doc):
    """The body in reading order: each table as "[table]", without the text
    items of its cells."""
    sequence = []
    for item, _level in doc.iterate_items():
        if isinstance(item, TableItem):
            sequence.append("[table]")
        elif getattr(item, "text", None) and not _inside_table(doc, item):
            sequence.append(item.text)
    return sequence


def test_place_word_footnotes_when_cited_then_follow_their_paragraph(report):
    doc = _convert(report)

    result = place_word_footnotes(doc, str(report))

    assert (result.placed, result.at_end) == (4, 0)
    sequence = _body_sequence(doc)
    economy = sequence.index("Economy grew strongly over the last decade.")
    assert sequence[economy + 1] == (
        "1 World Bank (2014): Diversifying the Turkmen Economy."
    )
    livestock = sequence.index("Livestock is mostly privately owned in the country.")
    assert sequence[livestock + 1] == (
        "2 The livestock subsector is dominated by the private sector."
    )


def test_place_word_footnotes_when_cited_in_a_table_then_follow_the_table(report):
    doc = _convert(report)

    place_word_footnotes(doc, str(report))

    sequence = _body_sequence(doc)
    assert sequence[sequence.index("[table]") + 1] == (
        "3 Ministry of Agriculture survey, 2015."
    )


def test_place_word_footnotes_when_endnote_then_numbered_as_word_does(report):
    doc = _convert(report)

    place_word_footnotes(doc, str(report))

    sequence = _body_sequence(doc)
    water = sequence.index("Water use per person is very high.")
    assert sequence[water + 1] == "i Twice the regional average."


def test_place_word_footnotes_when_placed_then_none_left_in_furniture(report):
    doc = _convert(report)

    place_word_footnotes(doc, str(report))

    notes = [t for t in doc.texts if t.label == DocItemLabel.FOOTNOTE]
    assert len(notes) == 4
    assert all(t.content_layer == ContentLayer.BODY for t in notes)


REPORT_MARKDOWN = """\
Economy grew strongly over the last decade.

1 World Bank (2014): Diversifying the Turkmen Economy.

Livestock is mostly privately owned in the country.

2 The livestock subsector is dominated by the private sector.

| Yield per hectare in the pilot areas   | 2021   |
|----------------------------------------|--------|

3 Ministry of Agriculture survey, 2015.

Water use per person is very high.

i Twice the regional average.

A closing paragraph with no notes at all."""


def test_place_word_footnotes_when_placed_then_markdown_matches_reference(report):
    # The whole markdown, so any change Docling or the placement makes to a
    # Word document's text, tables or notes shows up here.
    doc = _convert(report)

    place_word_footnotes(doc, str(report))

    assert doc.export_to_markdown() == REPORT_MARKDOWN


def test_place_word_footnotes_when_document_has_none_then_unchanged(tmp_path):
    path = tmp_path / "plain.docx"
    _write_docx(path, body=_para("Just one paragraph."), footnotes=[])
    doc = _convert(path)
    before = doc.export_to_dict()

    result = place_word_footnotes(doc, str(path))

    assert (result.placed, result.at_end) == (0, 0)
    assert doc.export_to_dict() == before


def test_place_word_footnotes_when_citing_paragraph_missing_then_end(tmp_path):
    # A note cited from a text box, which Docling's body doesn't hold.
    path = tmp_path / "textbox.docx"
    _write_docx(
        path,
        body=_para("Body text that cites nothing at all here."),
        footnotes=[(4, "A note whose reference isn't in the body.")],
    )
    doc = _convert(path)

    result = place_word_footnotes(doc, str(path))

    assert (result.placed, result.at_end) == (0, 1)
    assert _body_sequence(doc)[-1] == "1 A note whose reference isn't in the body."
