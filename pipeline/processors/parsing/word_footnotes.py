"""Put a Word document's footnotes next to the paragraphs that cite them.

Docling reads a Word file's footnotes and endnotes but puts them, without their
numbers, at the end of the document in the furniture layer, with page headers
and footers. The chunker leaves furniture out, so no footnote reached a chunk
or search: 50 footnotes of one evaluation report, 37 of another.

This moves each note into the document body, numbered as Word numbers it,
straight after the paragraph (or table) holding its reference, so it is
chunked with the text it explains. Word keeps which paragraph cites which note
in ``word/document.xml``; Docling doesn't, so it is read from there.
"""

import logging
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from docling_core.types.doc import (
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    GroupItem,
    TableItem,
    TextItem,
)
from docx.oxml.parser import parse_xml

logger = logging.getLogger(__name__)

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# Placeholders every Word document has; they hold no text (Docling skips them).
_SKIP_NOTE_TYPES = {"separator", "continuationSeparator", "continuationNotice"}
_NOTE_PARTS = (("footnote", "word/footnotes.xml"), ("endnote", "word/endnotes.xml"))
# Word's default numbering: 1, 2, 3 for footnotes and i, ii, iii for endnotes.
_DEFAULT_FORMATS = {"footnote": "decimal", "endnote": "lowerRoman"}
_ROMAN_VALUES = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)


@dataclass
class _Note:
    kind: str
    note_id: str
    text: str
    number: str = ""
    cited_in: str = ""  # normalised text of the citing paragraph or table
    in_table: bool = False


@dataclass
class _Block:
    """A body item a footnote can follow, with its text normalised."""

    item: Any
    text: str
    is_table: bool


@dataclass
class _Placement:
    placed: int = 0
    at_end: int = 0
    inserted_after: Dict[int, Any] = field(default_factory=dict)


def place_word_footnotes(doc: DoclingDocument, docx_path: str) -> _Placement:
    """Move ``doc``'s Word footnotes and endnotes into the body after the
    paragraphs that cite them. Returns how many were placed and how many went
    to the end of the document because their paragraph wasn't found."""
    entries = _docling_note_entries(doc)
    if not entries:
        return _Placement()
    notes = _read_notes(docx_path)
    _pair_check(entries, notes, docx_path)

    blocks = _body_blocks(doc)
    result = _Placement()
    cursor = 0
    for (_item, text), note in zip(entries, notes):
        index = _find_block(blocks, note, cursor)
        if index is None:
            result.at_end += 1
            _append_at_end(doc, note, text)
            continue
        cursor = index
        sibling = result.inserted_after.get(id(blocks[index].item), blocks[index].item)
        result.inserted_after[id(blocks[index].item)] = doc.insert_text(
            sibling=sibling,
            label=DocItemLabel.FOOTNOTE,
            text=f"{note.number} {text}",
            content_layer=ContentLayer.BODY,
        )
        result.placed += 1
    doc.delete_items(node_items=[item for item, _ in entries])
    _log_result(result, docx_path)
    return result


def _log_result(result: _Placement, docx_path: str) -> None:
    logger.info("  ✓ Placed %s Word footnotes after their paragraphs", result.placed)
    if result.at_end:
        logger.warning(
            "  ⚠ %s Word footnotes of %s were put at the end of the document: "
            "the paragraph citing them wasn't found in the parsed text",
            result.at_end,
            docx_path,
        )


def _append_at_end(doc: DoclingDocument, note: _Note, text: str) -> TextItem:
    return doc.add_text(
        label=DocItemLabel.FOOTNOTE,
        text=f"{note.number} {text}",
        content_layer=ContentLayer.BODY,
    )


# --- Docling's side -------------------------------------------------------


def _docling_note_entries(doc: DoclingDocument) -> List[Tuple[Any, str]]:
    """Docling's notes in the order it added them: one per note, a text item
    or (for a note with links) an inline group of text items."""
    entries = []
    for ref in doc.body.children:
        item = ref.resolve(doc)
        if item.content_layer != ContentLayer.FURNITURE:
            continue
        if isinstance(item, TextItem) and item.label == DocItemLabel.FOOTNOTE:
            entries.append((item, item.text.strip()))
        elif isinstance(item, GroupItem):
            parts = [child.resolve(doc) for child in item.children]
            if parts and all(
                isinstance(p, TextItem) and p.label == DocItemLabel.FOOTNOTE
                for p in parts
            ):
                entries.append((item, "".join(p.text for p in parts).strip()))
    return entries


def _body_blocks(doc: DoclingDocument) -> List[_Block]:
    """The body's paragraphs, list items, inline groups and tables in reading
    order. An inline group (a paragraph with links) counts as one paragraph."""
    blocks: List[_Block] = []
    inside_inline: set = set()
    for item, _level in doc.iterate_items(with_groups=True):
        if isinstance(item, GroupItem) and item.label == "inline":
            inside_inline.update(child.cref for child in item.children)
            text = " ".join(
                getattr(child.resolve(doc), "text", "") for child in item.children
            )
            blocks.append(_Block(item, _norm(text), False))
        elif isinstance(item, TableItem):
            cells = " ".join(cell.text for cell in item.data.table_cells)
            blocks.append(_Block(item, _norm(cells), True))
        elif isinstance(item, TextItem) and item.self_ref not in inside_inline:
            blocks.append(_Block(item, _norm(item.text), False))
    return blocks


