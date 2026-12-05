"""
Research Assistant API routes.

Provides endpoints for:
- Streaming research assistant chat via SSE
- Conversation thread CRUD (for authenticated users)
"""

import asyncio
import json
import logging
import os
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload
from starlette.concurrency import run_in_threadpool

from ui.backend.auth.schemas import AssistantChatRequest, ThreadRenameRequest
from ui.backend.services.ai_daily_limit import require_ai_allowance
from ui.backend.services.assistant_service import stream_research_response
from ui.backend.services.assistant_settings import (
    AssistantSettings,
    assistant_settings_for_groups,
)
from ui.backend.services.brief_rules import ALL_ON, BriefRules, brief_rules_for_groups
from ui.backend.services.brief_search_settings import (
    SEARCH_SETTINGS_KEY,
    effective_settings,
    group_defaults,
    parse_search_settings,
)
from ui.backend.services.brief_search_settings import (
    search_kwargs as brief_search_kwargs,
)
from ui.backend.services.brief_section_prompt import (
    brief_citation_check_for_groups,
    brief_search_query,
    brief_section_prompt_default,
    brief_section_prompt_for_groups,
    build_survey_prompt,
)
from ui.backend.services.brief_sources import (
    SOURCE_FILTERS_KEY,
    PreparedSourceFilters,
    SourceFiltersProblem,
    parse_source_filters,
    prepare_source_filters,
    validate_saved_source_filters,
)
from ui.backend.services.brief_voices import voice_for_writing
from ui.backend.services.data_source_access import settle_data_source
from ui.backend.services.group_settings import (
    CITATION_CHECK_DEFAULT,
    user_effective_settings,
    user_groups,
)
from ui.backend.services.llm_choice import (
    BRIEF,
    CITATION_CHECK,
    EMBEDDING,
    combo_default,
    config_defaults,
    run_combo,
    user_group_choice,
)
from ui.backend.services.usage_recorder import (
    schedule_daily_spend_recording,
    schedule_llm_usage_recording,
)
from ui.backend.utils.app_limits import get_rate_limits, limiter
from ui.backend.utils.app_state import get_db_for_source, get_pg_for_source
from ui.backend.utils.errors import stream_error_message
from ui.backend.utils.llm_request_limits import check_model_config, check_requested_llm

logger = logging.getLogger(__name__)

_, _, RATE_LIMIT_AI = get_rate_limits()
router = APIRouter()

# ---------------------------------------------------------------------------
# Conditional user-module imports (same pattern as summary.py)
# ---------------------------------------------------------------------------
_UM_RAW = os.environ.get("USER_MODULE", "off").lower()
_USER_MODULE = _UM_RAW not in ("off", "0", "false", "no")

if _USER_MODULE:
    from ui.backend.auth.db import get_async_session as _get_session_dep
    from ui.backend.auth.models import (
        Brief,
        ConversationMessage,
        ConversationThread,
        UserGroup,
        UserGroupMember,
    )
    from ui.backend.auth.users import current_active_user as _require_user_dep
    from ui.backend.auth.users import optional_current_user as _resolve_user_dep
else:

    async def _noop_user():
        return None

    async def _noop_session():
        return None

    _resolve_user_dep = _noop_user
    _require_user_dep = _noop_user
    _get_session_dep = _noop_session


async def _stored_brief_research(body: AssistantChatRequest, user, session):
    """The saved brief's sources and search settings, read without loading the
    rest of its content."""
    if not _USER_MODULE or user is None:
        raise HTTPException(status_code=400, detail="Saved briefs need you to sign in.")
    row = (
        await session.execute(
            select(
                Brief.user_id,
                Brief.data_source,
                Brief.content[SOURCE_FILTERS_KEY],
                Brief.content[SEARCH_SETTINGS_KEY],
            ).where(Brief.id == body.brief_id)
        )
    ).first()
    if row is None or row[0] != user.id:
        raise HTTPException(status_code=404, detail="Brief not found")
    if row[1] != body.data_source:
        raise HTTPException(
            status_code=400, detail="This brief belongs to another library."
        )
    return _StoredResearch(filters=row[2], settings=row[3])


