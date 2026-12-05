"""Extract the parts of retrieved passages that belong in one Brief section."""

import logging
from itertools import chain

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from ui.backend.services.agent_passages import (
    passage_for_agent,
    passage_title_with_fields,
)
from ui.backend.services.assistant_grounding import (
    InvalidAssistantResponse,
    MalformedAssistantToolResponse,
    Passage,
    ReviewRequest,
    TruncatedAssistantResponse,
)
from ui.backend.services.assistant_settings import assistant_prompt_templates
from ui.backend.services.brief_citation_model import cited_numbers_in_order
from ui.backend.services.brief_rules import PICKED_SENTENCES, brief_rule_on
from ui.backend.services.citation_fidelity import split_sentences

logger = logging.getLogger(__name__)


class BriefPassageExcerpts(BaseModel):
    model_config = ConfigDict(extra="forbid")
    citation: int
    subject_line: int
    finding_lines: list[int]


class BriefEvidenceSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    section_subject: str = Field(min_length=1, max_length=500)
    passages: list[BriefPassageExcerpts]


_EVIDENCE_SELECTION = TypeAdapter(BriefEvidenceSelection)
# Told to the model when it picks finding lines that are not in the passage.
_FINDING_LINES_RANGE = "Select finding lines from 1 to {last} in [{citation}]."


def brief_development_passages(
    draft: str, evidence: dict[int, Passage], retrieved: list[Passage]
) -> dict[int, Passage]:
    """Look for distinct detail without increasing the original passage budget."""
    cited = set(cited_numbers_in_order(draft))
    unused = (
        passage
        for passage in retrieved
        if passage["global_index"] not in cited and (passage["text"] or "").strip()
    )
    selected: dict[int, Passage] = {}
    for passage in chain(unused, evidence.values()):
        if len(selected) >= len(evidence):
            break
        selected.setdefault(passage["global_index"], passage)
    return selected


def _check_selection(
    selection: BriefEvidenceSelection, entries: dict[int, list[str]]
) -> tuple[dict[int, list[str]], list[str]]:
    selected: dict[int, list[str]] = {}
    issues = []
    for row in selection.passages:
        lines = entries.get(row.citation)
        if lines is None:
            issues.append(f"Passage label {row.citation} is unavailable.")
            continue
        if not 0 <= row.subject_line < len(lines):
            issues.append(
                f"Subject line {row.subject_line} is unavailable in [{row.citation}]."
            )
            continue
        quotes = [
            lines[line_id] for line_id in row.finding_lines if 0 < line_id < len(lines)
        ]
        if len(quotes) != len(row.finding_lines):
            issues.append(
                _FINDING_LINES_RANGE.format(last=len(lines) - 1, citation=row.citation)
            )
        if quotes:
            selected.setdefault(row.citation, [lines[row.subject_line]]).extend(quotes)
    return selected, issues


def _numbered_source_passages(entries: dict[int, list[str]]) -> str:
    groups = []
    for label, lines in entries.items():
        numbered = "\n".join(f"{index}: {line}" for index, line in enumerate(lines))
        groups.append(f"Passage [{label}]\n{numbered}")
    return "\n\n".join(groups)


async def select_brief_evidence(
    assignment: str,
    evidence: dict[int, Passage],
    config: RunnableConfig,
    request_json: ReviewRequest,
    target_words: int | None,
    earlier_text: str = "",
    *,
    focus: dict | None = None,
) -> tuple[dict[int, Passage], tuple[str, dict[int, tuple[int, str]]], str]:
    """Use validated extracts for drafting and keep the full passages for verification."""
    template = assistant_prompt_templates.get_template("brief_evidence_selection.j2")
    system = template.render(system=True)
    entries = {
        label: [
            passage_title_with_fields(source),
            *split_sentences(passage_for_agent(source["text"])),
        ]
        for label, source in evidence.items()
    }

    async def select_group(group):
        try:
            return await _select_passage_group(
                group,
                assignment,
                target_words,
                earlier_text,
                focus,
                config,
                request_json,
                template,
                system,
            )
        except (TruncatedAssistantResponse, MalformedAssistantToolResponse) as error:
            if len(group) <= 1:
                raise
            logger.info(
                "Retrying Brief evidence selection for %d passages in smaller batches (%s)",
                len(group),
                type(error).__name__,
            )
            items = list(group.items())
            middle = len(items) // 2
            left, left_subject = await select_group(dict(items[:middle]))
            right, right_subject = await select_group(dict(items[middle:]))
            return {**left, **right}, left_subject if left else right_subject

    # Several lines per passage can make a single tool response very large.
    # Keep the labels stable across batches and check every returned line.
    items = list(entries.items())
    accepted = {}
    subject = ""
    for start in range(0, len(items), 12):
        selected, group_subject = await select_group(dict(items[start : start + 12]))
        accepted.update(selected)
        if selected or not subject:
            subject = group_subject
    shown = accepted if brief_rule_on(PICKED_SENTENCES) else _whole(evidence, accepted)
    return (
        {
            label: {**evidence[label], "brief_subject_evidence": quotes[0]}
            for label, quotes in accepted.items()
        },
        _draft_excerpts(evidence, shown),
        subject,
    )


def _whole(
    evidence: dict[int, Passage], accepted: dict[int, list[str]]
) -> dict[int, list[str]]:
    """Every sentence of each passage the selection kept, under its subject line."""
    return {
        label: [
            lines[0],
            *split_sentences(passage_for_agent(evidence[label]["text"])),
        ]
        for label, lines in accepted.items()
    }


async def _select_passage_group(
    entries,
    assignment,
    target_words,
    earlier_text,
    focus,
    config,
    request_json,
    template,
    system,
):
    passages = _numbered_source_passages(entries)
    accepted: dict[int, list[str]] = {}
    subject = ""
    issues: list[str] = []
    for _ in range(2):
        request = template.render(
            assignment=assignment,
            evidence=passages,
            allowed_labels=list(entries),
            issues=issues,
            subject=subject,
            target_words=target_words,
            earlier_text=earlier_text,
            focus=focus,
        )
        response: BriefEvidenceSelection = await request_json(
            system, request, [], config, _EVIDENCE_SELECTION
        )
        selected, issues = _check_selection(response, entries)
        subject = subject or response.section_subject
        for label, quotes in selected.items():
            accepted.setdefault(label, [quotes[0]]).extend(quotes[1:])
        if not issues:
            break
        logger.info(
            "Brief evidence extraction accepted %d passages and found %d issues",
            len(accepted),
            len(issues),
        )
    if issues and not accepted:
        raise InvalidAssistantResponse(
            "The Brief could not extract evidence from its sources"
        )
    return accepted, subject


def _draft_excerpts(evidence: dict[int, Passage], accepted: dict[int, list[str]]):
    """Give each selected source sentence its own short label for this drafting call."""
    quotes: dict[int, tuple[int, str]] = {}
    seen = set()
    groups = []
    for passage, lines in accepted.items():
        source = evidence[passage]
        group = [
            f"Source {passage}: {passage_title_with_fields(source)}",
            f"Subject: {lines[0]}",
        ]
        for line in lines[1:]:
            key = (source.get("doc_id") or passage, lines[0], line)
            if key in seen or line == source["title"]:
                continue
            seen.add(key)
            label = len(quotes) + 1
            quotes[label] = (passage, line)
            group.append(f"[{label}] {line}")
        if len(group) > 2:
            groups.append("\n".join(group))
    return "\n\n".join(groups), quotes
