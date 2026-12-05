"""Build a Brief section from sentences checked against their own evidence."""

import re
from heapq import nlargest

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.config import get_stream_writer
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ui.backend.auth.schemas import BriefSectionPrompt
from ui.backend.services.agent_passages import passage_for_agent
from ui.backend.services.assistant_grounding import (
    EvidenceQuote,
    InvalidAssistantResponse,
    Passage,
    ReviewRequest,
    check_answer_citations,
)
from ui.backend.services.assistant_sentences import (
    drop_orphan_lead_ins,
    extract_section_labels,
    merge_brief_addition,
    restore_section_labels,
)
from ui.backend.services.assistant_settings import assistant_prompt_templates
from ui.backend.services.brief_citation_model import (
    cited_numbers_in_order,
    strip_leading_title,
)
from ui.backend.services.brief_evidence_selection import (
    brief_development_passages,
    select_brief_evidence,
)
from ui.backend.services.brief_excerpt_citations import (
    cite_missing_excerpts,
    expand_excerpt_ranges,
)
from ui.backend.services.brief_finding_scope import review_finding_scope
from ui.backend.services.brief_repetition import remove_repeated_brief_findings
from ui.backend.services.brief_rules import (
    ADD_MISSING_CITATIONS,
    ADDITION_UNDER_HEADING,
    CUT_TO_TARGET,
    DROP_REPEATS_ACROSS_SECTIONS,
    DROP_REPEATS_IN_SECTION,
    DROP_UNCITED,
    EDITORIAL_REVIEW,
    LENGTHEN_SHORT,
    ORPHAN_INTRODUCTIONS,
    REWRITE_LONG,
    SCOPE_REVIEW,
    SECOND_ATTEMPT,
    brief_rule_on,
)
from ui.backend.services.brief_section_outcome import SectionWriting
from ui.backend.services.brief_section_prompt import brief_introduction_headings
from ui.backend.services.citation_fidelity import (
    match_key,
    split_sentences,
    strip_citation_markers,
)
from utils.llm_factory import message_text


class BriefFinding(BaseModel):
    text: str = Field(min_length=1)
    sources: list[EvidenceQuote]


_TRAILING_REFERENCE = re.compile(r"\s+\((\d+(?:,\s*\d+)*)\)$")
_FINDING_WORD = re.compile(r"\b\w{3,}\b")
_DRAFT_FORMAT_ISSUE = "Cite a numbered excerpt before the end of each factual sentence."
_MISSING_CITATION = _DRAFT_FORMAT_ISSUE + " A sentence has no citation."


def _prepare_finding(
    finding: BriefFinding, excerpts: dict[int, str]
) -> tuple[str, str, list[EvidenceQuote]] | None:
    text = finding.text.strip().rstrip(".").strip()
    citations = list(dict.fromkeys(src.citation for src in finding.sources))
    if match := _TRAILING_REFERENCE.search(text):
        labels = {int(number) for number in match[1].split(",")}
        quoted_numbers = set(
            re.findall(r"\b\d+\b", " ".join(src.quote for src in finding.sources))
        )
        if (
            labels.intersection(citations)
            and labels <= excerpts.keys()
            and not all(str(label) in quoted_numbers for label in labels)
        ):
            text = text[: match.start()]
    key = match_key(text)
    for src in finding.sources:
        quote = match_key(src.quote)
        if len(quote.split()) < 2 or f" {quote} " not in excerpts.get(src.citation, ""):
            return None
    if not key or len(split_sentences(text)) != 1 or "[" in text:
        return None
    markers = ", ".join(str(label) for label in citations)
    return f"{text} [{markers}].", key, finding.sources