@dataclass(frozen=True)
class _StoredResearch:
    """A saved brief's sources and search settings, as stored."""

    filters: Any
    settings: Any


async def _apply_section_voice(body: AssistantChatRequest, user, session) -> None:
    """Fill in the voice a Brief section is written with, from its profile.

    A profile the user cannot use is refused rather than written without
    (services/brief_voices.py)."""
    section = body.brief_section
    if section is None:
        return
    section.voice_instructions = await voice_for_writing(
        session, user, section.voice_profile_id, page_text=section.voice_instructions
    )


async def _stored_research(body: AssistantChatRequest, user, session):
    """The saved brief's sources and settings for section research; None for
    anything else (the survey carries its own, other requests have none)."""
    if body.brief_section is not None and body.brief_id is not None:
        return await _stored_brief_research(body, user, session)
    return None


async def _brief_source_filters(
    body: AssistantChatRequest, stored: Optional[_StoredResearch]
) -> Optional[PreparedSourceFilters]:
    """The sources a Brief request is limited to, checked and prepared once.

    Section research reads them from the stored brief; the survey before an
    outline carries them, because its brief isn't saved yet. Anything else
    searches the whole library.
    """
    if body.brief_survey is not None:
        raw = body.brief_survey.source_filters
        validate_saved_source_filters(raw, None, body.data_source or "")
    elif stored is not None:
        raw = stored.filters
    else:
        return None
    try:
        filters = parse_source_filters(raw)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if filters is None:
        return None
    source = body.data_source or ""
    try:
        return await run_in_threadpool(
            prepare_source_filters,
            filters,
            source,
            get_db_for_source(source),
            get_pg_for_source(source),
        )
    except SourceFiltersProblem as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


async def _brief_search_settings(
    body: AssistantChatRequest, stored: Optional[_StoredResearch], user, session
) -> Optional[Dict[str, Any]]:
    """The search settings a Brief request researches with, every one filled in.

    Section research reads them from the stored brief and the survey carries
    the new brief's; a setting the brief doesn't hold takes the user's group
    default. Anything else (the Assistant, a brief kept only in the browser)
    returns None and keeps the settings the page sent.
    """
    if body.brief_survey is not None and body.brief_survey.search_settings is not None:
        raw, status = body.brief_survey.search_settings, 422
    elif stored is not None:
        raw, status = stored.settings, 409
    else:
        return None
    try:
        saved = parse_search_settings(raw)
    except ValueError as exc:
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    groups = (
        await user_effective_settings(session, user.id)
        if _USER_MODULE and user is not None
        else {}
    )
    return effective_settings(saved, group_defaults(groups))


