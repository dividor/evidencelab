"""Check each drafted sentence against the sources it actually cites."""

import asyncio
import re
from collections.abc import Awaitable, Iterable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol, TypeVar

from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import RunnableConfig
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    TypeAdapter,
    create_model,
)

from ui.backend.services.agent_passages import (
    passage_for_agent,
    passage_title_with_fields,
)
from ui.backend.services.assistant_sentences import (
    HEADING,
    draft_sentences,
    numbered_sentences,
    retain_supported_sentences,
    section_label_depth,
)
from ui.backend.services.assistant_settings import assistant_prompt_templates
from ui.backend.services.assistant_source_attribution import source_attribution_issues
from ui.backend.services.brief_citation_model import cited_numbers_in_order
from ui.backend.services.brief_rules import (
    CITED_OPENING,
    DROP_UNCITED,
    QUOTES_IN_PASSAGE,
    SOURCE_NAMES,
    brief_rule_on,
)
from ui.backend.services.citation_fidelity import match_key
from utils.llm_factory import message_text


def _citation_label(value: object) -> object:
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if isinstance(value, str) and (match := re.fullmatch(r"\[(\d+)\]", value.strip())):
        return int(match[1])
    return value


class EvidenceQuote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    citation: Annotated[int, BeforeValidator(_citation_label)]
    quote: str


class CitationVerdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["supported", "non_factual", "evidence_gap", "unsupported"]
    quotes: list[EvidenceQuote] = Field(default_factory=list)
    issue: str = ""


class SentenceCheck(CitationVerdict):
    id: int = Field(ge=1)


class CitationScope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope_issues: list[str]


class CitationCheck(CitationScope):
    sentences: list[SentenceCheck]


class BriefProseCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["accept", "revise"]
    issues: list[str]
    removable_sentences: list[int] = Field(default_factory=list)


BRIEF_PROSE_CHECK: TypeAdapter[BriefProseCheck] = TypeAdapter(BriefProseCheck)
Passage = dict[str, Any]
_Check = TypeVar("_Check")
_CITATION = re.compile(r"\[(\d+(?:\s*[,–-]\s*\d+)*)\]")
_SENTENCES_PER_CHECK = 4
_CITATIONS_PER_CHECK = 6
MAX_CONCURRENT_REVIEW_REQUESTS = 3


class InvalidAssistantResponse(ValueError):
    """The model returned an invalid response after a format correction."""


class TruncatedAssistantResponse(InvalidAssistantResponse):
    """The structured reply exhausted its output budget."""


class MalformedAssistantToolResponse(InvalidAssistantResponse):
    """The model provider could not return a valid tool invocation."""


class ReviewRequest(Protocol):
    def __call__(
        self,
        system: str,
        prompt: str,
        history: list[BaseMessage],
        config: RunnableConfig,
        schema: TypeAdapter[_Check],
        /,
    ) -> Awaitable[_Check]: ...


@dataclass(frozen=True)
class CitationReview:
    issues: list[str]
    supported_text: str = ""
    revision_base: str = ""

    def revision(
        self,
        *,
        brief_section: bool,
        corrected: bool,
        can_repair_verified_prose: bool,
        has_verified_draft: bool,
    ) -> bool:
        if not self.issues:
            return False
        if not corrected:
            return brief_section or not self.supported_text
        return (
            brief_section
            and not self.supported_text
            and bool(self.revision_base)
            and can_repair_verified_prose
            and not has_verified_draft
        )


async def check_research_draft(
    answer: str,
    question: str,
    search_focus: str,
    evidence: dict[int, Passage],
    config: RunnableConfig,
    request_json: ReviewRequest,
    *,
    brief_section: bool,
    check_citations: bool,
    citation_request: ReviewRequest,
) -> CitationReview:
    review = (
        await check_answer_citations(
            answer,
            question,
            search_focus,
            evidence,
            config,
            citation_request,
            brief_section=brief_section,
        )
        if check_citations
        else CitationReview([])
    )
    readable_draft = review.supported_text if review.issues else answer
    if brief_section and readable_draft:
        issues = await review_brief_prose(
            readable_draft,
            question,
            config,
            citation_request if check_citations else request_json,
        )
        if issues:
            return CitationReview(issues + review.issues, revision_base=readable_draft)
    return review


