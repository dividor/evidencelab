"""Keep paragraph breaks and headings when retaining verified sentences."""

import re

from ui.backend.services.brief_citation_model import cited_numbers_in_order
from ui.backend.services.citation_fidelity import (
    match_key,
    split_sentences,
    strip_citation_markers,
)

HEADING = re.compile(r"^(#{1,6})[ \t]+\S")


def section_label_depth(line: str) -> int:
    """Recognise presentation labels, keeping cited findings in the sentence checks."""
    text = line.strip()
    if cited_numbers_in_order(text):
        return 0
    if heading := HEADING.match(text):
        return len(heading[1])
    if re.fullmatch(r"\*\*[^*\n]+(?<![.!?])\*\*", text):
        return 6
    return 0


def numbered_sentences(answer: str, preceding_sentence: str = "") -> list[dict]:
    """Keep the reader's preceding sentence available across verification batches."""
    rows = []
    for index, sentence in enumerate(split_sentences(answer), start=1):
        row = {
            "id": index,
            "text": sentence,
            "citations": cited_numbers_in_order(sentence),
        }
        if preceding_sentence:
            row["preceding_sentence"] = preceding_sentence
        rows.append(row)
        preceding_sentence = sentence
    return rows


def _heading_stack(
    headings: list[tuple[int, str]], depth: int, approved: bool, sentence: str
) -> list[tuple[int, str]]:
    retained = [item for item in headings if item[0] < depth]
    if approved:
        retained.append((depth, sentence))
    return retained


def retain_supported_sentences(
    answer: str, sentences: list[dict], supported: set[int]
) -> str:
    parts: list[str] = []
    headings: list[tuple[int, str]] = []
    offset = 0
    newline = ""
    for row in sentences:
        sentence = row["text"]
        start = answer.index(sentence, offset)
        between = answer[offset:start]
        if "\n" in between:
            newline = "\n\n" if "\n\n" in between else newline or "\n"
        offset = start + len(sentence)
        approved = row["id"] in supported
        if match := HEADING.match(sentence):
            headings = _heading_stack(headings, len(match[1]), approved, sentence)
            continue
        if not approved:
            continue
        if parts:
            parts.append("\n\n" if headings else newline or " ")
        if headings:
            parts.append("\n\n".join(heading for _, heading in headings) + "\n\n")
            headings.clear()
        parts.append(sentence)
        newline = ""
    return "".join(parts)


_ITEM_PREFIX = re.compile(r"^((?:[-*+]|\d+[.)])\s+|>\s*)(.+)$")


SectionLayout = dict[str, tuple[tuple[tuple[int, str], ...], str]]


def extract_section_labels(raw: str) -> tuple[str, SectionLayout]:
    """Set presentation aside while the existing checker verifies factual sentences."""
    body = []
    layout: SectionLayout = {}
    headings: list[tuple[int, str]] = []
    for line in raw.splitlines():
        text = line.strip()
        # Keep the punctuation outside emphasis so the citation matcher sees each
        # sentence, including a bold lead followed by an unformatted example.
        text = re.sub(r"([.!?])(\*\*|__)(\s+\[\d+(?:,\s*\d+)*\])\.?", r"\2\3\1", text)
        text = re.sub(r"([.!?])(\*\*|__)(?=\s|$)", r"\2\1", text)
        if depth := section_label_depth(text):
            headings = [(level, title) for level, title in headings if level < depth]
            headings.append((depth, text))
            body.append("")
            continue
        prefix = ""
        if item := _ITEM_PREFIX.match(text):
            prefix, text = item.groups()
            body.append("")
        body.append(text)
        for sentence in split_sentences(text):
            key = match_key(strip_citation_markers(sentence))
            layout.setdefault(key, (tuple(headings), prefix))
    return "\n".join(body), layout


def restore_section_labels(text: str, layout: SectionLayout) -> str:
    """Reattach the hierarchy and item markers to surviving paragraphs only."""
    blocks: list[str] = []
    previous = set()
    for block in text.split("\n\n"):
        keys = (match_key(strip_citation_markers(s)) for s in split_sentences(block))
        headings, prefix = next((layout[k] for k in keys if k in layout), ((), ""))
        blocks.extend(
            title for level, title in headings if (level, title) not in previous
        )
        previous = set(headings)
        blocks.append(prefix + block)
    return "\n\n".join(blocks)
