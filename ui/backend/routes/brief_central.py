"""Brief Central routes — briefs, their sharing and comments.

Briefs are user-owned. Sharing is viewer-only: a share row grants read access
to a single user (matched by email) or to every member of a group (matched by
group name); see services/brief_sharing.py. Templates and voice & tone
profiles live in routes/brief_library.py.

Administrators (superusers) can list every brief, open any brief read-only and
copy any brief into their own. Opening or copying a brief they neither own nor
were sent is recorded in the audit log.

A brief's voice & tone profiles go with it: sharing a brief shares the ones its
owner owns, and a copy replaces any the new owner cannot use with one of their
own (see services/brief_voices.py).
"""

import copy
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import case, func, or_, select
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from ui.backend.auth.audit import write_audit_event
from ui.backend.auth.db import get_async_session
from ui.backend.auth.models import Brief, BriefComment, BriefShare, User, UserGroup
from ui.backend.auth.schemas import (
    BriefCommentCreate,
    BriefCommentRead,
    BriefCommentUpdate,
    BriefCreate,
    BriefListItem,
    BriefRead,
    BriefSearchSettingsDescribe,
    BriefSearchSettingsDescription,
    BriefShareCreate,
    BriefSourceFilterProblem,
    BriefUpdate,
)
from ui.backend.auth.testing_models import BriefCitationCheck
from ui.backend.auth.users import current_active_user, current_superuser
from ui.backend.schemas.testing import (
    BriefCheckRun,
    BriefCheckStart,
    BriefCitationCheckRead,
    BriefFactCheckEvidence,
    BriefFactCheckEvidenceRead,
    BriefFactCheckLegendItem,
    BriefFactCheckMark,
    BriefFactCheckRead,
    BriefFactCheckSection,
)
from ui.backend.services import brief_check_runs
from ui.backend.services import brief_citations as bc
from ui.backend.services.ai_daily_limit import require_ai_allowance
from ui.backend.services.brief_activity import upsert_brief_activity
from ui.backend.services.brief_citations_convert import convert_legacy, is_legacy
from ui.backend.services.brief_fact_check import (
    brief_changed,
    fact_check,
    fact_check_evidence,
)
from ui.backend.services.brief_search_settings import (
    SEARCH_SETTINGS_KEY,
    effective_settings,
    group_defaults,
    parse_search_settings,
    sections_with_other_settings,
    setting_labels,
    validate_saved_search_settings,
)
from ui.backend.services.brief_sharing import (
    ShareTarget,
    add_share,
    item_share_targets,
    owner_name,
    remove_share,
    share_targets,
    shared_with,
    user_group_ids,
)
from ui.backend.services.brief_sources import (
    SOURCE_FILTERS_KEY,
    SourceFiltersCheck,
    check_source_filters,
    parse_source_filters,
    sections_with_other_sources,
    validate_saved_source_filters,
)
from ui.backend.services.brief_version_store import (
    VersionChange,
    count_versions,
    record_version,
)
from ui.backend.services.brief_versions import KIND_COPIED, KIND_CREATED
from ui.backend.services.brief_voices import (
    brief_voice_ids,
    relink_brief_content,
    relinked,
    share_owned_voices,
    voices_for_owner,
)
from ui.backend.services.group_settings import user_effective_settings
from ui.backend.utils.app_limits import get_rate_limits, limiter
from ui.backend.utils.app_state import validate_data_source

logger = logging.getLogger(__name__)

# Share-dialog suggestions: enough characters to be a deliberate lookup, and a
# short list so the dialog never doubles as a directory dump.
MIN_SHARE_QUERY_CHARS = 2
SHARE_SUGGESTION_LIMIT = 8
router = APIRouter()
_RL_SEARCH, _RL_DEFAULT, _RL_AI = get_rate_limits()

_BRIEF_NOT_FOUND = "Brief not found"
EVENT_BRIEF_ADMIN_VIEWED = "brief_admin_viewed"
EVENT_BRIEF_ADMIN_COPIED = "brief_admin_copied"
_COPY_SUFFIX = " (copy)"
_TITLE_MAX = 500


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _get_owned_brief(
    session: AsyncSession, brief_id: uuid.UUID, user: User
) -> Brief:
    """Load a brief owned by *user* or raise 404."""
    result = await session.execute(
        select(Brief).where(Brief.id == brief_id, Brief.user_id == user.id)
    )
    brief = result.scalars().first()
    if not brief:
        raise HTTPException(status_code=404, detail=_BRIEF_NOT_FOUND)
    return brief


