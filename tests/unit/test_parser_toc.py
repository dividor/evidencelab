from pipeline.processors.parsing import parser_toc


def test_normalize_toc_mixed_levels_handles_numbered_hierarchy():
    toc = "\n".join(
        [
            "[H1] Executive Summary | page i",
            "  [H2] 1. Introduction | page 1",
            "    [H3] 1.1 Background | page 2",
            "    [H3] 2. Evaluation findings | page 5",
            "      [H4] 2.1 Details | page 6",
        ]
    )
    normalized = parser_toc.normalize_toc_mixed_levels(toc).splitlines()

    assert normalized[0].startswith("[H1] Executive Summary")
    assert normalized[1].startswith("[H1] 1. Introduction")
    assert normalized[2].startswith("  [H2] 1.1 Background")
    assert normalized[3].startswith("[H1] 2. Evaluation findings")
    assert normalized[4].startswith("  [H2] 2.1 Details")


def test_normalize_toc_mixed_levels_does_not_promote_front_sections():
    toc = "\n".join(
        [
            "[H1] Executive Summary | page 5 (i) [Front]",
            "  [H2] 1. Introduction | page 6 (ii) [Front]",
            "    [H3] 1.1 Background | page 7 (iii) [Front]",
        ]
    )
    normalized = parser_toc.normalize_toc_mixed_levels(toc).splitlines()

    assert normalized[0].startswith("[H1] Executive Summary")
    assert normalized[1].startswith("  [H2] 1. Introduction")
    assert normalized[2].startswith("    [H3] 1.1 Background")


def test_annotate_toc_with_front_matter_requires_three_romans():
    toc = "\n".join(
        [
            "[H1] Executive Summary | page 5",
            "[H1] Introduction | page 7",
        ]
    )
    roman_labels = {5: "i", 6: "ii"}
    annotated = parser_toc.annotate_toc_with_front_matter(toc, roman_labels, 30)
    assert "[Front]" not in annotated

    roman_labels = {5: "i", 6: "ii", 7: "iii"}
    annotated = parser_toc.annotate_toc_with_front_matter(toc, roman_labels, 30)
    assert "[Front]" in annotated


def test_annotate_toc_with_front_matter_removes_invalid_front():
    toc = "\n".join(
        [
            "[H1] Executive Summary | page 5 [Front]",
            "[H1] Introduction | page 7 [Front]",
        ]
    )
    roman_labels = {5: "I"}
    annotated = parser_toc.annotate_toc_with_front_matter(toc, roman_labels, 30)
    assert "[Front]" not in annotated


def test_annotate_toc_with_front_matter_allows_uppercase_if_no_lower_run():
    toc = "\n".join(
        [
            "[H1] Executive Summary | page 5",
            "[H1] Introduction | page 7",
        ]
    )
    roman_labels = {5: "I", 6: "II", 7: "III"}
    annotated = parser_toc.annotate_toc_with_front_matter(toc, roman_labels, 30)
    assert "[Front]" in annotated


def test_annotate_toc_with_front_matter_ignores_uppercase_after_lower_run():
    toc = "\n".join(
        [
            "[H1] Executive Summary | page 5",
            "[H1] Introduction | page 7",
            "[H1] Conclusions | page 10",
        ]
    )
    roman_labels = {5: "i", 6: "ii", 7: "iii", 10: "V"}
    annotated = parser_toc.annotate_toc_with_front_matter(toc, roman_labels, 30)
    assert "page 10 (V) [Front]" not in annotated


def test_annotate_toc_with_front_matter_stops_on_reset_to_i():
    toc = "\n".join(
        [
            "[H1] Executive Summary | page 5",
            "[H1] Introduction | page 7",
            "[H1] Results | page 10",
        ]
    )
    roman_labels = {5: "i", 6: "ii", 7: "iii", 10: "i"}
    annotated = parser_toc.annotate_toc_with_front_matter(toc, roman_labels, 30)
    assert "page 10 (i) [Front]" not in annotated


