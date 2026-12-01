"""Check that each finding of a Brief section belongs to that section.

A model call reads each finding with its source, the section's heading and
prompts, and the other headings. A finding that answers another heading's
question is reworded from its own source, or removed.
"""

import asyncio

from langchain_core.runnables import RunnableConfig
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from ui.backend.auth.schemas import BriefSectionPrompt
from ui.backend.services.agent_passages import passage_title_with_fields
from ui.backend.services.assistant_grounding import (
    MAX_CONCURRENT_REVIEW_REQUESTS,
    EvidenceQuote,
    Passage,
    ReviewRequest,
    TruncatedAssistantResponse,
    citation_check_batches,
    numbered_sentences,
    retain_supported_sentences,
)
from ui.backend.services.assistant_settings import assistant_prompt_templates
from ui.backend.services.brief_rules import DROP_UNCITED, brief_rule_on
from ui.backend.services.brief_section_prompt import brief_introduction_headings
from ui.backend.services.citation_fidelity import split_sentences


class FindingScopeAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str
    reason: str
    source_matches_assignment: bool
    unsupported_phrases: list[str]
    keep: bool
    covers_other_heading: bool
    in_scope_revision: str | None = None
    revision_citations: list[int] = Field(default_factory=list)


class FindingScopeDecision(FindingScopeAssessment):
    id: int = Field(ge=1)


class FindingScopeReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviews: list[FindingScopeDecision]


_FINDING_SCOPE = TypeAdapter(FindingScopeReview)
_SINGLE_FINDING = TypeAdapter(FindingScopeAssessment)


async def review_finding_scope(
    draft: str,
    section: BriefSectionPrompt,
    evidence: dict[int, Passage],
    prepared_quotes: dict[str, list[EvidenceQuote]],
    similar: dict[str, list[dict[str, str]]],
    subject: str,
    config: RunnableConfig,
    review: ReviewRequest,
) -> tuple[str, list[str]]:
    sentences = numbered_sentences(draft)
    template = assistant_prompt_templates.get_template("brief_finding_scope.j2")
    keep_uncited = not brief_rule_on(DROP_UNCITED)
    batches = list(
        citation_check_batches(
            [row for row in sentences if row["citations"] or not keep_uncited]
        )
    )
    concurrency = asyncio.Semaphore(MAX_CONCURRENT_REVIEW_REQUESTS)
    system = template.render(system=True)
    assignment = {
        "heading": section.outline[section.current].title,
        "topic": section.topic,
        "subject": subject,
        "guidance": section.focus,
        "instructions": section.instructions,
        "voice": section.voice_instructions,
        "introduces": brief_introduction_headings(section),
        "other_headings": [
            s.title for i, s in enumerate(section.outline) if i != section.current
        ],
    }

    def request_for(batch):
        return template.render(
            **assignment,
            whole_section=draft if len(batch) < len(sentences) else "",
            sentences=[
                _finding_for_scope(row, evidence, prepared_quotes, similar)
                for row in batch
            ],
        )

    async def review_one(row):
        async with concurrency:
            assessment = await review(
                template.render(system=True, single=True),
                request_for([row]),
                [],
                config,
                _SINGLE_FINDING,
            )
        return FindingScopeDecision(id=row["id"], **assessment.model_dump())

    async def review_batch(batch: list[dict]) -> list[FindingScopeDecision]:
        try:
            async with concurrency:
                result: FindingScopeReview = await review(
                    system, request_for(batch), [], config, _FINDING_SCOPE
                )
            decisions = result.reviews
        except TruncatedAssistantResponse:
            decisions = []
        if sorted(row.id for row in decisions) == [row["id"] for row in batch]:
            return decisions
        # A cut-off or misnumbered batch cannot establish a verdict. Grade
        # each original sentence before accepting any finding from this batch.
        return list(await asyncio.gather(*(review_one(row) for row in batch)))

    decisions = await asyncio.gather(*(review_batch(batch) for batch in batches))
    decision = FindingScopeReview(reviews=[row for batch in decisions for row in batch])
    return _apply_scope_review(draft, sentences, decision, prepared_quotes)


def _finding_for_scope(
    row: dict,
    evidence: dict[int, Passage],
    prepared_quotes: dict[str, list[EvidenceQuote]],
    similar: dict[str, list[dict[str, str]]],
) -> dict:
    text = row["text"]
    return {
        "id": row["id"],
        "text": text,
        "preceding_sentence": row.get("preceding_sentence", ""),
        "supporting_quotes": [s.model_dump() for s in prepared_quotes.get(text, [])],
        "similar": similar.get(text, []),
        "sources": [
            {
                "title": passage_title_with_fields(evidence[label]),
                "subject_quote": evidence[label]["brief_subject_evidence"],
            }
            for label in row["citations"]
        ],
    }


def _apply_scope_review(
    draft: str,
    sentences: list[dict],
    decision: FindingScopeReview,
    prepared_quotes: dict[str, list[EvidenceQuote]],
) -> tuple[str, list[str]]:
    reviews = {review.id: review for review in decision.reviews}
    # A sentence without a review is an uncited one kept by the Brief rules.
    approved = {row["id"] for row in sentences if row["id"] not in reviews}
    revisions = {}
    issues = []
    for row in sentences:
        review = reviews.get(row["id"])
        if review is None:
            continue
        if not review.source_matches_assignment:
            issues.append(
                f"Source does not establish the required subject: {review.reason}"
            )
            continue
        if review.keep and not (
            review.covers_other_heading or review.unsupported_phrases
        ):
            approved.add(row["id"])
            continue
        original = row["text"]
        issues.append(f"Rejected finding: {original} Reason: {review.reason}")
        proposal = _sourced_scope_revision(review, row, prepared_quotes)
        if proposal:
            revised, quotes = proposal
            revisions[original] = revised
            prepared_quotes[revised] = quotes
            approved.add(row["id"])
    text = retain_supported_sentences(draft, sentences, approved)
    for original, revised in revisions.items():
        text = text.replace(original, revised, 1)
    return text, issues


def _sourced_scope_revision(
    review: FindingScopeAssessment,
    row: dict,
    prepared_quotes: dict[str, list[EvidenceQuote]],
) -> tuple[str, list[EvidenceQuote]] | None:
    revision = (review.in_scope_revision or "").strip().rstrip(".")
    if not (
        revision
        and len(revision) <= 550
        and "[" not in revision
        and len(split_sentences(revision)) == 1
    ):
        return None
    labels = set(review.revision_citations)
    original = row["citations"]
    if not labels and len(original) == 1:
        labels = set(original)
    if not labels or not labels.issubset(original):
        return None
    quotes = [q for q in prepared_quotes.get(row["text"], []) if q.citation in labels]
    if {q.citation for q in quotes} != labels:
        return None
    markers = ", ".join(str(label) for label in original if label in labels)
    return f"{revision} [{markers}].", quotes
