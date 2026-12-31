import json
import logging
import os
import sys
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from ui.backend.schemas import (
    AISummaryRequest,
    AISummaryResponse,
    LlmUsagePayload,
    TranslateRequest,
)
from ui.backend.services import llm_service as llm_service_module
from ui.backend.services import translation_service
from ui.backend.services.ai_daily_limit import AiDailyLimitReached, require_ai_allowance
from ui.backend.services.llm_choice import SUMMARY, user_group_choice
from ui.backend.services.translation_providers import (
    TranslationConfigError,
    TranslationDisabledError,
    TranslationFailedError,
)
from ui.backend.services.usage_recorder import (
    schedule_daily_spend_recording,
    schedule_llm_usage_recording,
)
from ui.backend.utils.app_limits import (
    get_rate_limit_translate,
    get_rate_limits,
    limiter,
)
from ui.backend.utils.app_state import logger
from ui.backend.utils.errors import (
    server_error,
    stream_error_message,
    translation_failed,
)
from ui.backend.utils.llm_request_limits import check_model_config, check_requested_llm

_RATE_LIMIT_SEARCH, _RATE_LIMIT_DEFAULT, RATE_LIMIT_AI = get_rate_limits()
RATE_LIMIT_TRANSLATE = get_rate_limit_translate()
router = APIRouter()

# ---------------------------------------------------------------------------
# Conditional user-module imports (same pattern as config.py)
# ---------------------------------------------------------------------------
_UM_RAW = os.environ.get("USER_MODULE", "off").lower()
_USER_MODULE = _UM_RAW not in ("off", "0", "false", "no")

if _USER_MODULE:
    from ui.backend.auth.db import get_async_session as _get_session_dep
    from ui.backend.auth.models import UserGroup, UserGroupMember
    from ui.backend.auth.users import optional_current_user as _resolve_user_dep
else:

    async def _noop_user():  # type: ignore[misc]
        return None

    async def _noop_session():  # type: ignore[misc]
        return None

    _resolve_user_dep = _noop_user  # type: ignore[assignment]
    _get_session_dep = _noop_session  # type: ignore[assignment]


def _get_llm_service():
    """Resolve the LLM service module from runtime or fallback imports."""
    return (
        sys.modules.get("llm_service")
        or sys.modules.get("ui.backend.services.llm_service")
        or llm_service_module
    )


async def _resolve_summary_prompt(user, session) -> str | None:
    """Return the first non-null summary_prompt from the user's groups."""
    if not _USER_MODULE or user is None or session is None:
        return None
    stmt = (
        select(UserGroup.summary_prompt, UserGroup.name, UserGroup.is_default)
        .join(UserGroupMember, UserGroupMember.group_id == UserGroup.id)
        .where(
            UserGroupMember.user_id == user.id,
            UserGroup.summary_prompt.isnot(None),
            UserGroup.summary_prompt != "",
        )
        .order_by(UserGroup.is_default, UserGroup.name)
        .limit(1)
    )
    result = await session.execute(stmt)
    row = result.first()
    if row:
        prompt, group_name, is_default = row
        user_email = getattr(user, "email", "unknown")
        logger.info(
            "Resolved summary prompt for user=%s from group=%s (default=%s), len=%d",
            user_email,
            group_name,
            is_default,
            len(prompt),
        )
        return prompt
    logger.info(
        "No group summary prompt found for user=%s", getattr(user, "email", "unknown")
    )
    return None


def _record_summary_usage(
    usage: dict, body: AISummaryRequest, user, trace_url: Optional[str] = None
) -> None:
    """Accumulate a summary call's usage (and trace link) onto its search activity row.

    Server-side recording keyed by the ``search_id`` the frontend sends with
    the request — this covers drill-down summaries too (same id, so their
    usage sums onto the parent search's row) without relying on the client
    echoing usage back through the activity routes. Requests without a
    ``search_id`` are left to the legacy client echo path — recording them
    here as well would double-count against older bundles that still PATCH
    usage through the activity routes.

    Monitoring only: scheduled as a background task, so it adds no latency
    to — and can never fail — the summary path.
    """
    if not body.search_id:
        # The activity row is left to the client, but the day's AI total
        # (AI_DAILY_COST_LIMIT_USD) still counts the call.
        schedule_daily_spend_recording(usage=usage)
        return
    schedule_llm_usage_recording(
        usage=usage,
        activity_type=None,
        query=body.query,
        # getattr: direct handler calls (tests) receive the Depends sentinel.
        user_id=getattr(user, "id", None),
        session_id=body.session_id,
        search_id=body.search_id,
        trace_url=trace_url,
    )


