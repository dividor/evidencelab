"""Compare a parsed document's markdown with a stored reference copy.

The reference is the parser's markdown for a test document, saved in
``tests/integration/data``. Any change to the parser or to Docling that alters
the markdown fails the test, with the differences shown, so a change is only
accepted after someone has read it. Updating the reference is deliberate: run
the test with ``UPDATE_MARKDOWN_REFERENCE=1`` and commit the new file.
"""

import difflib
import os
import re
from pathlib import Path

from pipeline.processors.parsing.parser_constants import resolve_data_mount_path

# Image links hold the machine's own path to the parsed folder.
_IMAGE_LINK = re.compile(r"!\[([^\]]*)\]\([^)]*\)")
# The divider under a table's header row: |----|:---:|
_TABLE_RULE = re.compile(r":?-+:?")
MAX_DIFF_LINES = 200


def normalize_markdown(markdown: str) -> str:
    """The markdown without anything that depends on where it was parsed, and
    with the line ends the repository's whitespace hooks enforce: no spaces at
    the end of a line, and one newline at the end of the file.

    Table columns are padded to their longest cell, so an image path in one
    cell changes the spaces in every row: table rows are compared cell by
    cell, without the padding."""
    lines = _IMAGE_LINK.sub(r"![\1]()", markdown).splitlines()
    return "\n".join(_normalize_line(line) for line in lines).rstrip("\n") + "\n"


def _normalize_line(line: str) -> str:
    if not line.lstrip().startswith("|"):
        return line.rstrip()
    cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
    if all(_TABLE_RULE.fullmatch(cell) for cell in cells):
        cells = ["---"] * len(cells)
    return "| " + " | ".join(cells) + " |"


def parsed_markdown_path(sys_parsed_folder: str) -> Path:
    """The markdown file in a document's parsed folder, as stored in the
    database ("data/..." is relative to the data mount)."""
    folder = sys_parsed_folder
    if folder.startswith("data/"):
        folder = f"{resolve_data_mount_path()}/{folder[len('data/'):]}"
    path = Path(folder) / f"{Path(folder).name}.md"
    if not path.exists():
        raise FileNotFoundError(f"No parsed markdown at {path}")
    return path


def markdown_differences(reference_path: Path, actual_markdown: str) -> str:
    """A unified diff of the reference and the actual markdown, or "" when
    they are the same. With UPDATE_MARKDOWN_REFERENCE=1 the reference is
    rewritten instead."""
    actual = normalize_markdown(actual_markdown)
    if os.getenv("UPDATE_MARKDOWN_REFERENCE") == "1":
        reference_path.write_text(actual, encoding="utf-8")
        return ""
    expected = normalize_markdown(reference_path.read_text(encoding="utf-8"))
    if expected == actual:
        return ""
    diff = list(
        difflib.unified_diff(
            expected.splitlines(),
            actual.splitlines(),
            fromfile=f"reference {reference_path.name}",
            tofile="parsed now",
            lineterm="",
        )
    )
    shown = "\n".join(diff[:MAX_DIFF_LINES])
    more = len(diff) - MAX_DIFF_LINES
    return shown + (f"\n... {more} more diff lines" if more > 0 else "")