# A Word document's contents list. Docling read its headings from the Word
# heading styles; a Word file has no pages, so docling gives them none.
WORD_DOCLING_TOC = "\n".join(
    [
        "  [H2] Executive summary | page ?",
        "  [H2] 1 Introduction | page ?",
        "    [H3] 1.1 Purpose & scope | page ?",
    ]
)
# The same document's markdown. Its printed contents list comes through as
# plain numbered lines ending in a tab and a page number, and Markdown escapes
# the ampersand.
WORD_MARKDOWN = "\n".join(
    [
        "1.1. Purpose &amp; scope\t16",
        "## Executive summary",
        "## 1 Introduction",
        "### 1.1 Purpose & scope",
        "1. Project Identification Form (PIF)",
    ]
)


def _word_toc(tmp_path, docling_toc: str) -> str:
    from pipeline.processors.parsing.parser import ParseProcessor
    from pipeline.processors.parsing.toc_fallback import maybe_generate_fallback_toc

    markdown = tmp_path / "report.md"
    markdown.write_text(WORD_MARKDOWN, encoding="utf-8")
    parser = ParseProcessor(output_dir=str(tmp_path))
    return maybe_generate_fallback_toc(
        parser, docling_toc, markdown, str(tmp_path / "report.docx")
    )


def test_word_toc_when_docling_found_headings_then_uses_them(tmp_path):
    toc = _word_toc(tmp_path, WORD_DOCLING_TOC)

    titles = [line.split("] ", 1)[1].split(" | ")[0] for line in toc.splitlines()]
    assert titles == ["Executive summary", "1 Introduction", "1.1 Purpose & scope"]


def test_word_toc_when_docling_found_headings_then_they_are_on_page_one(tmp_path):
    # Every chunk of a Word document is on page 1, so its headings are too, and
    # each line keeps the "| page N" form every reader of the list expects.
    toc = _word_toc(tmp_path, WORD_DOCLING_TOC)

    assert [line.rsplit(" | ", 1)[1] for line in toc.splitlines()] == ["page 1"] * 3


def test_word_toc_when_docling_found_no_headings_then_scans_the_markdown(tmp_path):
    toc = _word_toc(tmp_path, "")

    assert "[H2] 1. Project Identification Form (PIF) | page 1" in toc


# A Word report's contents list as Docling gives it. Docling numbers Word's
# Heading 1 as level 1 and the list adds one, so it starts at H2. "List of
# tables" is a Heading 2 in Word, but Docling numbers it "1" because it comes
# before the first numbered chapter.
WORD_LEVELS_TOC = "\n".join(
    [
        "  [H2] Table of Contents | page 1",
        "    [H3] 1 List of tables | page 1",
        "    [H3] 2 List of Figures | page 1",
        "  [H2] 1 Introduction | page 1",
        "      [H3] 1.1 Purpose & scope | page 1",
    ]
)


def test_normalize_toc_levels_when_word_document_then_keeps_style_levels():
    expected = [
        "[H1] Table of Contents | page 1",
        "  [H2] 1 List of tables | page 1",
        "  [H2] 2 List of Figures | page 1",
        "[H1] 1 Introduction | page 1",
        "  [H2] 1.1 Purpose & scope | page 1",
    ]
    for name in ("report.docx", "REPORT.DOCX", "report.doc"):
        normalized = parser_toc.normalize_toc_levels(WORD_LEVELS_TOC, name)
        assert normalized.splitlines() == expected


def test_normalize_toc_levels_when_word_toc_has_no_entries_then_unchanged():
    assert parser_toc.normalize_toc_levels("", "report.docx") == ""


def test_normalize_toc_levels_when_pdf_then_corrects_levels_from_numbering():
    normalized = parser_toc.normalize_toc_levels(
        WORD_LEVELS_TOC, "/data/report.PDF"
    ).splitlines()

    assert normalized[1].startswith("[H1] 1 List of tables")
    assert (
        normalized
        == parser_toc.normalize_toc_mixed_levels(WORD_LEVELS_TOC).splitlines()
    )