def _resolve_temperature(body: AISummaryRequest) -> Optional[float]:
    """The request's explicit temperature (a user or team setting) wins over
    the model combo's configured temperature."""
    if body.temperature is not None:
        return body.temperature
    return body.summary_model_config.temperature if body.summary_model_config else None


@router.post("/translate")
@limiter.limit(RATE_LIMIT_TRANSLATE)
async def translate(
    request: Request,
    body: TranslateRequest,
    user=Depends(_resolve_user_dep),
):
    """
    Translate text into the target language with the site's translation
    provider (``TRANSLATION_PROVIDER``).
    """
    try:
        logging.info(
            "Translation Request: len=%s, source=%s, target=%s, text_preview='%s'",
            len(body.text),
            body.source_language,
            body.target_language,
            body.text[:100],
        )
        translated_text = await translation_service.translate_text(
            body.text,
            body.target_language,
            body.source_language,
            model=await translation_service.model_for(user),
            # getattr: direct handler calls (tests) receive the Depends sentinel.
            user_id=getattr(user, "id", None),
        )
        logging.info(
            "Translation Result: len=%s, text_preview='%s'",
            len(translated_text),
            translated_text[:100],
        )

        return {"translated_text": translated_text}

    except (TranslationDisabledError, TranslationConfigError) as exc:
        raise HTTPException(status_code=501, detail=str(exc))
    except TranslationFailedError as exc:
        raise translation_failed(exc, logger) from exc
    except AiDailyLimitReached:
        raise
    except Exception as e:
        raise server_error(e, "Translation error", logger) from e


def _check_summary_model(body: AISummaryRequest) -> None:
    """Refuse a model or token budget config.json does not allow."""
    if body.summary_model_config is not None:
        check_model_config(body.summary_model_config)
    else:
        check_requested_llm(body.summary_model, None)


async def _summary_model_key(body: AISummaryRequest, user, session) -> Optional[str]:
    """The model for this summary: the user's group choice (Group Settings >
    LLMs), which overrides the request's model combo, else the request's model.

    The request's token budget was already checked against the request's model
    (``_check_summary_model``) and applies to the chosen model as it is: an
    administrator chose that model, so its budget isn't checked again against
    the limits config.json sets for its other uses.
    """
    summary_config = body.summary_model_config
    chosen = await user_group_choice(session, user, SUMMARY) if _USER_MODULE else None
    if chosen:
        return chosen
    return summary_config.model if summary_config else body.summary_model


