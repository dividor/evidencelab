"""Brief tab routes — research-brief outline generation.

The Brief tab assembles an evidence brief from section headings, then runs the
existing deep-research assistant (``/assistant/chat/stream``) per section. The
only net-new capability needed server-side is turning a user's question into a
starter outline, which this thin endpoint provides via the shared LLM client.

Per-section research and synthesis reuse the assistant route; no new search or
synthesis code lives here. Errors are returned generically per SECURITY.md;
full detail is logged server-side only.
"""

import logging
import sys
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

from ui.backend.auth.optional_user import optional_session as _session_dep
from ui.backend.auth.optional_user import resolve_optional_user as _resolve_user_dep
from ui.backend.auth.schemas import BRIEF_PROMPT_MAX_CHARS
from ui.backend.schemas import (
    BriefHeading,
    BriefOutlineRequest,
    BriefOutlineResponse,
    BriefReviseRequest,
    BriefReviseResponse,
)
from ui.backend.services import llm_service as llm_service_module
from ui.backend.services.ai_daily_limit import require_ai_allowance
from ui.backend.services.brief_section_prompt import brief_section_prompt_for_groups
from ui.backend.services.brief_voices import voice_for_writing
from ui.backend.services.data_source_access import settle_data_source
from ui.backend.services.group_settings import user_groups
from ui.backend.services.llm_choice import BRIEF, user_group_choice
from ui.backend.services.usage_recorder import schedule_llm_usage_recording
from ui.backend.utils.app_limits import get_rate_limits, limiter
from ui.backend.utils.llm_request_limits import check_requested_llm

logger = logging.getLogger(__name__)

router = APIRouter()
_RL_SEARCH, _RL_DEFAULT, RATE_LIMIT_AI = get_rate_limits()


def _record_brief_usage(
    usage: Dict[str, Any], query: str, body: Any, user: Any
) -> None:
    """Accumulate one brief LLM call's usage onto the brief's activity row.

    Monitoring only: scheduled as a background task, so it adds no latency
    to — and can never fail — the outline/revise response.
    """
    schedule_llm_usage_recording(
        usage=usage,
        activity_type="brief",
        query=query,
        # getattr: direct handler calls (tests) receive the Depends sentinel.
        user_id=getattr(user, "id", None),
        session_id=body.session_id,
        search_id=body.activity_id,
    )


# Guardrail: a brief question is a short prompt, not a document.
_MAX_QUESTION_CHARS = 2000


def _validate_data_source(source: str) -> None:
    """Validate against the config.json whitelist (canonical app_state path)."""
    from ui.backend.utils.app_state import get_db_for_source

    try:
        get_db_for_source(source)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid data_source: {source}")
    except Exception:
        logger.exception("data_source validation failed")
        raise HTTPException(status_code=400, detail="Invalid data_source")


def _get_llm_service():
    """Resolve the LLM service module from runtime or fallback imports."""
    return (
        sys.modules.get("llm_service")
        or sys.modules.get("ui.backend.services.llm_service")
        or llm_service_module
    )


async def _brief_model_key(
    requested: Optional[str], data_source: str, user, session
) -> Optional[str]:
    """The model for a Brief call: the user's group choice (Group Settings >
    LLMs), which overrides the selected model combo, else the model the browser
    sent (the selected combo's), else config.json's chat/deep-research model.
    """
    chosen = await user_group_choice(session, user, BRIEF)
    if chosen:
        return chosen
    requested = (requested or "").strip() or None
    check_requested_llm(requested, None)
    return requested or _resolve_configured_model(data_source)


def _resolve_configured_model(data_source: str) -> Optional[str]:
    """Resolve the configured chat / deep-research LLM from config.json.

    Mirrors the frontend's combo resolution (``assistant_model`` then
    ``summarization_model``) over the model combos available for this data
    source, so the Brief tab uses the same model as the rest of the system
    rather than a hard-coded default — and works regardless of frontend timing.
    """
    try:
        from ui.backend.routes.config import get_config_model_combos

        combos = get_config_model_combos(data_source)
        for combo in combos.values():
            model_cfg = combo.get("assistant_model") or combo.get("summarization_model")
            if isinstance(model_cfg, dict) and model_cfg.get("model"):
                return str(model_cfg["model"])
    except Exception:
        logger.exception("Could not resolve configured model from config.json")
    return None