async def review_brief_prose(
    draft: str,
    assignment: str | dict,
    config: RunnableConfig,
    request: ReviewRequest,
    *,
    final: bool = False,
    removable: set[int] | None = None,
) -> list[str]:
    if not draft:
        return []
    template = assistant_prompt_templates.get_template("brief_prose_check.j2")
    sentences = numbered_sentences(draft) if removable is not None else []
    prose: BriefProseCheck = await request(
        template.render(
            system=True,
            editorial=isinstance(assignment, dict),
            final=final,
            indexed=bool(sentences),
        ),
        template.render(
            assignment=assignment, draft=draft, sentences=sentences, final=final
        ),
        [],
        config,
        BRIEF_PROSE_CHECK,
    )
    if removable is not None and prose.verdict == "revise":
        proposed = set(prose.removable_sentences)
        if proposed.issubset({row["id"] for row in sentences}):
            removable.update(proposed)
    issues = list(prose.issues) if prose.verdict == "revise" else []
    opening = [s for s in draft_sentences(draft.strip()) if not section_label_depth(s)]
    if brief_rule_on(CITED_OPENING) and (
        not opening or not cited_numbers_in_order(opening[0])
    ):
        issues.append(
            "The opening sentence needs a finding supported by a citation "
            "from the retrieved evidence."
        )
    return issues


async def review_remaining_prose(draft, removable, review):
    """Publish an edit only when the remaining verified sentences pass a fresh review."""
    if not removable:
        return ""
    rows = numbered_sentences(draft)
    kept = {row["id"] for row in rows} - removable
    candidate = retain_supported_sentences(draft, rows, kept)
    if candidate and not await review(candidate, final=True):
        return candidate
    return ""


def render_evidence(passages: list[Passage]) -> str:
    rows = []
    for passage in passages:
        content = passage_for_agent(passage["text"])
        if len(content) > 2400:
            content = content[:1800] + "\n[excerpt continues]\n" + content[-600:]
        rows.append(
            f'[{passage["global_index"]}] {passage_title_with_fields(passage)}\n{content}'
        )
    return "\n\n".join(rows)


def render_evidence_streams(findings: Iterable[Mapping[str, Any]]) -> str:
    rows = []
    for finding in findings:
        if not finding["topic"]:
            continue
        labels = ", ".join(str(p["global_index"]) for p in finding["evidence"])
        rows.append(f'- {finding["topic"]}: {labels or "no evidence found"}')
    if not rows:
        return ""
    return "Research streams and their evidence labels:\n" + "\n".join(rows) + "\n\n"


def prior_evidence_passages(
    sources: list[Passage], messages: list[BaseMessage], limit: int
) -> list[Passage]:
    """Bring forward sources cited in recent assistant messages."""
    cited = {
        int(number)
        for msg in messages
        if isinstance(msg, AIMessage)
        for group in _CITATION.findall(message_text(msg))
        for number in re.findall(r"\d+", group)
    }
    return [
        {
            "global_index": s["index"],
            "doc_id": s.get("docId"),
            "title": s["title"],
            "page": s.get("page"),
            "text": s["text"],
        }
        for s in sources
        if s.get("index") in cited and s.get("text")
    ][-limit:]


def invalid_citations(answer: str, evidence: list[Passage]) -> list[str]:
    allowed = {p["global_index"] for p in evidence}
    return [
        group
        for group in _CITATION.findall(answer)
        if "-" in group
        or "–" in group
        or any(int(n) not in allowed for n in group.split(","))
    ]


async def check_answer_citations(
    answer: str,
    question: str,
    search_focus: str,
    evidence: dict[int, Passage],
    config: RunnableConfig,
    request_json: ReviewRequest,
    *,
    brief_section: bool,
    prepared_quotes: dict[str, list[EvidenceQuote]] | None = None,
    similar_findings: dict[str, list[dict[str, str]]] | None = None,
    preceding_sentence: str = "",
) -> CitationReview:
    sentences = numbered_sentences(answer, preceding_sentence)
    for row in sentences:
        if prepared_quotes and (quote := prepared_quotes.get(row["text"])):
            row["prepared_quotes"] = [q.model_dump() for q in quote]
        if similar_findings and (matches := similar_findings.get(row["text"])):
            row["similar_findings"] = matches
    mismatches = (
        source_attribution_issues(sentences, evidence)
        if brief_rule_on(SOURCE_NAMES)
        else {}
    )
    system = assistant_prompt_templates.get_template(
        "assistant_grounding_check.j2"
    ).render(brief_section=brief_section, prepared_quotes=bool(prepared_quotes))
    template = assistant_prompt_templates.get_template("assistant_research_request.j2")
    concurrency = asyncio.Semaphore(MAX_CONCURRENT_REVIEW_REQUESTS)

    async def check_group(group: list[dict]) -> tuple[list[str], set[int]]:
        sentence_ids = [row["id"] for row in group]
        labels = dict.fromkeys(index for row in group for index in row["citations"])
        cited = {index: evidence[index] for index in labels}
        request = template.render(
            stage="verify",
            question=question,
            search_focus=search_focus,
            sentences=group,
            verdict_fields=[f"sentence_{number}" for number in sentence_ids],
            evidence=render_evidence(list(cited.values())),
        )
        async with concurrency:
            try:
                batch: CitationScope = await request_json(
                    system, request, [], config, _citation_check_schema(sentence_ids)
                )
            except InvalidAssistantResponse:
                if not prepared_quotes:
                    raise
                return ["The checker could not verify this group of findings."], set()
        verdict = CitationCheck(
            scope_issues=batch.scope_issues,
            sentences=[
                SentenceCheck(
                    id=number, **getattr(batch, f"sentence_{number}").model_dump()
                )
                for number in sentence_ids
            ],
        )
        return citation_issues(
            group,
            {
                index: passage_for_agent(passage["text"])
                for index, passage in cited.items()
            },
            verdict,
            brief_section=brief_section,
        )

    results = await asyncio.gather(
        *(check_group(group) for group in citation_check_batches(sentences))
    )
    issues = [issue for group_issues, _ in results for issue in group_issues]
    supported = set().union(*(accepted for _, accepted in results))
    issues += [message for index, message in mismatches.items() if index in supported]
    supported.difference_update(mismatches)
    if brief_rule_on(DROP_UNCITED) and not any(
        row["citations"] and row["id"] in supported for row in sentences
    ):
        supported.clear()
    return CitationReview(
        issues, retain_supported_sentences(answer, sentences, supported)
    )


