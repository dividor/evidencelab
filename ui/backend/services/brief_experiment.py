"""Generate an experimental section through the same research service as Brief."""

import re

from pydantic import BaseModel, Field, ValidationError, model_validator

from ui.backend.auth.schemas import (
    AssistantSearchSettings,
    BriefOutlineSection,
    BriefSectionPrompt,
)
from ui.backend.schemas.testing import BriefCase
from ui.backend.services.assistant_sentences import section_label_depth
from ui.backend.services.assistant_service import stream_research_response
from ui.backend.services.assistant_settings import assistant_prompt_templates
from ui.backend.services.brief_citation_model import cited_numbers_in_order
from ui.backend.services.brief_experiment_claims import is_factual_criterion
from ui.backend.services.brief_experiment_overlap import OverlapVerdict
from ui.backend.services.brief_factual_grading import grade_factual_claims
from ui.backend.services.brief_rules import BRIEF_RULES_KEY, BriefRules
from ui.backend.services.brief_section_prompt import (
    BriefSectionScope,
    apply_brief_section_scope,
    brief_search_query,
    brief_section_prompt_default,
    brief_section_scope_request,
)
from ui.backend.services.citation_fidelity import (
    strip_citation_markers,
    unresolved_numbers,
)
from ui.backend.services.group_settings import CITATION_CHECK_DEFAULT
from ui.backend.services.llm_choice import BRIEF, combo_default
from ui.backend.services.test_evaluators import (
    UnverifiedOverlapQuote,
    brief_assertion_type,
    judge_rubric_key,
)


def configure_brief(config, combo):
    assistant = combo.get("assistant_model") or combo.get("summarization_model") or {}
    assistant = assistant if isinstance(assistant, dict) else {}
    defaults = {
        "brief_model": combo_default(BRIEF, combo),
        "brief_temperature": assistant.get("temperature"),
        "brief_max_tokens": assistant.get("max_tokens"),
        "brief_citation_check": CITATION_CHECK_DEFAULT,
        "brief_prompt": brief_section_prompt_default(),
    }
    for key, value in defaults.items():
        config.setdefault(key, value)


def _settings(config):
    from ui.backend.routes.search import _parse_boost_fields, _parse_section_types

    values = {k: config[k] for k in AssistantSearchSettings.model_fields if k in config}
    values.update(
        field_boost_enabled=config["field_boost"],
        field_boost_fields=_parse_boost_fields(config["field_boost_fields"]),
        section_types=_parse_section_types(config["section_types"]),
        rerank_model_page_size=config.get("max_rerank_candidates") or None,
    )
    return AssistantSearchSettings.model_validate(values).model_dump(exclude_none=True)


def _case_assignment(raw):
    from ui.backend.services.brief_template_evaluation import TemplateSection

    if isinstance(raw, TemplateSection):
        return raw.assignment()
    case = BriefCase.model_validate(raw)
    section = BriefSectionPrompt(
        topic=case.query,
        outline=[
            *case.siblings,
            BriefOutlineSection(title=case.heading),
            *(child.model_copy(update={"level": 2}) for child in case.children),
        ],
        current=len(case.siblings),
        instructions=case.instructions,
        focus=case.guidance,
        voice_instructions=(
            case.voice_profile.instructions if case.voice_profile else case.voice
        ),
    )
    return case, section


async def run_brief_case(raw, config, source):
    case, section = _case_assignment(raw)
    target = case.target_words
    events = stream_research_response(
        query=case.heading,
        data_source=source,
        model_key=config["brief_model"],
        temperature=config.get("brief_temperature"),
        max_tokens=config.get("brief_max_tokens"),
        deep_research=True,
        search_settings=_settings(config),
        reranker_model=config.get("rerank_model") if config["rerank"] else None,
        brief_section=section,
        brief_section_prompt=config["brief_prompt"],
        initial_search_query=brief_search_query(section),
        introduces_sub_sections=[c.title for c in case.children] or None,
        target_words=target,
        citation_order=False,
        check_citations=config["brief_citation_check"],
        citation_model_key=(
            config["citation_model"] if config["brief_citation_check"] else None
        ),
        brief_rules=BriefRules.from_settings(
            {BRIEF_RULES_KEY: config.get("brief_rules") or {}}
        ),
    )
    out = {
        "capability": "brief",
        "summary": "",
        "sources": [],
        "searches": [],
        "written": False,
        "assignment": dict(
            topic=case.query,
            heading=case.heading,
            child_headings=[child.title for child in case.children],
            outline_headings=[item.title for item in section.outline],
            guidance=case.guidance,
            instructions=section.instructions,
            writing_guidance=config["brief_prompt"],
            voice=section.voice_instructions,
            voice_profile=(
                case.voice_profile.model_dump(mode="json")
                if case.voice_profile
                else None
            ),
            target_words=target,
        ),
        "siblings": [s.model_dump() for s in (*case.siblings, *case.children)],
        "reference_standard": case.reference_standard,
    }
    done = False
    async for event in events:
        kind = event["type"]
        if kind == "error":
            raise RuntimeError(event["error"])
        if kind == "token":
            out["summary"] = event["token"]
        elif kind == "brief_editorial_review":
            out["editorial_issues"] = event["issues"]
        elif kind == "sources":
            out["sources"] = event["sources"]
        elif kind == "search_status":
            out["searches"].extend(event["queries"])
        elif kind == "done":
            out.update(written=event["section_written"], usage=event.get("usage") or {})
            done = True
    if not done:
        raise RuntimeError("Brief generation ended before completion.")
    out["words"] = len(strip_citation_markers(out["summary"]).split())
    return out