@router.post(
    "/brief/outline",
    response_model=BriefOutlineResponse,
    dependencies=[Depends(require_ai_allowance)],
)
@limiter.limit(RATE_LIMIT_AI)
async def generate_outline(
    request: Request,
    body: BriefOutlineRequest,
    user=Depends(_resolve_user_dep),
    session=Depends(_session_dep),
) -> BriefOutlineResponse:
    """Generate a research-brief outline (title + section headings) from a question."""
    question = (body.question or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="question is required")
    if len(question) > _MAX_QUESTION_CHARS:
        raise HTTPException(status_code=400, detail="question is too long")
    body.data_source = await settle_data_source(body.data_source, user, session)
    _validate_data_source(body.data_source)

    # The group's Brief model, else the model the frontend sent (the selected
    # combo), else the configured chat/deep-research model from config.json —
    # never a hard-coded default — so the outline works even before the UI's
    # combo fetch resolves.
    model_key = await _brief_model_key(body.model, body.data_source, user, session)
    if not model_key:
        raise HTTPException(
            status_code=503, detail="No chat/deep-research model is configured"
        )

    sources = [s.model_dump() for s in body.sources] if body.sources else None

    try:
        llm_service = _get_llm_service()
        _title, headings, usage = await llm_service.generate_brief_outline(
            question=question,
            model_key=model_key,
            sources=sources,
            instructions=body.instructions,
            num_headings=body.num_headings,
        )
        _record_brief_usage(usage, question, body, user)
        # The brief title is the user's topic, per product spec.
        return BriefOutlineResponse(
            title=question,
            headings=[BriefHeading(**h) for h in headings],
        )
    except Exception:
        logger.error("Brief outline generation failed", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to generate outline")


@router.post(
    "/brief/revise",
    response_model=BriefReviseResponse,
    dependencies=[Depends(require_ai_allowance)],
)
@limiter.limit(RATE_LIMIT_AI)
async def revise_section(
    request: Request,
    body: BriefReviseRequest,
    user=Depends(_resolve_user_dep),
    session=Depends(_session_dep),
) -> BriefReviseResponse:
    """Surgically revise a section's markdown per an instruction (Brief "Edit").

    A single LLM copy-edit — NOT deep research — so the section keeps its wording
    and inline [n] citations and only the smallest necessary changes are made.
    """
    content = body.content or ""
    instruction = (body.instruction or "").strip()
    if not content.strip():
        raise HTTPException(status_code=400, detail="content is required")
    if not instruction:
        raise HTTPException(status_code=400, detail="instruction is required")
    if len(instruction) > BRIEF_PROMPT_MAX_CHARS:
        raise HTTPException(status_code=400, detail="instruction is too long")
    body.data_source = await settle_data_source(body.data_source, user, session)
    _validate_data_source(body.data_source)
    voice = await voice_for_writing(
        session, user, body.voice_profile_id, page_text=body.voice_instructions
    )

    model_key = await _brief_model_key(body.model, body.data_source, user, session)
    if not model_key:
        raise HTTPException(
            status_code=503, detail="No chat/deep-research model is configured"
        )

    try:
        llm_service = _get_llm_service()
        groups = (
            await user_groups(session, user.id)
            if session and getattr(user, "id", None)
            else []
        )
        revised, usage = await llm_service.revise_brief_section(
            writing_guide=brief_section_prompt_for_groups(groups),
            document_instructions=body.document_instructions,
            section_instructions=body.section_instructions,
            target_words=body.target_words,
            content=content,
            instruction=instruction,
            model_key=model_key,
            voice_instructions=(voice or "").strip() or None,
            introduces_sub_sections=body.introduces_sub_sections,
        )
        _record_brief_usage(usage, instruction, body, user)
        return BriefReviseResponse(content=revised)
    except Exception:
        logger.error("Brief section revise failed", exc_info=True)
        raise HTTPException(status_code=500, detail="Failed to revise section")