def _with_brief_settings(
    search_kwargs: Optional[Dict[str, Any]],
    reranker_model: Optional[str],
    brief_settings: Optional[Dict[str, Any]],
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """The search settings and reranker a request researches with.

    A brief's own settings decide its searches, whatever the page sent; the page
    still supplies the rest (the embedding model, the reranker's page size, a
    Get Updates date cutoff). With the brief's reranker off, no reranker runs.
    """
    if brief_settings is None:
        return search_kwargs, reranker_model
    merged = {**(search_kwargs or {}), **brief_search_kwargs(brief_settings)}
    return merged, reranker_model if brief_settings["rerank"] else None


# ---------------------------------------------------------------------------
# Group prompt resolution
# ---------------------------------------------------------------------------


async def _resolve_group_prompt(user, session) -> str | None:
    """Return the first non-null summary_prompt from the user's groups.

    This is the same logic used by the /ai-summary endpoint.  The group
    prompt provides domain-specific instructions that supplement the
    assistant's built-in system prompt.
    """
    if not _USER_MODULE or user is None or session is None:
        return None
    try:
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
            logger.info(
                "Resolved group prompt for assistant: group=%s (default=%s), len=%d",
                group_name,
                is_default,
                len(prompt),
            )
            return prompt
    except Exception as exc:
        logger.warning("Failed to resolve group prompt: %s", exc)
    return None


async def _assistant_settings(body, user, session) -> AssistantSettings:
    user_id = getattr(user, "id", None)
    if (
        not _USER_MODULE
        or body.usage_context == "brief"
        or user_id is None
        or session is None
    ):
        return AssistantSettings()
    return assistant_settings_for_groups(await user_groups(session, user_id))


async def _assistant_answer_prompt(
    settings: AssistantSettings, user, session
) -> str | None:
    if settings.answerInstructions or settings.answerPrompt:
        return settings.answerPrompt
    return await _resolve_group_prompt(user, session)


async def _research_preferences(
    body, user, session, assistant_settings: AssistantSettings
) -> tuple[str | None, bool, BriefRules]:
    """The Brief prompt, the citation check and the Brief writing rules this
    request runs with, decided from the user's groups."""
    if body.brief_survey is not None:
        return None, False, ALL_ON
    if body.brief_section is None:
        enabled = assistant_settings.citationCheck
        return None, CITATION_CHECK_DEFAULT if enabled is None else enabled, ALL_ON
    user_id = getattr(user, "id", None)
    groups = (
        await user_groups(session, user_id)
        if _USER_MODULE and user_id is not None and session is not None
        else []
    )
    citation_check = brief_citation_check_for_groups(groups)
    prompt = brief_section_prompt_for_groups(groups) or await run_in_threadpool(
        brief_section_prompt_default
    )
    return prompt, citation_check, brief_rules_for_groups(groups)


async def _citation_model(
    check_citations: bool, user, session, model_combo=None
) -> str | None:
    if not check_citations:
        return None
    selected = await user_group_choice(session, user, CITATION_CHECK)
    model = selected or combo_default(CITATION_CHECK, run_combo(model_combo))
    check_requested_llm(model, None)
    return model


# ---------------------------------------------------------------------------
# SSE heartbeat helper
# ---------------------------------------------------------------------------
_STREAM_STOP = object()
_HEARTBEAT_INTERVAL = 15  # seconds


async def _anext_or_stop(ait):
    """Await next item from async iterator, return sentinel at end."""
    try:
        return await ait.__anext__()
    except StopAsyncIteration:
        return _STREAM_STOP


# ---------------------------------------------------------------------------
# Streaming chat helpers
# ---------------------------------------------------------------------------


async def _group_search_settings(body: AssistantChatRequest, user, session):
    search_kwargs = (
        body.search_settings.model_dump(exclude_none=True)
        if body.search_settings
        else {}
    )
    embedding = await user_group_choice(session, user, EMBEDDING)
    if embedding:
        search_kwargs["embedding_model"] = embedding
    return search_kwargs or None


def _research_input(body: AssistantChatRequest) -> tuple[str, str | None]:
    """Return the writing prompt and an optional separate first search."""
    if body.brief_section:
        return body.query, brief_search_query(body.brief_section)
    if body.brief_survey:
        return build_survey_prompt(body.brief_survey), brief_search_query(
            body.brief_survey
        )
    return body.query, None


def _resolve_model_config(body: AssistantChatRequest):
    """Extract model key, temperature, max_tokens from the request."""
    cfg = body.assistant_model_config
    return (
        cfg.model if cfg else None,
        cfg.temperature if cfg else None,
        cfg.max_tokens if cfg else None,
    )


async def _purpose_model_key(
    body: AssistantChatRequest, model_key: Optional[str], user, session
) -> Optional[str]:
    """For a Brief request (``usage_context="brief"``: section research and the
    library survey), the group's Brief model (Group Settings > LLMs) overrides
    the model combo's; otherwise the model the request names."""
    if body.usage_context == "brief":
        return (
            await user_group_choice(session, user, BRIEF)
            or model_key
            or config_defaults()[BRIEF]
        )
    return model_key


async def _generation_options(body, settings, user, session):
    model_key, temperature, max_tokens = _resolve_model_config(body)
    if body.usage_context == "brief":
        model_key = await _purpose_model_key(body, model_key, user, session)
        return model_key, temperature, max_tokens
    return settings.model_options(model_key, temperature, max_tokens)


def _message_to_history_entry(msg) -> dict:
    """Convert a ``ConversationMessage`` row to the history-dict shape.

    Assistant entries carry their persisted ``sources`` (the citations
    list previously emitted on the SSE ``sources`` event) so the agent
    can re-use the same global citation numbers in follow-up turns
    instead of restarting from [1]. User entries never carry sources.
    """
    entry: dict = {"role": msg.role, "content": msg.content}
    if msg.role == "assistant":
        sources = (msg.sources or {}).get("citations")
        if sources:
            entry["sources"] = sources
    return entry


async def _load_conversation_history(body, user, session):
    """Load prior messages from a thread owned by the signed-in user."""
    if not (body.thread_id and _USER_MODULE and user and session):
        return []
    try:
        thread_id = uuid.UUID(body.thread_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Thread not found") from None
    stmt = (
        select(ConversationThread)
        .options(selectinload(ConversationThread.messages))
        .where(
            ConversationThread.id == thread_id, ConversationThread.user_id == user.id
        )
    )
    thread = (await session.execute(stmt)).scalar_one_or_none()
    if thread is None:
        raise HTTPException(status_code=404, detail="Thread not found")
    return [_message_to_history_entry(m) for m in thread.messages]


def _record_assistant_usage(event: dict, body: AssistantChatRequest, user) -> None:
    """Record a finished assistant turn's usage onto its activity row.

    Keyed by the ``activity_id`` the client sends with the request so the
    tokens land on the same row the client logs the conversation under.
    Brief section research passes its brief's stable id plus
    ``usage_context='brief'`` so every section's usage accumulates onto the
    one brief row — typed ``brief`` even when this recording creates it.

    Monitoring only: scheduled as a background task, so it adds no latency
    to — and can never fail — the stream (the done event always reaches
    the client).
    """
    usage = event.get("usage")
    if not usage:
        return
    if not body.activity_id:
        # No activity row to write, but the day's AI total
        # (AI_DAILY_COST_LIMIT_USD) still counts the turn.
        schedule_daily_spend_recording(usage=usage)
        return
    if body.usage_context == "brief":
        activity_type = "brief"
    elif body.deep_research:
        activity_type = "assistant-deep-research"
    else:
        activity_type = "assistant-basic"
    schedule_llm_usage_recording(
        usage=usage,
        activity_type=activity_type,
        query=body.query,
        # getattr: direct handler calls (tests) receive the Depends sentinel.
        user_id=getattr(user, "id", None),
        session_id=body.session_id,
        search_id=body.activity_id,
        trace_url=event.get("trace_url"),
    )


async def _stream_with_heartbeat(ait):
    """Yield events from *ait*, inserting SSE heartbeat comments on idle."""
    task = None
    try:
        while True:
            task = asyncio.create_task(_anext_or_stop(ait))
            while not task.done():
                done, _ = await asyncio.wait({task}, timeout=_HEARTBEAT_INTERVAL)
                if not done:
                    yield None  # caller sends heartbeat
            event = task.result()
            task = None
            if event is _STREAM_STOP:
                break
            yield event
    finally:
        if task and not task.done():
            task.cancel()


# ---------------------------------------------------------------------------
# Streaming chat endpoint
# ---------------------------------------------------------------------------


@router.post("/assistant/chat/stream", dependencies=[Depends(require_ai_allowance)])
@limiter.limit(RATE_LIMIT_AI)
async def stream_assistant_chat(
    request: Request,
    body: AssistantChatRequest,
    user=Depends(_resolve_user_dep),
    session=Depends(_get_session_dep),
):
    """
    Stream a research assistant response via Server-Sent Events.

    The agent performs: plan -> search -> synthesize -> reflect
    in a loop, streaming progress events at each phase.
    """
    body.data_source = await settle_data_source(body.data_source, user, session)
    await _apply_section_voice(body, user, session)
    stored = await _stored_research(body, user, session)
    source_filters = await _brief_source_filters(body, stored)
    brief_settings = await _brief_search_settings(body, stored, user, session)
    check_model_config(body.assistant_model_config)
    settings = await _assistant_settings(body, user, session)
    model_key, temperature, max_tokens = await _generation_options(
        body, settings, user, session
    )
    research_query, initial_search_query = _research_input(body)
    conversation_messages = await _load_conversation_history(body, user, session)
    # Client history can clarify the question. Only the server supplies evidence.
    if not conversation_messages and body.conversation_history:
        conversation_messages = [
            {key: message[key] for key in ("role", "content") if key in message}
            for message in body.conversation_history
        ]
    group_prompt = await _assistant_answer_prompt(settings, user, session)
    brief_section_prompt, check_citations, brief_rules = await _research_preferences(
        body, user, session, settings
    )
    citation_model_key = await _citation_model(
        check_citations, user, session, body.model_combo
    )

    search_kwargs, reranker_model = _with_brief_settings(
        await _group_search_settings(body, user, session),
        body.reranker_model,
        brief_settings,
    )

    async def event_generator():
        thread_id = body.thread_id
        last_synthesis = ""
        last_sources = None
        try:
            ait = stream_research_response(
                query=research_query,
                initial_search_query=initial_search_query,
                data_source=body.data_source,
                model_key=model_key,
                temperature=temperature,
                max_tokens=max_tokens,
                conversation_messages=conversation_messages,
                reranker_model=reranker_model,
                search_settings=search_kwargs,
                system_prompt_override=group_prompt,
                assistant_settings=settings,
                citation_order=body.usage_context != "brief",
                deep_research=body.deep_research,
                target_words=body.target_words,
                introduces_sub_sections=body.introduces_sub_sections,
                brief_section_prompt=brief_section_prompt,
                brief_section=body.brief_section,
                survey_only=body.brief_survey is not None,
                check_citations=check_citations,
                citation_model_key=citation_model_key,
                brief_rules=brief_rules,
                source_filters=source_filters,
                brief_search_settings=brief_settings,
            ).__aiter__()

            async for event in _stream_with_heartbeat(ait):
                if event is None:
                    yield ": heartbeat\n\n"
                    continue
                # Track synthesis text and sources for persistence
                etype = event.get("type")
                if etype == "token":
                    last_synthesis = event.get("token", "")
                elif etype == "sources":
                    last_sources = event.get("sources")
                if etype == "done":
                    _record_assistant_usage(event, body, user)
                if body.brief_survey is None and _should_persist(event, user, session):
                    logger.info(
                        "[deepres] done event: deep=%s synthesis_len=%d sources_count=%d",
                        body.deep_research,
                        len(last_synthesis),
                        len(last_sources or []),
                    )
                    persist_event = {
                        **event,
                        "synthesis": last_synthesis,
                        "sources": last_sources,
                    }
                    thread_id = await _try_persist(
                        session, user, body, persist_event, thread_id
                    )
                    if "threadId" in persist_event:
                        event["threadId"] = persist_event["threadId"]
                yield f"data: {json.dumps(event)}\n\n"

        except Exception as e:
            message = stream_error_message(e, "Assistant stream error", logger)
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


def _should_persist(event, user, session) -> bool:
    """Check if this event should trigger conversation persistence."""
    return (
        event.get("type") == "done"
        and event.get("section_written") is not False
        and _USER_MODULE
        and user is not None
        and session is not None
    )


async def _try_persist(session, user, body, event, thread_id):
    """Attempt to persist conversation, returning updated thread_id."""
    try:
        tid = await _persist_conversation(
            session=session,
            user=user,
            thread_id=body.thread_id,
            query=body.query,
            data_source=body.data_source,
            synthesis=event.get("synthesis", ""),
            sources=event.get("sources"),
        )
        event["threadId"] = str(tid)
        return tid
    except Exception as exc:
        logger.warning("Failed to persist conversation: %s", exc)
        return thread_id


async def _persist_conversation(
    session,
    user,
    thread_id,
    query,
    data_source,
    synthesis,
    sources,
):
    """Persist user and assistant messages to a conversation thread."""
    # Create or get thread
    if thread_id:
        tid = uuid.UUID(thread_id)
    else:
        # Create new thread with query as title (truncated)
        title = query[:200] if len(query) > 200 else query
        thread = ConversationThread(
            user_id=user.id,
            title=title,
            data_source=data_source,
        )
        session.add(thread)
        await session.flush()
        tid = thread.id

    # Save user message
    user_msg = ConversationMessage(
        thread_id=tid,
        role="user",
        content=query,
    )
    session.add(user_msg)

    # Save assistant message
    assistant_msg = ConversationMessage(
        thread_id=tid,
        role="assistant",
        content=synthesis or "",
        sources={"citations": sources} if sources else None,
    )
    session.add(assistant_msg)

    await session.commit()
    logger.info(
        "[deepres] persisted: thread=%s assistant_msg=%s content_len=%d sources_count=%d",
        tid,
        assistant_msg.id,
        len(synthesis or ""),
        len(sources or []),
    )
    return tid


# ---------------------------------------------------------------------------
# Thread CRUD endpoints (require authentication)
# ---------------------------------------------------------------------------


@router.get("/assistant/threads")
async def list_threads(
    user=Depends(_require_user_dep),
    session=Depends(_get_session_dep),
):
    """List conversation threads for the current user."""
    if not _USER_MODULE or not user or not session:
        raise HTTPException(status_code=401, detail="Authentication required")

    stmt = (
        select(
            ConversationThread.id,
            ConversationThread.title,
            ConversationThread.data_source,
            ConversationThread.created_at,
            ConversationThread.updated_at,
            func.count(ConversationMessage.id).label("message_count"),
        )
        .outerjoin(
            ConversationMessage,
            ConversationMessage.thread_id == ConversationThread.id,
        )
        .where(ConversationThread.user_id == user.id)
        .group_by(ConversationThread.id)
        .order_by(ConversationThread.updated_at.desc())
    )

    result = await session.execute(stmt)
    rows = result.all()

    return [
        {
            "id": str(row.id),
            "title": row.title,
            "dataSource": row.data_source,
            "messageCount": row.message_count,
            "createdAt": row.created_at.isoformat(),
            "updatedAt": row.updated_at.isoformat(),
        }
        for row in rows
    ]


@router.get("/assistant/threads/{thread_id}")
async def get_thread(
    thread_id: uuid.UUID,
    user=Depends(_require_user_dep),
    session=Depends(_get_session_dep),
):
    """Get a conversation thread with all messages."""
    if not _USER_MODULE or not user or not session:
        raise HTTPException(status_code=401, detail="Authentication required")

    stmt = (
        select(ConversationThread)
        .options(selectinload(ConversationThread.messages))
        .where(
            ConversationThread.id == thread_id,
            ConversationThread.user_id == user.id,
        )
    )

    result = await session.execute(stmt)
    thread = result.scalar_one_or_none()

    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    sorted_msgs = sorted(thread.messages, key=lambda m: m.created_at)
    return {
        "id": str(thread.id),
        "title": thread.title,
        "dataSource": thread.data_source,
        "createdAt": thread.created_at.isoformat(),
        "updatedAt": thread.updated_at.isoformat(),
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                "sources": m.sources,
                "createdAt": m.created_at.isoformat(),
            }
            for m in sorted_msgs
        ],
    }