async def _is_shared_with(
    session: AsyncSession, brief_id: uuid.UUID, user: User
) -> bool:
    """True when the brief is shared with the user or one of their groups."""
    group_ids = await user_group_ids(session, user.id)
    share_rows = await session.execute(
        select(BriefShare.id).where(
            BriefShare.brief_id == brief_id,
            shared_with(BriefShare, user.id, group_ids),
        )
    )
    return share_rows.scalars().first() is not None


async def _get_viewable_brief(
    session: AsyncSession, brief_id: uuid.UUID, user: User
) -> tuple[Brief, bool]:
    """Load a brief the user owns, was granted view access to, or — for an
    administrator — any brief, read-only.

    Returns (brief, can_edit). Raises 404 when the brief does not exist or the
    user has no access — the two cases are indistinguishable on purpose.
    """
    result = await session.execute(select(Brief).where(Brief.id == brief_id))
    brief = result.scalars().first()
    if not brief:
        raise HTTPException(status_code=404, detail=_BRIEF_NOT_FOUND)
    if brief.user_id == user.id:
        return brief, True
    if user.is_superuser or await _is_shared_with(session, brief_id, user):
        return brief, False
    raise HTTPException(status_code=404, detail=_BRIEF_NOT_FOUND)


async def _audit_admin_access(
    session: AsyncSession, request: Request, brief: Brief, user: User, event: str
) -> None:
    """Record an administrator reaching a brief they neither own nor were sent."""
    if not user.is_superuser or brief.user_id == user.id:
        return
    if await _is_shared_with(session, brief.id, user):
        return
    await write_audit_event(
        event,
        user_id=user.id,
        user_email=user.email,
        ip_address=_client_ip(request),
        details={
            "brief_id": str(brief.id),
            "owner_id": str(brief.user_id),
            "title": brief.title,
        },
    )