def _read_draft_lines(raw: str, quotes: dict[int, tuple[int, str]]):
    paragraphs = []
    issues = []
    for block in re.split(r"\n\s*\n", raw.strip()):
        findings: list[BriefFinding | str] = []
        for sentence in split_sentences(block):
            labels = cited_numbers_in_order(sentence)
            if not labels:
                if brief_rule_on(DROP_UNCITED):
                    issues.append(_MISSING_CITATION)
                else:
                    findings.append(sentence.strip())
                continue
            if any(label not in quotes for label in labels):
                issues.append(_DRAFT_FORMAT_ISSUE)
                continue
            text = strip_citation_markers(sentence)
            if text.strip(".!? "):
                findings.append(
                    BriefFinding(
                        text=text,
                        sources=[
                            EvidenceQuote(
                                citation=quotes[label][0], quote=quotes[label][1]
                            )
                            for label in labels
                        ],
                    )
                )
        paragraphs.append(findings)
    return paragraphs, issues


def _draft_sentence(
    candidate: BriefFinding | str, excerpts: dict[int, str]
) -> tuple[str, str, list[EvidenceQuote] | None] | None:
    """A finding with its citation, or an uncited sentence kept as written."""
    if isinstance(candidate, str):
        return candidate, match_key(strip_citation_markers(candidate)), None
    return _prepare_finding(candidate, excerpts)


def _brief_draft_text(
    draft: str,
    evidence: dict[int, Passage],
    other_claims: set[str],
    quotes: dict[int, tuple[int, str]],
) -> tuple[str, list[str], dict[str, list[EvidenceQuote]]]:
    candidates, issues = _read_draft_lines(draft, quotes)
    paragraphs = []
    seen: set[str] = set()
    prepared_quotes = {}
    excerpts = {
        index: f" {match_key(passage_for_agent(passage['text']))} "
        for index, passage in evidence.items()
    }
    for paragraph in candidates:
        sentences = []
        for candidate in paragraph:
            prepared = _draft_sentence(candidate, excerpts)
            if not prepared:
                issues.append(
                    "Every finding needs a standalone sentence, a numeric citation, "
                    "and an exact quote from that passage."
                )
                continue
            sentence, key, quote = prepared
            if key in seen and brief_rule_on(DROP_REPEATS_IN_SECTION):
                continue
            if key in other_claims:
                issues.append(
                    "Choose a finding that is not already written in another section."
                )
                continue
            sentences.append(sentence)
            if quote is not None:
                prepared_quotes[sentence] = quote
            seen.add(key)
        if sentences:
            paragraphs.append(" ".join(sentences))
    return "\n\n".join(paragraphs), list(dict.fromkeys(issues)), prepared_quotes


def _distinct_draft_sentences(draft: str):
    seen: set[str] = set()
    paragraphs = draft.split("\n\n")
    for index, paragraph in enumerate(paragraphs):
        for sentence in split_sentences(paragraph):
            plain = strip_citation_markers(sentence)
            key = match_key(plain)
            if not cited_numbers_in_order(sentence) and brief_rule_on(DROP_UNCITED):
                continue
            if key in seen and brief_rule_on(DROP_REPEATS_IN_SECTION):
                continue
            seen.add(key)
            yield index, sentence, len(plain.split())


def _fit_section_to_target(draft: str, target: int | None) -> tuple[str, int]:
    """Stop at the nearest sentence boundary without skipping ahead in the argument."""
    paragraphs: dict[int, list[str]] = {}
    remaining = target or float("inf")
    for index, sentence, words in _distinct_draft_sentences(draft):
        # Finish this sentence if it brings the section closer to its target
        # and the result is still within the writing tolerance.
        if target and paragraphs and words > remaining + min(remaining, target * 0.15):
            break
        paragraphs.setdefault(index, []).append(sentence)
        remaining -= words
    blocks = [" ".join(sentences) for sentences in paragraphs.values()]
    text = "\n\n".join(blocks)
    return text, len(strip_citation_markers(text).split())