def structure_result(output):
    draft = output["summary"]
    cited = set(cited_numbers_in_order(draft))
    available = {s["index"] for s in output["sources"]}
    problems = []
    if not output["written"] or not draft.strip():
        problems.append("No section was written.")
        problems.extend(output.get("editorial_issues", []))
    if not cited or cited - available or unresolved_numbers(draft):
        problems.append(
            "The section needs citations that resolve to returned passages."
        )
    body = [line for line in draft.splitlines() if not section_label_depth(line)]
    opening = re.split(r"\n\s*\n", "\n".join(body).strip(), maxsplit=1)[0]
    if draft.strip() and not cited_numbers_in_order(opening):
        problems.append("The opening paragraph needs a citation.")
    return {
        "type": "brief_structure",
        "passed": not problems,
        "score": float(not problems),
        "message": " ".join(problems)
        or f"{output['words']} words. Cited passages: {len(cited)}. Citations resolve.",
    }


class BriefVerdict(BaseModel):
    reason: str = Field(min_length=1)
    unmet: list[str]
    score: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def check_score(self):
        if self.unmet and self.score == 1:
            raise ValueError("Unmet requirements cannot receive full credit.")
        return self


class IntroductionVerdict(BaseModel):
    reason: str = Field(min_length=1)
    unmet: list[str]

    @property
    def score(self) -> float:
        return float(not self.unmet)


class RelevanceVerdict(BaseModel):
    negatives: list[str]
    positives: list[str]
    score: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def explain_deductions(self):
        if any(not item.strip() for item in self.negatives + self.positives):
            raise ValueError("Each listed reason must describe a finding.")
        if bool(self.negatives) != (self.score < 1):
            raise ValueError(
                "Every reduced relevance score needs a specific deduction."
            )
        return self

    @property
    def reason(self):
        return " ".join(self.negatives or self.positives)


UNCONFIRMED_REPETITION = (
    "The judge reported a finding repeated from another section, but could not "
    "quote it word for word from both sections, so the repetition could not be "
    "confirmed. Check this section by hand."
)


async def _grade(output, prompt, model, system, schema=BriefVerdict):
    from ui.backend.services.test_runner import _judge_call

    for attempt in range(2):
        try:
            raw, usage = await _judge_call(prompt, model, system)
        except Exception:
            if attempt:
                raise
            continue
        output.setdefault("judge_usage", []).append(usage)
        try:
            return schema.model_validate_json(raw, context=output), prompt
        except ValidationError as exc:
            unmatched = schema is OverlapVerdict and any(
                item["type"] == "value_error" for item in exc.errors()
            )
            if attempt:
                if unmatched:
                    raise UnverifiedOverlapQuote() from exc
                raise
            template = assistant_prompt_templates.get_template(
                "brief_experiment_judge.j2"
            )
            prompt += "\n" + template.render(
                repair=True,
                unmatched_verdict=raw if unmatched else None,
                other_sections=output.get("siblings") or [],
            )
    raise RuntimeError("The judge did not return a verdict.")


