"""Keep paragraph breaks and headings when retaining verified sentences."""

import re

from ui.backend.services.brief_citation_model import cited_numbers_in_order
from ui.backend.services.brief_rules import (
    LIST_INTRODUCTIONS,
    NUMBERED_HEADINGS,
    brief_rule_on,
)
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


def draft_sentences(text: str) -> list[str]:
    """Split a draft into sentences, keeping each heading or bold label whole.

    The splitter shared with the web app ends a sentence at every full stop. On
    its own it cuts a numbered heading ("### 1. Coverage") into "### 1." and
    "Coverage", and the second piece is then read as a sentence with no citation.
    """
    if not brief_rule_on(NUMBERED_HEADINGS):
        return split_sentences(text)
    sentences: list[str] = []
    prose: list[str] = []
    for line in text.split("\n"):
        if section_label_depth(line):
            sentences.extend(split_sentences("\n".join(prose)))
            prose = []
            sentences.append(line.strip())
        else:
            prose.append(line)
    sentences.extend(split_sentences("\n".join(prose)))
    return sentences


def numbered_sentences(answer: str, preceding_sentence: str = "") -> list[dict]:
    """Keep the reader's preceding sentence available across verification batches."""
    rows = []
    for index, sentence in enumerate(draft_sentences(answer), start=1):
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


# A line that introduces a list ("The programme should:") is presentation, like a heading
# one level below a bold label. Its items carry the findings and the citations.
LEAD_IN_DEPTH = 7
_LIST_ITEM = re.compile(r"^(?:[-*+]|\d+[.)])\s+\S")
_TRAILING_MARKER = re.compile(r"\s*\[\d+(?:,\s*\d+)*\]\s*\.?\s*$")


def list_lead_in(text: str, following: str) -> str:
    """The lead-in without any citation, when the next line starts a list."""
    lead_in = _TRAILING_MARKER.sub("", text.strip())
    if not lead_in.endswith(":") or _LIST_ITEM.match(lead_in):
        return ""
    if cited_numbers_in_order(lead_in) or not _LIST_ITEM.match(following.strip()):
        return ""
    return lead_in


def _is_lead_in(block: str) -> bool:
    """A paragraph of finished text that only introduces the list below it."""
    text = block.rstrip()
    return (
        text.endswith(":")
        and "**" not in text
        and not section_label_depth(text)
        and not cited_numbers_in_order(text)
        and not _LIST_ITEM.match(text)
    )


def drop_orphan_lead_ins(text: str) -> str:
    """Remove a list lead-in whose items were all removed by a later check."""
    blocks = text.split("\n\n")
    kept = [
        block
        for index, block in enumerate(blocks)
        if not _is_lead_in(block)
        or _LIST_ITEM.match("".join(blocks[index + 1 : index + 2]))
    ]
    return "\n\n".join(kept)


def extract_section_labels(raw: str) -> tuple[str, SectionLayout]:
    """Set presentation aside while the existing checker verifies factual sentences."""
    body = []
    layout: SectionLayout = {}
    headings: list[tuple[int, str]] = []
    lines = raw.splitlines()
    for index, line in enumerate(lines):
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
        following = next((item for item in lines[index + 1 :] if item.strip()), "")
        if brief_rule_on(LIST_INTRODUCTIONS) and (
            lead_in := list_lead_in(text, following)
        ):
            headings = [item for item in headings if item[0] < LEAD_IN_DEPTH]
            headings.append((LEAD_IN_DEPTH, lead_in))
            body.append("")
            continue
        prefix = ""
        if item := _ITEM_PREFIX.match(text):
            prefix, text = item.groups()
            body.append("")
        if text and not _LIST_ITEM.match(prefix + text):
            # The list has ended, so its lead-in no longer applies.
            headings = [item for item in headings if item[0] < LEAD_IN_DEPTH]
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


def _label_key(label: str) -> str:
    return match_key(label.strip().strip("#*_").strip().rstrip(":"))


def _part_end(blocks: list[str], start: int) -> int:
    """Where the part under the label at ``start`` ends."""
    depth = section_label_depth(blocks[start])
    for index in range(start + 1, len(blocks)):
        if 0 < section_label_depth(blocks[index]) <= depth:
            return index
    return len(blocks)


def _matching_part(
    blocks: list[str], path: list[tuple[int, str]]
) -> tuple[int, int, int]:
    """The draft part under the labels the addition shares with it.

    The labels are followed from the outermost inwards, so a label that appears
    under several headings ("Finding" under each theme) is found under the right
    one. Returns where that part starts and ends, and how many of ``path``'s
    labels the draft already has there.
    """
    start, end, shared = 0, len(blocks), 0
    for _, title in path:
        key = _label_key(title)
        matches = [
            index
            for index in range(start, end)
            if section_label_depth(blocks[index]) and _label_key(blocks[index]) == key
        ]
        if not matches:
            break
        start = matches[-1]
        end = min(end, _part_end(blocks, start))
        shared += 1
    return start, end, shared


def _continues_list(part: list[str], block: str) -> bool:
    """The addition repeats the lead-in of the list this part already ends with."""
    return (
        _is_lead_in(block)
        and bool(_LIST_ITEM.match(part[-1]))
        and any(
            _is_lead_in(existing) and _label_key(existing) == _label_key(block)
            for existing in part
        )
    )


def merge_brief_addition(draft: str, addition: str) -> str:
    """Put added paragraphs under the heading they continue, without repeating it."""
    blocks = draft.split("\n\n")
    path: list[tuple[int, str]] = []
    for block in addition.split("\n\n"):
        if depth := section_label_depth(block):
            path = [item for item in path if item[0] < depth] + [(depth, block)]
            continue
        start, end, shared = _matching_part(blocks, path)
        if _continues_list(blocks[start:end], block):
            continue  # Its items join the list that is already there.
        new = [title for _, title in path[shared:]] + [block]
        blocks = blocks[:end] + new + blocks[end:]
    return "\n\n".join(blocks)