def _similar_findings(
    draft: str, existing: list[tuple[str, str]]
) -> dict[str, list[dict[str, str]]]:
    """Give the reviewer relevant existing findings without sending the full brief."""
    indexed = [
        (heading, finding, set(_FINDING_WORD.findall(match_key(finding))))
        for heading, finding in existing
    ]
    matches = {}
    for sentence in split_sentences(draft):
        words = set(_FINDING_WORD.findall(match_key(strip_citation_markers(sentence))))
        scored = (
            (len(words & previous) / len(words | previous), heading, finding)
            for heading, finding, previous in indexed
            if words and previous
        )
        relevant = [
            {"heading": heading, "finding": finding}
            for score, heading, finding in nlargest(2, scored)
            if score >= 0.3
        ]
        if relevant:
            matches[sentence] = relevant
    return matches


async def _verify_draft_findings(
    draft: str,
    prepared_quotes: dict[str, list[EvidenceQuote]],
    previous_findings: list[tuple[str, str]],
    assignment: str,
    subject: str,
    search_focus: str,
    evidence: dict[int, Passage],
    config: RunnableConfig,
    review: ReviewRequest,
    review_scope: ReviewRequest,
    section: BriefSectionPrompt,
) -> tuple[str, list[str]]:
    similar = await run_in_threadpool(_similar_findings, draft, previous_findings)
    text: str = draft
    issues: list[str] = []
    if brief_rule_on(SCOPE_REVIEW):
        text, issues = await review_finding_scope(
            draft,
            section,
            evidence,
            prepared_quotes,
            similar,
            subject,
            config,
            review_scope,
        )
    if not text:
        return "", issues
    similar = await run_in_threadpool(_similar_findings, text, previous_findings)
    checked = await check_answer_citations(
        text,
        assignment,
        search_focus,
        evidence,
        config,
        review,
        brief_section=True,
        prepared_quotes=prepared_quotes,
        similar_findings=similar,
    )
    if checked.issues:
        supported = set(split_sentences(checked.supported_text))
        issues.extend(checked.issues)
        issues.extend(
            f"Finding removed during evidence check: {finding}"
            for finding in prepared_quotes
            if finding in text and finding not in supported
        )
    return checked.supported_text, issues


def _written_sibling_findings(section: BriefSectionPrompt) -> list[tuple[str, str]]:
    return [
        (heading.title, strip_citation_markers(sentence))
        for index, heading in enumerate(section.outline)
        if index != section.current
        for sentence in split_sentences(heading.content or "")
    ]


def _revision_notes(text: str, sources: set[int]) -> str:
    """Only bring a previous finding into a revision with its own source available."""
    paragraphs = []
    for paragraph in text.split("\n\n"):
        notes = []
        for sentence in split_sentences(paragraph):
            cited = cited_numbers_in_order(sentence)
            if cited and sources.issuperset(cited):
                notes.append(strip_citation_markers(sentence))
        if notes:
            paragraphs.append(" ".join(notes))
    return "\n\n".join(paragraphs)


def _exceeds_word_budget(words: int, target: int | None) -> bool:
    return target is not None and words > target * 1.15


def _prefer_section_revision(
    words: int, previous_words: int, repair: str, minimum: float, issues: list[str]
) -> bool:
    """A complete, issue-free repair can replace a longer draft."""
    return words >= previous_words or (bool(repair) and words >= minimum and not issues)


async def _match_draft_citations(
    raw, passages, quotes, config, review_scope, last_attempt, stream
):
    """Request a writer correction if the matcher cannot assign verifiable labels."""
    labels = set(quotes)
    raw = expand_excerpt_ranges(raw, labels)
    if not brief_rule_on(ADD_MISSING_CITATIONS):
        return raw, False
    try:
        matched = await cite_missing_excerpts(
            raw, passages, labels, config, review_scope
        )
    except InvalidAssistantResponse:
        if last_attempt:
            stream({"type": "brief_editorial_review", "issues": [_MISSING_CITATION]})
        return raw, not last_attempt
    return matched, False


