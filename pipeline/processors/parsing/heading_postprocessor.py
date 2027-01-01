"""Evidence Lab's version of the add-in that sets PDF heading levels."""

from hierarchical.postprocessor import ResultPostprocessor


class HeadingPostprocessor(ResultPostprocessor):
    """Sets heading levels, and leaves numbered list items as list items.

    From version 0.1.6, docling-hierarchical-pdf also takes every list item that
    starts with a number, a letter or a roman numeral ("1. The evaluation
    provides...", "i) How relevant is...") for a heading. In evaluation reports
    those are numbered paragraphs and questions, so chapters were filed under
    the wrong section. Only what Docling itself found to be a heading counts
    here. A PDF's own bookmarks are read separately, so a list item that a
    bookmark names still becomes a heading.
    """

    @staticmethod
    def _is_list_item_header(item) -> bool:
        return False
