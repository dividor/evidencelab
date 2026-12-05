"""When Docling's chunker leaves a table out of a chunk whose text holds it,
the chunker adds the table back. It must not add a table to a chunk that only
shares a year, a repeated cell or a couple of words with it: that copied one
table into 70 chunks of a report, and the copies were indexed as chunk text."""

import pytest
from docling_core.types.doc import DoclingDocument, TableCell, TableData

from pipeline.processors.indexing.chunker import Chunker

pytestmark = pytest.mark.unit


def _table(rows):
    cells = [
        TableCell(
            text=text,
            start_row_offset_idx=r,
            end_row_offset_idx=r + 1,
            start_col_offset_idx=c,
            end_col_offset_idx=c + 1,
        )
        for r, row in enumerate(rows)
        for c, text in enumerate(row)
    ]
    doc = DoclingDocument(name="report")
    return doc.add_table(
        data=TableData(num_rows=len(rows), num_cols=len(rows[0]), table_cells=cells)
    )


# The indicators table of a French WFP report: its header words and its years
# appear all through the report's text.
INDICATORS = _table(
    [
        ["Indicateur", "Valeur", "Année"],
        ["Indice de développement humain", "0,465", "2021"],
        ["PIB par habitant", "1 174 dollars", "2021"],
        ["Taux d'alphabétisation des adultes", "45%", "2021"],
    ]
)
ACRONYMS = _table(
    [
        ["UNHAS", "Service aérien d'aide humanitaire des Nations Unies"],
        ["UNCT", "équipe de pays des Nations Unies"],
        ["PSPP", "plan stratégique de pays provisoire"],
    ]
)


def test_table_matches_chunk_when_only_a_repeated_year_is_shared_then_false():
    # "2021" is in three cells; counted once, it is still only a year.
    chunk = "En 2021, les distributions ont repris dans trois préfectures."
    assert not Chunker()._table_matches_chunk(INDICATORS, chunk)


def test_table_matches_chunk_when_only_years_and_common_words_are_shared_then_false():
    chunk = "Année après année, la valeur des rations a baissé entre 2017 et 2021."
    assert not Chunker()._table_matches_chunk(INDICATORS, chunk)


def test_table_matches_chunk_when_two_of_many_terms_are_mentioned_then_false():
    chunk = "Les vols UNHAS ont permis à l'équipe de pays des Nations Unies d'agir."
    assert not Chunker()._table_matches_chunk(ACRONYMS, chunk)


def test_table_matches_chunk_when_chunk_holds_the_table_text_then_true():
    chunk = (
        "Indicateur Valeur Année\n"
        "Indice de développement humain 0,465 2021\n"
        "PIB par habitant 1 174 dollars 2021\n"
        "Taux d'alphabétisation des adultes 45% 2021"
    )
    assert Chunker()._table_matches_chunk(INDICATORS, chunk)


def test_table_matches_chunk_when_chunk_holds_half_the_table_cells_then_true():
    # A chunk can hold only part of a table that a page break split.
    chunk = (
        "Indicateur Valeur Année\n"
        "Indice de développement humain 0,465 2021\n"
        "PIB par habitant 1 174 dollars 2021"
    )
    assert Chunker()._table_matches_chunk(INDICATORS, chunk)