def _prior_paragraph_findings(text: str, heading: str) -> list[tuple[str, str]]:
    return [
        (heading, strip_citation_markers(sentence))
        for sentence in split_sentences(text)
    ]


async def develop_short_brief(
    draft, target, evidence, write, review_prose, *, retrieved
):
    """Develop a reviewed short section once, preserving the verified paragraphs."""
    words = len(strip_citation_markers(draft).split())
    if (
        not words
        or not target
        or words >= target * 0.85
        or not brief_rule_on(LENGTHEN_SHORT)
    ):
        return draft
    addition = await write(
        evidence=brief_development_passages(draft, evidence, retrieved),
        target_words=target - words,
        continuation=draft,
    )
    if not addition:
        return draft
    if _exceeds_word_budget(
        words + len(strip_citation_markers(addition).split()), target
    ):
        return draft
    # The writer often repeats the heading it is continuing. The added paragraphs
    # go under the heading the section already has.
    if len(split_sentences(addition)) == 1:
        combined = f"{draft} {addition}"
    elif brief_rule_on(ADDITION_UNDER_HEADING):
        combined = merge_brief_addition(draft, addition)
    else:
        combined = f"{draft}\n\n{addition}"
    if brief_rule_on(EDITORIAL_REVIEW) and await review_prose(combined, final=True):
        return draft
    return combined


def _compared_findings(
    section: BriefSectionPrompt, continuation: str
) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """The findings of other sections, and of this section's earlier paragraphs,
    that a new finding must not repeat (Brief rules)."""
    existing = (
        _written_sibling_findings(section)
        if brief_rule_on(DROP_REPEATS_ACROSS_SECTIONS)
        else []
    )
    prior = (
        _prior_paragraph_findings(continuation, section.outline[section.current].title)
        if brief_rule_on(DROP_REPEATS_IN_SECTION)
        else []
    )
    return existing, prior


def _length_floor(target_words: int | None) -> float:
    """Below this many words the writer tries again (Brief rule: lengthen)."""
    if target_words and brief_rule_on(LENGTHEN_SHORT):
        return target_words * 0.85
    return 1


def _writing_attempts(continuation: str) -> int:
    """An added paragraph gets one attempt; a section two, unless switched off."""
    return 1 if continuation or not brief_rule_on(SECOND_ATTEMPT) else 2


def _cut_target(target_words: int | None) -> int | None:
    """The target the section is cut to, or None to keep the written length."""
    return target_words if brief_rule_on(CUT_TO_TARGET) else None


def _rewrite_for_length(draft_words: int, target_words: int | None) -> bool:
    return brief_rule_on(REWRITE_LONG) and _exceeds_word_budget(
        draft_words, target_words
    )


def _finished_section(text: str) -> str:
    """Remove list introductions left without their list (Brief rule)."""
    return drop_orphan_lead_ins(text) if brief_rule_on(ORPHAN_INTRODUCTIONS) else text