def citation_http_error(exc: bc.BriefCitationError) -> HTTPException:
    """A citation error as the HTTP response it deserves: a brief stored
    before citation format 2 is a conflict to resolve by conversion, an
    over-sized brief is refused, anything else is a bad request."""
    if isinstance(exc, bc.LegacyBriefError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, bc.BriefTooLargeError):
        return HTTPException(status_code=413, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def read_content(brief: Brief) -> dict:
    """The brief as the API returns it: originals summarised, display
    sources expanded (see ``brief_citations.expand_for_read``)."""
    try:
        return bc.expand_for_read(brief.content or {})
    except bc.BriefCitationError as exc:
        raise citation_http_error(exc)


async def store_brief_content(
    session: AsyncSession,
    brief: Brief,
    content: dict,
    user: User,
    change: Optional[VersionChange] = None,
    created: bool = False,
) -> None:
    """Save recomputed content, write the version it makes and refresh the
    brief's Activity row, all in one transaction. ``created`` marks a brief
    being saved for the first time (it has no earlier content). A new dict is
    assigned so the ORM sees the change."""
    previous = None if created else brief.content
    previous_at = None if created else brief.updated_at
    brief.content = copy.deepcopy(content)
    try:
        await record_version(
            session, brief, previous, user.id, change, previous_at=previous_at
        )
    except bc.BriefCitationError as exc:
        raise citation_http_error(exc)
    await upsert_brief_activity(
        session,
        content=brief.content,
        title=brief.title,
        brief_id=brief.id,
        user_id=brief.user_id,
    )
    await session.commit()
    await session.refresh(brief)


def new_brief_content(content: dict, convert: bool) -> dict:
    """Content for a brief being created: a format-2 structure is applied to
    an empty brief (template text becomes a run); a brief in its full stored
    form (a browser-held brief being uploaded, recognised by its ``sources``
    list) is recomputed and kept; a legacy brief is converted only when the
    client asks for it explicitly."""
    try:
        if is_legacy(content):
            if not convert:
                raise bc.LegacyBriefError(
                    "Brief content predates citation format 2; send convert=true "
                    "to convert it on upload"
                )
            return convert_legacy(content)[0]
        if "sources" in content:
            return bc.renumber(copy.deepcopy(content))
        skeleton: dict = {
            "citationsVersion": bc.CITATIONS_VERSION,
            "referenceGrouping": content.get("referenceGrouping")
            or bc.GROUPING_PASSAGE,
            "sources": [],
            "sections": [],
        }
        return bc.apply_structure(skeleton, content)
    except bc.BriefCitationError as exc:
        raise citation_http_error(exc)


async def _to_brief_read(
    session: AsyncSession, brief: Brief, can_edit: bool
) -> BriefRead:
    """Build the full read model, including owner name and share targets."""
    owner = await session.get(User, brief.user_id)
    sources = _source_filters_check(brief)
    settings = await _search_settings_check(session, brief, sources)
    return BriefRead(
        id=brief.id,
        user_id=brief.user_id,
        title=brief.title,
        query=brief.query,
        data_source=brief.data_source,
        voice_profile_id=brief.voice_profile_id,
        content=read_content(brief),
        owner_name=owner_name(owner) if owner else None,
        can_edit=can_edit,
        shared_with=(
            await share_targets(session, BriefShare, BriefShare.brief_id, brief.id)
            if can_edit
            else []
        ),
        version_count=await count_versions(session, brief.id),
        source_filter_labels=sources.labels,
        source_filter_problems=[
            BriefSourceFilterProblem(**problem) for problem in sources.problems
        ],
        sections_with_other_sources=_in_brief_order(
            brief.content or {},
            set(sections_with_other_sources(brief.content or {}, sources.labels))
            | set(settings.other_sections),
        ),
        search_settings=settings.effective,
        search_setting_labels=settings.labels,
        created_at=brief.created_at,
        updated_at=brief.updated_at,
    )


@dataclass
class _SettingsCheck:
    effective: dict
    labels: list
    other_sections: list


async def _search_settings_check(
    session: AsyncSession, brief: Brief, sources: SourceFiltersCheck
) -> _SettingsCheck:
    """The settings research uses for this brief, the ones that differ from
    its owner's group defaults, and the sections written with other settings.

    Saved settings that are no longer valid are reported with the filters'
    problems, so research refuses to run until they are saved again.
    """
    defaults = group_defaults(await user_effective_settings(session, brief.user_id))
    content = brief.content or {}
    try:
        saved = parse_search_settings(content.get(SEARCH_SETTINGS_KEY))
    except ValueError as exc:
        sources.problems.append({"field": "", "message": str(exc)})
        return _SettingsCheck(defaults, [], [])
    effective = effective_settings(saved, defaults)
    return _SettingsCheck(
        effective,
        setting_labels(effective, defaults, brief.data_source or ""),
        sections_with_other_settings(content, effective),
    )


def _in_brief_order(content: dict, section_ids: set) -> list:
    return [
        s["id"] for s in content.get("sections") or [] if s.get("id") in section_ids
    ]


def _source_filters_check(brief: Brief) -> SourceFiltersCheck:
    """The brief's sources as labels, and the fields this library no longer has."""
    raw = (brief.content or {}).get(SOURCE_FILTERS_KEY)
    try:
        filters = parse_source_filters(raw)
    except ValueError as exc:
        return SourceFiltersCheck(problems=[{"field": "", "message": str(exc)}])
    return check_source_filters(filters, brief.data_source or "")


def _list_columns() -> tuple:
    """The columns a brief list shows, never ``content``.

    ``content`` holds every section's text and sources and runs to megabytes
    per brief (39 briefs held 31 MB, the largest 3.4 MB, measured 2026-11-25).
    Loading it to show a list kept Brief Central waiting and held up the API's
    other requests while it was decoded. Postgres counts the sections and
    reads ``sourceCount`` instead.
    """
    sections = Brief.content["sections"]
    return (
        Brief.id,
        Brief.user_id,
        Brief.title,
        Brief.query,
        Brief.data_source,
        Brief.voice_profile_id,
        Brief.created_at,
        Brief.updated_at,
        func.coalesce(
            func.jsonb_array_length(
                case((func.jsonb_typeof(sections) == "array", sections))
            ),
            0,
        ).label("section_count"),
        func.coalesce(Brief.content["sourceCount"].as_integer(), 0).label(
            "source_count"
        ),
    )


async def _owners_by_id(
    session: AsyncSession, user_ids: set[uuid.UUID]
) -> dict[uuid.UUID, User]:
    """The listed briefs' owners, in one query."""
    if not user_ids:
        return {}
    rows = await session.execute(select(User).where(User.id.in_(user_ids)))
    # unique(): User eager-loads collections (oauth accounts), which
    # SQLAlchemy requires be de-duplicated before iterating.
    return {u.id: u for u in rows.scalars().unique().all()}


def _to_list_item(
    row: Row,
    owner_name: str | None,
    share_count: int,
    owner_email: str | None = None,
) -> BriefListItem:
    """Compact card model for list views, from a ``_list_columns()`` row."""
    return BriefListItem(
        id=row.id,
        title=row.title,
        query=row.query,
        data_source=row.data_source,
        voice_profile_id=row.voice_profile_id,
        section_count=row.section_count,
        source_count=row.source_count,
        owner_name=owner_name,
        owner_email=owner_email,
        share_count=share_count,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# ---------------------------------------------------------------------------
# Briefs
# ---------------------------------------------------------------------------


@router.post("/briefs/", response_model=BriefRead, tags=["briefs"])
async def create_brief(
    body: BriefCreate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Save a new brief; its citations are computed and stored here."""
    data_source = await run_in_threadpool(validate_data_source, body.data_source)
    validate_saved_source_filters(
        body.content.get(SOURCE_FILTERS_KEY), None, data_source
    )
    validate_saved_search_settings(body.content.get(SEARCH_SETTINGS_KEY))
    brief = Brief(
        user_id=user.id,
        title=body.title,
        query=body.query,
        data_source=data_source,
        voice_profile_id=body.voice_profile_id,
        content=new_brief_content(body.content, body.convert),
    )
    session.add(brief)
    await session.flush()
    await store_brief_content(
        session,
        brief,
        brief.content,
        user,
        VersionChange(kind=KIND_CREATED),
        created=True,
    )
    return await _to_brief_read(session, brief, can_edit=True)


@router.post(
    "/briefs/search-settings/describe",
    response_model=BriefSearchSettingsDescription,
    tags=["briefs"],
)
@limiter.limit(_RL_DEFAULT)
async def describe_search_settings(
    body: BriefSearchSettingsDescribe,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
) -> BriefSearchSettingsDescription:
    """The settings of a brief not saved yet that differ from the user's group
    defaults, in the words the brief page uses once it is saved."""
    data_source = await run_in_threadpool(validate_data_source, body.data_source)
    try:
        saved = parse_search_settings(body.search_settings)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    defaults = group_defaults(await user_effective_settings(session, user.id))
    await session.close()
    effective = effective_settings(saved, defaults)
    return BriefSearchSettingsDescription(
        labels=setting_labels(effective, defaults, data_source)
    )


@router.get("/briefs/", tags=["briefs"])
async def list_briefs(
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """List the current user's briefs (compact, newest first)."""
    result = await session.execute(
        select(*_list_columns())
        .where(Brief.user_id == user.id)
        .order_by(Brief.updated_at.desc())
    )
    briefs = result.all()
    counts = await session.execute(
        select(BriefShare.brief_id, func.count(BriefShare.id))
        .where(BriefShare.brief_id.in_([b.id for b in briefs]))
        .group_by(BriefShare.brief_id)
    )
    count_map: dict[uuid.UUID, int] = {row[0]: row[1] for row in counts.all()}
    return [_to_list_item(b, None, count_map.get(b.id, 0)) for b in briefs]


@router.get("/briefs/shared", tags=["briefs"])
async def list_shared_briefs(
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """List briefs shared with the current user (directly or via a group)."""
    group_ids = await user_group_ids(session, user.id)
    result = await session.execute(
        select(*_list_columns())
        .join(BriefShare, BriefShare.brief_id == Brief.id)
        .where(shared_with(BriefShare, user.id, group_ids), Brief.user_id != user.id)
        .order_by(Brief.updated_at.desc())
        .distinct()
    )
    briefs = result.all()
    owners = await _owners_by_id(session, {b.user_id for b in briefs})
    items = []
    for brief in briefs:
        owner = owners.get(brief.user_id)
        items.append(_to_list_item(brief, owner_name(owner) if owner else None, 0))
    return items


@router.get("/briefs/all", tags=["briefs"])
async def list_all_briefs(
    user: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Every brief in the system, newest first, with its owner (admin only)."""
    result = await session.execute(
        select(*_list_columns()).order_by(Brief.updated_at.desc())
    )
    briefs = result.all()
    owners = await _owners_by_id(session, {b.user_id for b in briefs})
    counts = await session.execute(
        select(BriefShare.brief_id, func.count(BriefShare.id))
        .where(BriefShare.brief_id.in_([b.id for b in briefs]))
        .group_by(BriefShare.brief_id)
    )
    count_map: dict[uuid.UUID, int] = {row[0]: row[1] for row in counts.all()}
    items = []
    for brief in briefs:
        owner = owners.get(brief.user_id)
        items.append(
            _to_list_item(
                brief,
                owner_name(owner) if owner else None,
                count_map.get(brief.id, 0),
                owner.email if owner else None,
            )
        )
    return items


@router.get("/briefs/share-targets", tags=["briefs"])
async def search_share_targets(
    q: str,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Suggest people and groups matching ``q`` for the share dialog.

    Matching is on email, first/last name and group name. Requires at least
    two characters and returns a short list, so the dialog helps someone who
    already knows who they are looking for rather than listing the directory.
    """
    term = (q or "").strip()
    if len(term) < MIN_SHARE_QUERY_CHARS:
        return {"users": [], "groups": []}
    like = f"%{term.lower()}%"

    user_rows = await session.execute(
        select(User)
        .where(
            User.id != user.id,
            or_(
                func.lower(User.email).like(like),
                func.lower(func.coalesce(User.first_name, "")).like(like),
                func.lower(func.coalesce(User.last_name, "")).like(like),
            ),
        )
        .order_by(User.email)
        .limit(SHARE_SUGGESTION_LIMIT)
    )
    group_rows = await session.execute(
        select(UserGroup)
        .where(func.lower(UserGroup.name).like(like))
        .order_by(UserGroup.name)
        .limit(SHARE_SUGGESTION_LIMIT)
    )
    return {
        "users": [
            {"email": u.email, "name": u.full_name or u.email}
            # unique(): User eager-loads collections (oauth accounts), which
            # SQLAlchemy requires be de-duplicated before iterating.
            for u in user_rows.scalars().unique().all()
        ],
        "groups": [{"name": g.name} for g in group_rows.scalars().all()],
    }


@router.get("/briefs/{brief_id}", response_model=BriefRead, tags=["briefs"])
async def get_brief(
    brief_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Load a single brief the user owns or can view (admins: any, read-only)."""
    brief, can_edit = await _get_viewable_brief(session, brief_id, user)
    await _audit_admin_access(session, request, brief, user, EVENT_BRIEF_ADMIN_VIEWED)
    return await _to_brief_read(session, brief, can_edit)


@router.get(
    "/briefs/{brief_id}/fact-check", response_model=BriefFactCheckRead, tags=["briefs"]
)
@limiter.limit(_RL_DEFAULT)
async def get_brief_fact_check(
    brief_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
) -> BriefFactCheckRead:
    """The Fact Checker of a brief the user can view: the newest completed
    citation check while it still covers part of the brief, the version it
    judged against the brief's current one, the sections changed since, and
    every judged passage to highlight with its verdict."""
    brief, _can_edit = await _get_viewable_brief(session, brief_id, user)
    try:
        answer = await fact_check(session, brief)
    except bc.BriefCitationError as exc:
        raise citation_http_error(exc)
    check = answer["check"]
    check_read = None
    if check is not None:
        check_read = BriefCitationCheckRead.model_validate(check).model_copy(
            update={"brief_changed": brief_changed(check, answer["current_version"])}
        )
    active = await brief_check_runs.active_run(session, brief.id) if _can_edit else None
    return BriefFactCheckRead(
        active_run=brief_check_runs.progress(active) if active else None,
        start_disabled_reason=brief_check_runs.start_disabled_reason(
            brief, _can_edit, answer
        ),
        check=check_read,
        brief_version=answer["brief_version"],
        current_version=answer["current_version"],
        note=answer["note"],
        changed_sections=[
            BriefFactCheckSection(**section) for section in answer["changed_sections"]
        ],
        legend=[BriefFactCheckLegendItem(**item) for item in answer["legend"]],
        marks=[BriefFactCheckMark(**mark) for mark in answer["marks"]],
    )


@router.post(
    "/briefs/{brief_id}/fact-check/runs",
    response_model=BriefCheckRun,
    dependencies=[Depends(require_ai_allowance)],
    tags=["briefs"],
)
@limiter.limit(_RL_AI)
async def start_fact_check(
    brief_id: uuid.UUID,
    body: BriefCheckStart,
    request: Request,
    background_tasks: BackgroundTasks,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    brief = await _get_owned_brief(session, brief_id, user)
    try:
        check = await brief_check_runs.start(
            session, brief, user, body.model_combo, background_tasks, from_document=True
        )
    except bc.BriefCitationError as exc:
        raise citation_http_error(exc)
    return brief_check_runs.progress(check)


async def _owned_run(session, brief_id, check_id, user):
    result = await session.execute(
        select(BriefCitationCheck)
        .join(Brief)
        .where(
            BriefCitationCheck.id == check_id,
            Brief.id == brief_id,
            Brief.user_id == user.id,
        )
    )
    check = result.scalars().first()
    if not check:
        raise HTTPException(404, "Fact check not found")
    return check


@router.get(
    "/briefs/{brief_id}/fact-check/runs/{check_id}",
    response_model=BriefCheckRun,
    tags=["briefs"],
)
@limiter.limit(_RL_DEFAULT)
async def get_fact_check_progress(
    brief_id: uuid.UUID,
    check_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    return brief_check_runs.progress(
        await _owned_run(session, brief_id, check_id, user)
    )


@router.post(
    "/briefs/{brief_id}/fact-check/runs/{check_id}/stop",
    response_model=BriefCheckRun,
    tags=["briefs"],
)
@limiter.limit(_RL_DEFAULT)
async def stop_fact_check(
    brief_id: uuid.UUID,
    check_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    check = await _owned_run(session, brief_id, check_id, user)
    return brief_check_runs.progress(await brief_check_runs.stop(session, check))


@router.get(
    "/briefs/{brief_id}/fact-check/{check_id}/passages/{passage_id}",
    response_model=BriefFactCheckEvidenceRead,
    tags=["briefs"],
)
@limiter.limit(_RL_DEFAULT)
async def get_brief_fact_check_evidence(
    brief_id: uuid.UUID,
    check_id: uuid.UUID,
    passage_id: int,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
) -> BriefFactCheckEvidenceRead:
    """The evidence behind one highlighted passage: the excerpts the judge
    read, with the parts it quoted marked. Loaded when the passage's card
    opens, since the excerpts are long and most are never looked at."""
    brief, _can_edit = await _get_viewable_brief(session, brief_id, user)
    answer = await fact_check_evidence(session, brief, check_id, passage_id)
    if answer is None:
        raise HTTPException(
            status_code=404, detail="No such passage in a completed check of this brief"
        )
    return BriefFactCheckEvidenceRead(
        passage_id=answer["passage_id"],
        verdict=answer["verdict"],
        verdict_label=answer["verdict_label"],
        evidence=[BriefFactCheckEvidence(**block) for block in answer["evidence"]],
    )


@router.post("/briefs/{brief_id}/copy", response_model=BriefRead, tags=["briefs"])
async def copy_brief(
    brief_id: uuid.UUID,
    request: Request,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Copy a brief the user can open into a new one they own.

    That is their own brief, one shared with them (directly or through a
    group), or, for administrators, any brief. The copy starts private: shares
    and comments stay with the original, and it gets its own activity record.
    Its voices come with it: one the user cannot use is replaced by their own.
    """
    source, _ = await _get_viewable_brief(session, brief_id, user)
    try:
        bc.require_current_format(source.content or {})
    except bc.BriefCitationError as exc:
        raise citation_http_error(exc)
    title = f"{source.title}{_COPY_SUFFIX}"[:_TITLE_MAX]
    voices = await voices_for_owner(session, user, _voices_of(source))
    content = relink_brief_content(source.content or {}, voices)
    content.pop("activityId", None)
    content["title"] = title
    brief = Brief(
        user_id=user.id,
        title=title,
        query=source.query,
        data_source=source.data_source,
        voice_profile_id=relinked(source.voice_profile_id, voices),
        content=content,
    )
    session.add(brief)
    await session.flush()
    await store_brief_content(
        session,
        brief,
        content,
        user,
        VersionChange(kind=KIND_COPIED, detail=source.title),
        created=True,
    )
    await _audit_admin_access(session, request, source, user, EVENT_BRIEF_ADMIN_COPIED)
    return await _to_brief_read(session, brief, can_edit=True)


@router.put("/briefs/{brief_id}", response_model=BriefRead, tags=["briefs"])
async def update_brief(
    brief_id: uuid.UUID,
    body: BriefUpdate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Update a brief (owner only).

    ``content`` carries the structure and settings only; the API keeps every
    citation fact from the stored row and renumbers (see
    ``brief_citations.apply_structure``).
    """
    brief = await _get_owned_brief(session, brief_id, user)
    if body.title is not None:
        brief.title = body.title
    if body.query is not None:
        brief.query = body.query
    if body.voice_profile_id is not None:
        brief.voice_profile_id = body.voice_profile_id
    content = copy.deepcopy(brief.content or {})
    if body.content is not None and not body.content.get(SOURCE_FILTERS_KEY):
        # "No sources" on a brief that never had any changes nothing; don't
        # record it as a setting change.
        if SOURCE_FILTERS_KEY not in content:
            body.content.pop(SOURCE_FILTERS_KEY, None)
    if body.content is not None and SOURCE_FILTERS_KEY in body.content:
        validate_saved_source_filters(
            body.content[SOURCE_FILTERS_KEY],
            content.get(SOURCE_FILTERS_KEY),
            brief.data_source or "",
        )
    if body.content is not None and SEARCH_SETTINGS_KEY in body.content:
        validate_saved_search_settings(body.content[SEARCH_SETTINGS_KEY])
    if body.content is not None:
        try:
            content = bc.apply_structure(content, body.content)
        except bc.BriefCitationError as exc:
            raise citation_http_error(exc)
    await store_brief_content(session, brief, content, user)
    # A voice added to an already-shared brief reaches its readers too.
    readers = await item_share_targets(
        session, BriefShare, BriefShare.brief_id, brief.id
    )
    await _share_brief_voices(session, brief, user, readers)
    return await _to_brief_read(session, brief, can_edit=True)


@router.delete("/briefs/{brief_id}", status_code=204, tags=["briefs"])
async def delete_brief(
    brief_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Delete a brief (owner only)."""
    brief = await _get_owned_brief(session, brief_id, user)
    await session.delete(brief)
    await session.commit()


# ---------------------------------------------------------------------------
# Shares
# ---------------------------------------------------------------------------


async def _share_brief_voices(
    session: AsyncSession, brief: Brief, owner: User, targets: list[ShareTarget]
) -> None:
    """Share the voices a brief uses, that its owner owns, with ``targets``."""
    await share_owned_voices(session, owner, _voices_of(brief), targets)
    await session.commit()


def _voices_of(brief: Brief) -> set[uuid.UUID]:
    """Every voice & tone profile a brief names, for itself or a section."""
    named = brief_voice_ids(brief.content or {})
    if brief.voice_profile_id:
        named.add(brief.voice_profile_id)
    return named


@router.post("/briefs/{brief_id}/shares", response_model=BriefRead, tags=["briefs"])
async def add_brief_share(
    brief_id: uuid.UUID,
    body: BriefShareCreate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Grant viewer access to a user (by email) or group (by name).

    The voices the brief uses that its owner owns are shared with them too.
    """
    brief = await _get_owned_brief(session, brief_id, user)
    target = await add_share(
        session, BriefShare, BriefShare.brief_id, brief.id, user, body.target, "brief"
    )
    await _share_brief_voices(session, brief, user, [target])
    await session.refresh(brief)
    return await _to_brief_read(session, brief, can_edit=True)


@router.delete("/briefs/{brief_id}/shares/{share_id}", status_code=204, tags=["briefs"])
async def remove_brief_share(
    brief_id: uuid.UUID,
    share_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Revoke a share (owner only)."""
    brief = await _get_owned_brief(session, brief_id, user)
    await remove_share(session, BriefShare, BriefShare.brief_id, brief.id, share_id)


# ---------------------------------------------------------------------------
# Comments
# ---------------------------------------------------------------------------

_COMMENT_NOT_FOUND = "Comment not found"


def _comment_author_name(author: User | None) -> str:
    """Display name for a comment's author, falling back to their email."""
    if not author:
        return "Unknown"
    full = " ".join(p for p in [author.first_name, author.last_name] if p).strip()
    return full or author.email


async def _to_comment_read(
    session: AsyncSession, comment: BriefComment, user: User
) -> BriefCommentRead:
    """Serialise a comment, resolving its author for display."""
    author = await session.get(User, comment.user_id)
    return BriefCommentRead(
        id=comment.id,
        brief_id=comment.brief_id,
        parent_id=comment.parent_id,
        section_id=comment.section_id,
        quote=comment.quote,
        quote_prefix=comment.quote_prefix,
        quote_suffix=comment.quote_suffix,
        body=comment.body,
        resolved=comment.resolved,
        author_name=_comment_author_name(author),
        author_email=author.email if author else "",
        is_mine=comment.user_id == user.id,
        created_at=comment.created_at,
        updated_at=comment.updated_at,
    )


@router.get(
    "/briefs/{brief_id}/comments",
    response_model=list[BriefCommentRead],
    tags=["brief-comments"],
)
async def list_brief_comments(
    brief_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Every comment on a brief, oldest first, for anyone who can view it."""
    await _get_viewable_brief(session, brief_id, user)
    result = await session.execute(
        select(BriefComment)
        .where(BriefComment.brief_id == brief_id)
        .order_by(BriefComment.created_at)
    )
    return [await _to_comment_read(session, c, user) for c in result.scalars().all()]


@router.post(
    "/briefs/{brief_id}/comments",
    response_model=BriefCommentRead,
    status_code=201,
    tags=["brief-comments"],
)
async def create_brief_comment(
    brief_id: uuid.UUID,
    body: BriefCommentCreate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Add a comment, or a reply when ``parent_id`` is given.

    Anyone who can view the brief can comment — that is the point of sharing a
    brief for review.
    """
    await _get_viewable_brief(session, brief_id, user)
    if body.parent_id:
        parent = await session.get(BriefComment, body.parent_id)
        # A reply must belong to the same brief, and threads stay one deep so
        # the rail never becomes a tree.
        if not parent or parent.brief_id != brief_id or parent.parent_id:
            raise HTTPException(status_code=404, detail=_COMMENT_NOT_FOUND)
    comment = BriefComment(
        brief_id=brief_id,
        user_id=user.id,
        parent_id=body.parent_id,
        section_id=body.section_id,
        quote=body.quote,
        quote_prefix=body.quote_prefix,
        quote_suffix=body.quote_suffix,
        body=body.body,
    )
    session.add(comment)
    await session.commit()
    await session.refresh(comment)
    return await _to_comment_read(session, comment, user)


@router.patch(
    "/briefs/{brief_id}/comments/{comment_id}",
    response_model=BriefCommentRead,
    tags=["brief-comments"],
)
async def update_brief_comment(
    brief_id: uuid.UUID,
    comment_id: uuid.UUID,
    body: BriefCommentUpdate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Edit a comment's text (author only) or resolve it (author or brief owner)."""
    brief, is_owner = await _get_viewable_brief(session, brief_id, user)
    comment = await session.get(BriefComment, comment_id)
    if not comment or comment.brief_id != brief_id:
        raise HTTPException(status_code=404, detail=_COMMENT_NOT_FOUND)
    if body.body is not None:
        # Only the person who wrote it may change what it says.
        if comment.user_id != user.id:
            raise HTTPException(status_code=403, detail="Not your comment")
        comment.body = body.body
    if body.resolved is not None:
        # Resolving is a review action: the thread's author or the brief owner.
        if comment.user_id != user.id and not is_owner:
            raise HTTPException(status_code=403, detail="Cannot resolve this comment")
        comment.resolved = body.resolved
        comment.resolved_by_id = user.id if body.resolved else None
        comment.resolved_at = datetime.now(timezone.utc) if body.resolved else None
    await session.commit()
    await session.refresh(comment)
    return await _to_comment_read(session, comment, user)


@router.delete(
    "/briefs/{brief_id}/comments/{comment_id}",
    status_code=204,
    tags=["brief-comments"],
)
async def delete_brief_comment(
    brief_id: uuid.UUID,
    comment_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Delete a comment (its author, or the brief owner clearing a thread)."""
    brief, is_owner = await _get_viewable_brief(session, brief_id, user)
    comment = await session.get(BriefComment, comment_id)
    if not comment or comment.brief_id != brief_id:
        raise HTTPException(status_code=404, detail=_COMMENT_NOT_FOUND)
    if comment.user_id != user.id and not is_owner:
        raise HTTPException(status_code=403, detail="Not your comment")
    await session.delete(comment)
    await session.commit()