@router.post("/ai-summary/stream", dependencies=[Depends(require_ai_allowance)])
@limiter.limit(RATE_LIMIT_AI)
async def stream_summary(
    request: Request,
    body: AISummaryRequest,
    user=Depends(_resolve_user_dep),
    session=Depends(_get_session_dep),
):
    """
    Stream an AI summary of search results using HuggingFace LLM via LangChain.
    Returns Server-Sent Events (SSE) for progressive display.
    """
    _check_summary_model(body)
    model_key = await _summary_model_key(body, user, session)
    # Resolve group-level summary prompt override (if user is logged in)
    system_prompt_override = await _resolve_summary_prompt(user, session)

    async def event_generator():
        """Stream summary tokens and completion events as SSE."""
        try:
            llm_service = _get_llm_service()
            # Convert Pydantic models to dicts for the LLM service
            results_dicts = [result.dict() for result in body.results]

            # Get the rendered prompt for the initial event
            prompt = llm_service.render_prompt(
                query=body.query,
                results=results_dicts,
                max_results=body.max_results,
                system_prompt_override=system_prompt_override,
            )

            # Send prompt as first event
            yield f"data: {json.dumps({'type': 'prompt', 'prompt': prompt})}\n\n"

            # Stream the summary tokens
            full_summary = ""
            stream_metadata = {}
            summary_config = body.summary_model_config
            temperature = _resolve_temperature(body)
            max_tokens = summary_config.max_tokens if summary_config else None
            logger.info(
                "AI summary stream config: model_key=%s, temperature=%s, max_tokens=%s",
                model_key,
                temperature,
                max_tokens,
            )
            async for item in llm_service.stream_ai_summary(
                query=body.query,
                results=results_dicts,
                max_results=body.max_results,
                model_key=model_key,
                temperature=temperature,
                max_tokens=max_tokens,
                system_prompt_override=system_prompt_override,
            ):
                if isinstance(item, dict):
                    # Metadata dict yielded at the end of the stream
                    stream_metadata = item
                else:
                    full_summary += item
                    yield f"data: {json.dumps({'type': 'token', 'token': item})}\n\n"

            # Send completion event with metadata
            completion_data = {
                "type": "done",
                "query": body.query,
                "results_count": len(body.results),
                "summary": full_summary,
            }
            # Trace link from the configured tracing backend. The legacy
            # langsmith_trace_url key is emitted alongside trace_url for one
            # release so older frontend bundles keep working.
            trace_url = stream_metadata.get("trace_url")
            if trace_url:
                completion_data["trace_url"] = trace_url
                completion_data["langsmith_trace_url"] = trace_url
            # Record usage server-side against the search's activity row (the
            # authoritative path), and still forward it on the done event for
            # transparency / older clients that PATCH it themselves.
            usage_payload = {
                k: stream_metadata[k]
                for k in ("llm_model", "prompt_tokens", "completion_tokens")
                if k in stream_metadata
            }
            if usage_payload:
                completion_data["usage"] = usage_payload
                _record_summary_usage(usage_payload, body, user, trace_url)
            yield f"data: {json.dumps(completion_data)}\n\n"

        except Exception as e:
            message = stream_error_message(e, "AI summary streaming error", logger)
            yield f"data: {json.dumps({'type': 'error', 'error': message})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/ai-summary",
    response_model=AISummaryResponse,
    dependencies=[Depends(require_ai_allowance)],
)
@limiter.limit(RATE_LIMIT_AI)
async def generate_summary(
    request: Request,
    body: AISummaryRequest,
    user=Depends(_resolve_user_dep),
    session=Depends(_get_session_dep),
):
    """
    Generate an AI summary of search results using HuggingFace LLM via LangChain.

    Uses the top N results (default: 20) to generate a concise summary.
    Requires HUGGINGFACE_API_KEY to be set in environment.
    """
    _check_summary_model(body)
    model_key = await _summary_model_key(body, user, session)
    # Resolve group-level summary prompt override (if user is logged in)
    system_prompt_override = await _resolve_summary_prompt(user, session)

    try:
        llm_service = _get_llm_service()
        # Convert Pydantic models to dicts for the LLM service
        results_dicts = [result.dict() for result in body.results]

        # Generate summary using LLM
        summary_config = body.summary_model_config
        temperature = _resolve_temperature(body)
        max_tokens = summary_config.max_tokens if summary_config else None
        logger.info(
            "AI summary config: model_key=%s, temperature=%s, max_tokens=%s",
            model_key,
            temperature,
            max_tokens,
        )
        summary, usage = await llm_service.generate_ai_summary_with_usage(
            query=body.query,
            results=results_dicts,
            max_results=body.max_results,
            model_key=model_key,
            temperature=temperature,
            max_tokens=max_tokens,
            system_prompt_override=system_prompt_override,
        )
        _record_summary_usage(usage, body, user)

        # Get the rendered prompt for debugging/transparency
        prompt = llm_service.render_prompt(
            query=body.query,
            results=results_dicts,
            max_results=body.max_results,
            system_prompt_override=system_prompt_override,
        )

        return AISummaryResponse(
            summary=summary,
            query=body.query,
            results_count=len(body.results),
            prompt=prompt,
            usage=LlmUsagePayload(**usage) if usage else None,
        )

    except Exception as e:
        raise server_error(e, "AI summary generation error", logger) from e