def _find_block(blocks: List[_Block], note: _Note, cursor: int) -> Optional[int]:
    """The block holding ``note``'s reference: searched forward from the
    previous note's block first, as notes are cited in reading order."""
    order = list(range(cursor, len(blocks))) + list(range(0, cursor))
    for index in order:
        if _block_cites(blocks[index], note):
            return index
    return None


def _block_cites(block: _Block, note: _Note) -> bool:
    if not note.cited_in or block.is_table != note.in_table:
        return False
    if note.in_table:
        return note.cited_in in block.text
    shorter, longer = sorted((note.cited_in, block.text), key=len)
    return note.cited_in == block.text or (len(shorter) >= 12 and shorter in longer)


# --- Word's side ----------------------------------------------------------


def _read_notes(docx_path: str) -> List[_Note]:
    """Every non-empty footnote and endnote, in the order Docling adds them,
    with its number and the text of the paragraph or table citing it."""
    with zipfile.ZipFile(docx_path) as docx:
        names = set(docx.namelist())
        body = parse_xml(docx.read("word/document.xml"))
        settings = (
            parse_xml(docx.read("word/settings.xml"))
            if "word/settings.xml" in names
            else None
        )
        notes: List[_Note] = []
        for kind, part in _NOTE_PARTS:
            if part in names:
                notes.extend(_notes_in_part(parse_xml(docx.read(part)), kind))
    _number_and_cite(notes, body, settings)
    return notes


def _notes_in_part(root: Any, kind: str) -> List[_Note]:
    notes = []
    for note in root.findall(f"{_W}{kind}"):
        if note.get(f"{_W}type") in _SKIP_NOTE_TYPES:
            continue
        paragraphs = [_xml_text(p).strip() for p in note.iter(f"{_W}p")]
        text = " ".join(p for p in paragraphs if p)
        if text:
            notes.append(_Note(kind, note.get(f"{_W}id", ""), text))
    return notes


def _number_and_cite(notes: List[_Note], body: Any, settings: Optional[Any]) -> None:
    """Number notes in the order the document first cites them, as Word does,
    and record the text of the citing paragraph (or its table)."""
    by_key = {(n.kind, n.note_id): n for n in notes}
    counters = {"footnote": 0, "endnote": 0}
    for paragraph, table in _paragraphs_with_tables(body):
        for kind in counters:
            for ref in paragraph.iter(f"{_W}{kind}Reference"):
                note = by_key.get((kind, ref.get(f"{_W}id", "")))
                if note is None or note.number:
                    continue
                counters[kind] += 1
                note.number = _format_number(
                    counters[kind], _num_format(settings, kind)
                )
                source = table if table is not None else paragraph
                note.cited_in = _norm(_xml_text(source))
                note.in_table = table is not None
    for note in notes:
        if not note.number:
            counters[note.kind] += 1
            note.number = _format_number(
                counters[note.kind], _num_format(settings, note.kind)
            )


def _paragraphs_with_tables(body: Any):
    """Each paragraph with the outermost table holding it, or None."""
    for child in body.iter(f"{_W}body"):
        yield from _walk(child, None)


def _walk(element: Any, table: Optional[Any]):
    for child in element:
        if child.tag == f"{_W}p":
            yield child, table
        elif child.tag == f"{_W}tbl":
            yield from _walk(child, table if table is not None else child)
        else:
            yield from _walk(child, table)


def _num_format(settings: Optional[Any], kind: str) -> str:
    if settings is not None:
        fmt = settings.find(f"{_W}{kind}Pr/{_W}numFmt")
        if fmt is not None and fmt.get(f"{_W}val"):
            return fmt.get(f"{_W}val", "")
    return _DEFAULT_FORMATS[kind]


def _format_number(number: int, fmt: str) -> str:
    if fmt in ("lowerRoman", "upperRoman"):
        roman = _roman(number)
        return roman.lower() if fmt == "lowerRoman" else roman
    if fmt in ("lowerLetter", "upperLetter"):
        letter = chr(ord("a") + (number - 1) % 26) * ((number - 1) // 26 + 1)
        return letter if fmt == "lowerLetter" else letter.upper()
    return str(number)


def _roman(number: int) -> str:
    out = ""
    for value, symbol in _ROMAN_VALUES:
        while number >= value:
            out += symbol
            number -= value
    return out


# --- Shared ---------------------------------------------------------------


def _pair_check(entries: List[Tuple[Any, str]], notes: List[_Note], path: str) -> None:
    """Docling's notes and Word's must be the same notes in the same order."""
    if len(entries) != len(notes) or any(
        not _same_note(text, note.text) for (_, text), note in zip(entries, notes)
    ):
        raise ValueError(
            f"Word footnotes of {path} don't match Docling's: "
            f"{len(entries)} from Docling, {len(notes)} in the file"
        )


def _same_note(docling_text: str, word_text: str) -> bool:
    a, b = _norm(docling_text), _norm(word_text)
    shorter, longer = sorted((a, b), key=len)
    return a == b or bool(shorter) and shorter in longer


def _xml_text(element: Any) -> str:
    return "".join(node.text or "" for node in element.iter(f"{_W}t"))


def _norm(text: str) -> str:
    return re.sub(r"[^0-9a-zà-ÿ]+", "", text.lower())