def _brief_grade_request(template, output, kind, rubric):
    assignment = output["assignment"]
    if kind == "brief_voice":
        return (
            "",
            template.render(voice_system=True),
            template.render(
                profile=assignment["voice_profile"],
                target_words=assignment.get("target_words"),
                draft=output["summary"],
            ),
        )
    if kind == "brief_intro_scope":
        if not assignment.get("child_headings"):
            return "Add child headings to evaluate an introduction.", "", ""
        return (
            "",
            template.render(intro_system=True),
            template.render(intro=True, assignment=assignment, draft=output["summary"]),
        )
    overlap = kind == "brief_overlap"
    if overlap and not any(
        (s.get("content") or "").strip() for s in output["siblings"]
    ):
        return "Provide another section with written text to test repetition.", "", ""
    writing = kind == "brief_writing"
    return (
        "",
        template.render(
            system=True,
            writing=writing,
            overlap=overlap,
            relevance=kind == "brief_relevance",
        ),
        template.render(
            rubric=rubric,
            assignment=assignment,
            paragraphs=re.split(r"\n\s*\n", output["summary"].strip()),
            words=len(strip_citation_markers(output["summary"]).split()),
            siblings=output["siblings"],
            sources=[
                {
                    key: source[key]
                    for key in ("index", "title", "page", "headings", "text")
                    if key in source
                }
                for source in output["sources"]
            ],
            standard=output["reference_standard"],
            overlap_only=overlap,
            writing_only=writing,
            relevance=kind == "brief_relevance",
        ),
    )


async def _relevance_assignment(output, model):
    """Grade the document questions assigned to this section, retaining shared instructions."""
    assignment = output["assignment"]
    headings = assignment.get("outline_headings") or []
    if len(headings) < 2 or not assignment.get("instructions"):
        return assignment
    section = BriefSectionPrompt(
        outline=[BriefOutlineSection(title=title, level=1) for title in headings],
        current=headings.index(assignment["heading"]),
        instructions=assignment["instructions"],
        focus=assignment.get("guidance"),
    )
    system, prompt, common, choices = brief_section_scope_request(section)
    if len(choices) < 2:
        return assignment
    selection, _ = await _grade(output, prompt, model, system, BriefSectionScope)
    scoped = apply_brief_section_scope(section, common, choices, selection)
    return {**assignment, "instructions": scoped.instructions}


async def _grade_criterion(template, output, kind, assertion, model, schema):
    if not output["written"]:
        return (0.0, "No section was written.", "")
    if kind == "brief_relevance":
        assignment = await _relevance_assignment(output, model)
        output = {
            **output,
            "assignment": assignment,
            "judge_usage": output.setdefault("judge_usage", []),
        }
    issue, system, prompt = _brief_grade_request(
        template, output, kind, assertion.get("rubric", "")
    )
    if issue:
        return (0.0, issue, "")
    try:
        verdict, prompt = await _grade(output, prompt, model, system, schema)
    except UnverifiedOverlapQuote:
        # The judge answered, but its quotes are not in both sections, so the
        # repetition it reports cannot be confirmed. Like factual evidence that
        # cannot be verified, that is a failed check, not a grading error.
        return (
            0.0,
            UNCONFIRMED_REPETITION,
            system + "\n\n" + prompt,
            {"repetitions": []},
        )
    decision = (verdict.score, verdict.reason, system + "\n\n" + prompt)
    if isinstance(verdict, RelevanceVerdict):
        return (
            *decision,
            {"relevance": verdict.model_dump(include={"negatives", "positives"})},
        )
    if isinstance(verdict, OverlapVerdict):
        return (
            *decision,
            {"repetitions": [p.evidence(output) for p in verdict.repeats]},
        )
    return decision


async def judge_brief(output, assertions, model):
    template = assistant_prompt_templates.get_template("brief_experiment_judge.j2")
    decisions = {}
    schemas = {
        "brief_intro_scope": IntroductionVerdict,
        "brief_overlap": OverlapVerdict,
        "brief_writing": BriefVerdict,
        "brief_voice": BriefVerdict,
        "brief_relevance": RelevanceVerdict,
        "llm_judge": BriefVerdict,
    }
    for assertion in assertions:
        if is_factual_criterion(assertion):
            key = judge_rubric_key({**assertion, "type": "brief_factual"})
            if output["written"] and key not in decisions:
                decisions[key] = await grade_factual_claims(
                    output, assertion["rubric"], model
                )
            continue
        kind = brief_assertion_type(assertion)
        if kind not in schemas:
            continue
        if kind == "brief_voice" and not output["assignment"].get("voice_profile"):
            continue
        key = (
            judge_rubric_key(assertion)
            if kind in ("llm_judge", "brief_writing", "brief_relevance")
            else kind
        )
        if key in decisions:
            continue
        decisions[key] = await _grade_criterion(
            template, output, kind, assertion, model, schemas[kind]
        )
    return lambda _draft, rubric: decisions[rubric]