def _citation_check_schema(sentence_ids: list[int]) -> TypeAdapter[CitationScope]:
    batch_model = create_model(
        "CitationBatch",
        __base__=CitationScope,
        **{f"sentence_{number}": (CitationVerdict, ...) for number in sentence_ids},
    )
    return TypeAdapter(batch_model)


def citation_check_batches(sentences: list[dict]) -> Iterable[list[dict]]:
    """Bound the number of verdicts and source quotes requested in each reply."""
    batch: list[dict] = []
    citation_count = 0
    for sentence in sentences:
        size = len(sentence["citations"])
        if batch and (
            len(batch) >= _SENTENCES_PER_CHECK
            or citation_count + size > _CITATIONS_PER_CHECK
        ):
            yield batch
            batch = []
            citation_count = 0
        batch.append(sentence)
        citation_count += size
    if batch:
        yield batch


def _missing_quotes(
    check: SentenceCheck,
    cited: set[int],
    excerpts: dict[int, str],
    prepared_quotes: list[dict] | None = None,
) -> set[int]:
    substantiated = set()
    quotes = check.quotes.copy()
    quotes.extend(EvidenceQuote.model_validate(q) for q in prepared_quotes or [])
    for source in quotes:
        needle = match_key(source.quote)
        if source.citation in cited and len(needle.split()) >= 2:
            if f" {needle} " in excerpts.get(source.citation, ""):
                substantiated.add(source.citation)
    return cited - substantiated


def _sentence_outcome(
    row: dict, check: SentenceCheck, excerpts: dict[int, str], brief_section: bool
) -> tuple[str, str]:
    """What the check means for one sentence: ("supported", ""), ("note", "")
    for an Assistant heading or evidence gap, ("skip", "") or ("issue", why)."""
    cited = set(row["citations"])
    if not cited and not brief_section:
        if check.status == "evidence_gap":
            return "note", ""
        if check.status == "non_factual":
            return ("note" if HEADING.match(row["text"]) else "skip"), ""
    if brief_section and not cited and not brief_rule_on(DROP_UNCITED):
        return "supported", ""
    if check.status != "supported" or not cited:
        reason = check.issue or "Factual content lacks citation support."
        return "issue", f"Sentence {check.id}: {reason}"
    if brief_rule_on(QUOTES_IN_PASSAGE) and (
        missing := _missing_quotes(check, cited, excerpts, row.get("prepared_quotes"))
    ):
        labels = ", ".join(f"[{index}]" for index in sorted(missing))
        return "issue", f"Sentence {check.id} lacks verified quotes from {labels}."
    return "supported", ""


def citation_issues(
    sentences: list[dict],
    evidence: dict[int, str],
    verdict: CitationCheck,
    *,
    brief_section: bool = False,
) -> tuple[list[str], set[int]]:
    checks = {row.id: row for row in verdict.sentences}
    expected = {row["id"] for row in sentences}
    if len(verdict.sentences) != len(expected) or set(checks) != expected:
        return [
            "The citation checker did not assess each sentence exactly once."
        ], set()

    excerpts = {index: f" {match_key(text)} " for index, text in evidence.items()}
    issues = list(verdict.scope_issues)
    supported = set()
    notes = set()
    for row in sentences:
        check = checks[row["id"]]
        outcome, issue = _sentence_outcome(row, check, excerpts, brief_section)
        if outcome == "note":
            notes.add(check.id)
        elif outcome == "supported":
            supported.add(check.id)
        elif outcome == "issue":
            issues.append(issue)
    if verdict.scope_issues:
        return issues, set()
    return issues, supported | notes