async def write_grounded_brief(
    assignment: str,
    search_focus: str,
    writing_guide: str,
    evidence: dict[int, Passage],
    config: RunnableConfig,
    writer: BaseChatModel,
    review: ReviewRequest | None,
    section: BriefSectionPrompt,
    *,
    review_scope: ReviewRequest,
    target_words: int | None = None,
    earlier_text: str = "",
    continuation: str = "",
    editorial_issues: list[str] | None = None,
    writing: SectionWriting | None = None,
) -> str:
    """Write independently sourced findings and optionally check their support.

    ``writing`` counts the passages offered, the passages kept and the drafts
    returned, so a section that ends with no text can say why.
    """
    writing = SectionWriting() if writing is None else writing
    writing.offered.update(evidence)
    if not evidence:
        return earlier_text
    focus = {
        "heading": section.outline[section.current].title,
        "guidance": search_focus,
        "covered": strip_citation_markers(continuation),
    }
    evidence, (passages, quotes), subject = await select_brief_evidence(
        assignment,
        evidence,
        config,
        review_scope,
        target_words,
        earlier_text,
        focus=focus,
    )
    writing.picked.update(evidence)
    if not evidence:
        return earlier_text
    template = assistant_prompt_templates.get_template("brief_evidence_draft.j2")
    introduces = brief_introduction_headings(section)
    system = template.render(
        system=True,
        target_words=target_words,
        introduces=introduces,
        continuation=continuation,
    )
    stream = get_stream_writer()
    existing, prior = _compared_findings(section, continuation)
    sibling_matches = (
        await run_in_threadpool(_similar_findings, passages, existing)
        if existing
        else {}
    )
    selected_sources = {source for source, _ in quotes.values()}
    other_claims = {match_key(finding) for _, finding in existing + prior}
    issues = list(editorial_issues or [])
    accepted = earlier_text
    # A known editorial defect may need a shorter correction.
    written_words = (
        0 if editorial_issues else len(strip_citation_markers(accepted).split())
    )
    minimum_words = _length_floor(target_words)
    repair_draft = ""
    draft_words = 0
    attempts = _writing_attempts(continuation)
    for attempt in range(attempts):
        messages = [
            SystemMessage(content=system),
            HumanMessage(
                content=template.render(
                    assignment=assignment,
                    continuation=strip_citation_markers(continuation),
                    focus=focus,
                    subject=subject,
                    writing_guide=writing_guide,
                    voice=section.voice_instructions,
                    document_guidance=search_focus,
                    section_guidance=section.focus,
                    introduces=introduces,
                    evidence=passages,
                    issues=issues,
                    repair_draft=repair_draft,
                    draft_words=draft_words,
                    accepted=_revision_notes(accepted, selected_sources),
                    target_words=target_words,
                    written_words=len(strip_citation_markers(accepted).split()),
                    sibling_matches=sibling_matches,
                )
            ),
        ]
        reply = await writer.ainvoke(messages, config=config)
        writing.drafts += 1
        # The page shows the section's heading above its text. A model that
        # repeats it as its first line would have it shown twice (measured in
        # Demo E2E with GPT-4.1 mini: "### Warning signs of collusion in bid
        # submissions" above the prose), so it is dropped here, before the
        # text is checked.
        prose, labels = extract_section_labels(
            strip_leading_title(message_text(reply), focus["heading"])
        )
        raw, retry_citations = await _match_draft_citations(
            prose,
            passages,
            quotes,
            config,
            review_scope,
            attempt + 1 == attempts,
            stream,
        )
        if retry_citations:
            issues = [_MISSING_CITATION]
            repair_draft = raw
            draft_words = len(strip_citation_markers(raw).split())
            continue
        text, issues, prepared_quotes = _brief_draft_text(
            raw,
            evidence,
            other_claims,
            quotes,
        )
        if text and review is not None:
            stream({"type": "phase", "phase": "checking_citations"})
            text, verification_issues = await _verify_draft_findings(
                text,
                prepared_quotes,
                existing,
                assignment,
                subject,
                search_focus,
                evidence,
                config,
                review,
                review_scope,
                section,
            )
            issues.extend(verification_issues)
        candidate, words = _fit_section_to_target(text, _cut_target(target_words))
        if _prefer_section_revision(
            words, written_words, repair_draft, minimum_words, issues
        ):
            accepted, written_words = restore_section_labels(candidate, labels), words
        draft_words = len(strip_citation_markers(text).split())
        if attempt == 0 and _rewrite_for_length(draft_words, target_words):
            repair_draft = _revision_notes(text, selected_sources)
            continue
        if written_words >= minimum_words:
            break
    distinct = await remove_repeated_brief_findings(
        accepted,
        config,
        review_scope,
        existing + prior,
    )
    return _finished_section(distinct)