@router.delete("/assistant/threads/{thread_id}")
async def delete_thread(
    thread_id: uuid.UUID,
    user=Depends(_require_user_dep),
    session=Depends(_get_session_dep),
):
    """Delete a conversation thread and all its messages."""
    if not _USER_MODULE or not user or not session:
        raise HTTPException(status_code=401, detail="Authentication required")

    stmt = select(ConversationThread).where(
        ConversationThread.id == thread_id,
        ConversationThread.user_id == user.id,
    )

    result = await session.execute(stmt)
    thread = result.scalar_one_or_none()

    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    await session.delete(thread)
    await session.commit()

    return {"status": "deleted", "id": str(thread_id)}


@router.patch("/assistant/threads/{thread_id}")
async def rename_thread(
    thread_id: uuid.UUID,
    body: ThreadRenameRequest,
    user=Depends(_require_user_dep),
    session=Depends(_get_session_dep),
):
    """Rename a conversation thread."""
    if not _USER_MODULE or not user or not session:
        raise HTTPException(status_code=401, detail="Authentication required")

    stmt = select(ConversationThread).where(
        ConversationThread.id == thread_id,
        ConversationThread.user_id == user.id,
    )

    result = await session.execute(stmt)
    thread = result.scalar_one_or_none()

    if not thread:
        raise HTTPException(status_code=404, detail="Thread not found")

    thread.title = body.title
    await session.commit()

    return {"status": "renamed", "id": str(thread_id), "title": body.title}
