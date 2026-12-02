"""Brief library routes — templates and voice & tone profiles.

Both are owned by the user who created them and can be shared with a user
(by email) or a group (by name). Sharing is use-only: recipients can start a
brief from a shared template or write with a shared voice, and can make their
own copy, but only the owner can edit, delete or share the original. Owner
edits reach recipients, since a share points at the item rather than a copy.

Sharing a template also shares the voice & tone profiles it uses that its
owner owns, with the same people and groups, so a team receives the template
whole; a voice added to a shared template later is shared the same way.
Voices someone else owns cannot be passed on. Stopping a template share
leaves its voices shared, since they may be shared for their own sake.
"""

import copy
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import column, func, select
from sqlalchemy.dialects.postgresql import JSONB, aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from ui.backend.auth.audit import write_audit_event
from ui.backend.auth.db import get_async_session
from ui.backend.auth.models import (
    BriefTemplate,
    BriefTemplateShare,
    User,
    VoiceProfile,
    VoiceProfileShare,
)
from ui.backend.auth.schemas import (
    BriefShareCreate,
    BriefShareTarget,
    BriefTemplateAdminItem,
    BriefTemplateCreate,
    BriefTemplateHeading,
    BriefTemplateRead,
    BriefTemplateUpdate,
    EvaluationTemplateRead,
    VoiceProfileAdminItem,
    VoiceProfileCreate,
    VoiceProfileRead,
    VoiceProfileUpdate,
)
from ui.backend.auth.users import current_active_user, current_superuser
from ui.backend.services.brief_library_admin import all_templates, all_voice_profiles
from ui.backend.services.brief_sharing import (
    ShareTarget,
    add_share,
    ensure_share,
    item_share_targets,
    list_accessible,
    load_accessible,
    owner_names,
    remove_share,
    share_counts,
    share_targets,
)
from ui.backend.utils.app_limits import get_rate_limits, limiter

logger = logging.getLogger(__name__)

router = APIRouter()

_RL_SEARCH, _RL_DEFAULT, _RL_AI = get_rate_limits()

# Written to the audit log when an administrator copies a template or a voice
# profile they neither own nor were given.
EVENT_TEMPLATE_ADMIN_COPIED = "brief_template_admin_copied"
EVENT_VOICE_ADMIN_COPIED = "voice_profile_admin_copied"

_TEMPLATE_NOT_FOUND = "Template not found"
_PROFILE_NOT_FOUND = "Voice profile not found"
_UNKNOWN_VOICE = "Unknown voice & tone profile"
_COPY_PREFIX = "Copy of "
_NAME_MAX = 255

# Template fields that may be sent as null to clear them.
_CLEARABLE_TEMPLATE_FIELDS = ("prompt", "voice_profile_id", "target_words")


def _copy_name(name: str) -> str:
    """Name for a copy, kept within the column length."""
    return f"{_COPY_PREFIX}{name}"[:_NAME_MAX]


# ---------------------------------------------------------------------------
# Access helpers
# ---------------------------------------------------------------------------


async def _usable_template(
    session: AsyncSession, template_id: uuid.UUID, user: User
) -> tuple[BriefTemplate, bool]:
    """A template the user owns or that is shared with them, or 404."""
    template, can_edit = await load_accessible(
        session,
        BriefTemplate,
        BriefTemplateShare,
        BriefTemplateShare.template_id,
        template_id,
        user,
    )
    if template is None:
        raise HTTPException(status_code=404, detail=_TEMPLATE_NOT_FOUND)
    return template, can_edit


async def _owned_template(
    session: AsyncSession, template_id: uuid.UUID, user: User
) -> BriefTemplate:
    """A template the user owns, or 404 (also for one merely shared with them)."""
    template, can_edit = await _usable_template(session, template_id, user)
    if not can_edit:
        raise HTTPException(status_code=404, detail=_TEMPLATE_NOT_FOUND)
    return template


async def _usable_profile(
    session: AsyncSession, profile_id: uuid.UUID, user: User
) -> tuple[VoiceProfile, bool]:
    """A voice profile the user owns or that is shared with them, or 404."""
    profile, can_edit = await load_accessible(
        session,
        VoiceProfile,
        VoiceProfileShare,
        VoiceProfileShare.voice_profile_id,
        profile_id,
        user,
    )
    if profile is None:
        raise HTTPException(status_code=404, detail=_PROFILE_NOT_FOUND)
    return profile, can_edit


async def _owned_profile(
    session: AsyncSession, profile_id: uuid.UUID, user: User
) -> VoiceProfile:
    """A voice profile the user owns, or 404 (also for one shared with them)."""
    profile, can_edit = await _usable_profile(session, profile_id, user)
    if not can_edit:
        raise HTTPException(status_code=404, detail=_PROFILE_NOT_FOUND)
    return profile


async def _copy_source(
    session: AsyncSession,
    user: User,
    model: Any,
    share_cls: Any,
    item_col: Any,
    item_id: uuid.UUID,
    not_found: str,
) -> tuple[Any, bool]:
    """The item a copy is made from, and whether an administrator reached it
    without owning it or being given it.

    Anyone may copy what they own or were given. An administrator may copy
    any template or voice profile (the "All Templates" and "All Voice & Tone"
    lists); such a copy is recorded in the audit log. Editing, sharing and
    deleting stay with the owner.
    """
    item, _ = await load_accessible(session, model, share_cls, item_col, item_id, user)
    if item is not None:
        return item, False
    item = await session.get(model, item_id) if user.is_superuser else None
    if item is None:
        raise HTTPException(status_code=404, detail=not_found)
    return item, True


async def _own_copies_of_voices(
    session: AsyncSession, user: User, voice_ids: set[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID | None]:
    """A copy, owned by ``user``, of each named voice they cannot use.

    A template an administrator copies may name its owner's voices, which the
    administrator was never given. Copying those voices too keeps the copied
    template usable. A voice that no longer exists maps to None.
    """
    copies: dict[uuid.UUID, uuid.UUID | None] = {}
    for voice_id in voice_ids:
        usable, _ = await load_accessible(
            session,
            VoiceProfile,
            VoiceProfileShare,
            VoiceProfileShare.voice_profile_id,
            voice_id,
            user,
        )
        if usable is not None:
            continue
        original = await session.get(VoiceProfile, voice_id)
        if original is None:
            copies[voice_id] = None
            continue
        mine = VoiceProfile(
            id=uuid.uuid4(),
            user_id=user.id,
            name=_copy_name(original.name),
            description=original.description,
            instructions=original.instructions,
        )
        session.add(mine)
        copies[voice_id] = mine.id
    # The copied template points at these rows, so they must exist first.
    await session.flush()
    return copies


def _with_copied_voices(
    headings: list[dict[str, Any]],
    template_voice: uuid.UUID | None,
    copies: dict[uuid.UUID, uuid.UUID | None],
) -> tuple[list[dict[str, Any]], uuid.UUID | None]:
    """``headings`` and the template's voice, naming each copied voice in
    place of its original. ``headings`` is changed in place."""
    for heading in headings:
        named = heading.get("voice_profile_id")
        if named and uuid.UUID(str(named)) in copies:
            copied = copies[uuid.UUID(str(named))]
            heading["voice_profile_id"] = str(copied) if copied else None
    if template_voice in copies:
        template_voice = copies[template_voice]
    return headings, template_voice


async def _audit_admin_copy(
    request: Request, user: User, event: str, id_key: str, source: Any
) -> None:
    """Record an administrator copying an item they neither own nor were given."""
    await write_audit_event(
        event,
        user_id=user.id,
        user_email=user.email,
        ip_address=request.client.host if request.client else None,
        details={
            id_key: str(source.id),
            "owner_id": str(source.user_id),
            "name": source.name,
        },
    )


def _voice_ids(
    headings: list[dict[str, Any]], template_voice: uuid.UUID | None
) -> set[uuid.UUID]:
    """Every voice profile a template names, at template or heading level.

    ``headings`` is the stored JSON form, where ids are strings.
    """
    ids = {template_voice} if template_voice else set()
    ids.update(
        uuid.UUID(str(h["voice_profile_id"]))
        for h in headings
        if h.get("voice_profile_id")
    )
    return ids


def _headings_json(headings: list[BriefTemplateHeading]) -> list[dict[str, Any]]:
    """Headings as stored in the JSONB column (ids as strings)."""
    return [h.model_dump(mode="json") for h in headings]


async def _require_usable_voices(
    session: AsyncSession, user: User, voice_ids: set[uuid.UUID]
) -> None:
    """400 unless the user can use every voice profile named.

    Only newly named voices are checked, so a template that already names a
    voice its editor cannot see (a copy of a shared template, or a voice that
    was later unshared) can still be edited.
    """
    for voice_id in voice_ids:
        profile, _ = await load_accessible(
            session,
            VoiceProfile,
            VoiceProfileShare,
            VoiceProfileShare.voice_profile_id,
            voice_id,
            user,
        )
        if profile is None:
            raise HTTPException(status_code=400, detail=_UNKNOWN_VOICE)


async def _share_template_voices(
    session: AsyncSession,
    template: BriefTemplate,
    owner: User,
    targets: list[ShareTarget],
) -> None:
    """Share the voices a template uses, that its owner owns, with ``targets``."""
    voice_ids = _voice_ids(template.headings, template.voice_profile_id)
    if not voice_ids or not targets:
        return
    owned = await session.execute(
        select(VoiceProfile.id).where(
            VoiceProfile.id.in_(voice_ids), VoiceProfile.user_id == owner.id
        )
    )
    for voice_id in owned.scalars().all():
        for target in targets:
            await ensure_share(
                session,
                VoiceProfileShare,
                VoiceProfileShare.voice_profile_id,
                voice_id,
                target,
            )
    await session.commit()


# ---------------------------------------------------------------------------
# Read models
# ---------------------------------------------------------------------------


def _template_read(
    template: BriefTemplate, can_edit: bool, owner: str | None, share_count: int
) -> BriefTemplateRead:
    return BriefTemplateRead(
        id=template.id,
        name=template.name,
        description=template.description,
        headings=[BriefTemplateHeading.model_validate(h) for h in template.headings],
        with_text=template.with_text,
        prompt=template.prompt,
        voice_profile_id=template.voice_profile_id,
        target_words=template.target_words,
        use_count=template.use_count or 0,
        owner_name=None if can_edit else owner,
        can_edit=can_edit,
        share_count=share_count if can_edit else 0,
        created_at=template.created_at,
        updated_at=template.updated_at,
    )


def _profile_read(
    profile: VoiceProfile, can_edit: bool, owner: str | None, share_count: int
) -> VoiceProfileRead:
    return VoiceProfileRead(
        id=profile.id,
        name=profile.name,
        description=profile.description,
        instructions=profile.instructions,
        owner_name=None if can_edit else owner,
        can_edit=can_edit,
        share_count=share_count if can_edit else 0,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


async def _names_and_counts(
    session: AsyncSession,
    rows: list[tuple[Any, bool]],
    share_cls: Any,
    item_col: Any,
) -> tuple[dict[uuid.UUID, str], dict[uuid.UUID, int]]:
    """Owner names for shared rows and share counts for owned rows."""
    names = await owner_names(session, (item.user_id for item, own in rows if not own))
    counts = await share_counts(
        session, share_cls, item_col, (item.id for item, own in rows if own)
    )
    return names, counts


# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------


@router.post(
    "/brief-templates/", response_model=BriefTemplateRead, tags=["brief-templates"]
)
async def create_template(
    body: BriefTemplateCreate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Create a brief template."""
    headings = _headings_json(body.headings)
    await _require_usable_voices(
        session, user, _voice_ids(headings, body.voice_profile_id)
    )
    template = BriefTemplate(
        user_id=user.id,
        name=body.name,
        description=body.description,
        headings=headings,
        with_text=body.with_text,
        prompt=body.prompt,
        voice_profile_id=body.voice_profile_id,
        target_words=body.target_words,
    )
    session.add(template)
    await session.commit()
    await session.refresh(template)
    return _template_read(template, True, None, 0)


@router.get("/brief-templates/", tags=["brief-templates"])
async def list_templates(
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The user's own templates, then templates shared with them."""
    rows = await list_accessible(
        session,
        BriefTemplate,
        BriefTemplateShare,
        BriefTemplateShare.template_id,
        user,
        BriefTemplate.updated_at.desc(),
    )
    names, counts = await _names_and_counts(
        session, rows, BriefTemplateShare, BriefTemplateShare.template_id
    )
    return [
        _template_read(t, own, names.get(t.user_id), counts.get(t.id, 0))
        for t, own in rows
    ]


@router.get(
    "/brief-templates/all",
    response_model=list[BriefTemplateAdminItem],
    tags=["brief-templates"],
)
@limiter.limit(_RL_DEFAULT)
async def list_all_templates(
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Every user's templates with their owners, for administrators."""
    return await all_templates(session)


@router.put(
    "/brief-templates/{template_id}",
    response_model=BriefTemplateRead,
    tags=["brief-templates"],
)
async def update_template(
    template_id: uuid.UUID,
    body: BriefTemplateUpdate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Update a template (owner only)."""
    template = await _owned_template(session, template_id, user)
    return await _save_template(session, template, body, user)


async def _save_template(session, template, body, user):
    sent = body.model_fields_set
    headings = _headings_json(body.headings) if body.headings is not None else None
    new_voice = body.voice_profile_id if "voice_profile_id" in sent else None
    named = _voice_ids(headings or [], new_voice)
    already = _voice_ids(template.headings, template.voice_profile_id)
    await _require_usable_voices(session, user, named - already)
    if body.name is not None:
        template.name = body.name
    if "description" in sent:
        template.description = body.description
    if headings is not None:
        template.headings = headings
    if body.with_text is not None:
        template.with_text = body.with_text
    for field in _CLEARABLE_TEMPLATE_FIELDS:
        if field in sent:
            setattr(template, field, getattr(body, field))
    await session.commit()
    await session.refresh(template)
    # A voice added to an already-shared template reaches its recipients too.
    recipients = await item_share_targets(
        session, BriefTemplateShare, BriefTemplateShare.template_id, template.id
    )
    await _share_template_voices(session, template, user, recipients)
    counts = await share_counts(
        session, BriefTemplateShare, BriefTemplateShare.template_id, [template.id]
    )
    return _template_read(template, True, None, counts.get(template.id, 0))


@router.get("/testing/brief-templates", response_model=list[EvaluationTemplateRead])
async def evaluation_templates(
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    from ui.backend.services.brief_outline_numbers import outline_numbers

    entries = (
        func.jsonb_array_elements(BriefTemplate.headings)
        .table_valued(column("value", JSONB), with_ordinality="position")
        .render_derived()
    )
    entry = func.jsonb_build_array(
        entries.c.value["title"].astext, entries.c.value["sub"].as_boolean()
    )
    sections = (
        select(
            func.jsonb_agg(aggregate_order_by(entry, entries.c.position), type_=JSONB)
        )
        .select_from(entries)
        .correlate(BriefTemplate)
        .scalar_subquery()
    )
    rows = (
        await session.execute(
            select(
                BriefTemplate.id,
                BriefTemplate.name,
                BriefTemplate.description,
                BriefTemplate.user_id,
                sections.label("sections"),
            ).order_by(BriefTemplate.name, BriefTemplate.id)
        )
    ).all()
    names = await owner_names(session, (t.user_id for t in rows))
    return [
        EvaluationTemplateRead(
            id=t.id,
            name=t.name,
            description=t.description,
            section_count=len(t.sections),
            sections=[title for title, _ in t.sections],
            heading_numbers=outline_numbers(sub for _, sub in t.sections),
            owner_name=names.get(t.user_id),
            can_delete=t.user_id == admin.id,
        )
        for t in rows
    ]


async def _evaluation_template_owner(session, template_id):
    template = await session.get(BriefTemplate, template_id)
    if template is None:
        raise HTTPException(404, _TEMPLATE_NOT_FOUND)
    return template, await session.get(User, template.user_id)


@router.get("/testing/brief-templates/{template_id}", response_model=BriefTemplateRead)
async def evaluation_template(
    template_id: uuid.UUID,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    template, _ = await _evaluation_template_owner(session, template_id)
    return _template_read(template, True, None, 0)


@router.get(
    "/testing/brief-templates/{template_id}/voices",
    response_model=list[VoiceProfileRead],
)
async def evaluation_template_voices(
    template_id: uuid.UUID,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    template, owner = await _evaluation_template_owner(session, template_id)
    profiles = await list_voice_profiles(owner, session)
    missing = _voice_ids(template.headings, template.voice_profile_id) - {
        p.id for p in profiles
    }
    if missing:
        existing = await session.scalars(
            select(VoiceProfile).where(VoiceProfile.id.in_(missing))
        )
        profiles.extend(_profile_read(p, False, None, 0) for p in existing)
    return profiles


@router.put("/testing/brief-templates/{template_id}", response_model=BriefTemplateRead)
async def edit_evaluation_template(
    template_id: uuid.UUID,
    body: BriefTemplateUpdate,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    template, owner = await _evaluation_template_owner(session, template_id)
    return await _save_template(session, template, body, owner)


@router.post(
    "/brief-templates/{template_id}/use",
    response_model=BriefTemplateRead,
    tags=["brief-templates"],
)
async def use_template(
    template_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Record one use of a template the user owns or was given, and return it."""
    template, can_edit = await _usable_template(session, template_id, user)
    template.use_count = (template.use_count or 0) + 1
    await session.commit()
    await session.refresh(template)
    names = await owner_names(session, [] if can_edit else [template.user_id])
    return _template_read(template, can_edit, names.get(template.user_id), 0)


@router.post(
    "/brief-templates/{template_id}/copy",
    response_model=BriefTemplateRead,
    tags=["brief-templates"],
)
async def copy_template(
    request: Request,
    template_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Copy a template into a new one the user owns.

    Anyone may copy a template they own or were given. An administrator may
    copy any template; the voices it names that they cannot use are copied
    with it, and the copy is recorded in the audit log.
    """
    source, as_admin = await _copy_source(
        session,
        user,
        BriefTemplate,
        BriefTemplateShare,
        BriefTemplateShare.template_id,
        template_id,
        _TEMPLATE_NOT_FOUND,
    )
    headings = copy.deepcopy(source.headings)
    voice_id = source.voice_profile_id
    if as_admin:
        copies = await _own_copies_of_voices(
            session, user, _voice_ids(headings, voice_id)
        )
        headings, voice_id = _with_copied_voices(headings, voice_id, copies)
    template = BriefTemplate(
        user_id=user.id,
        name=_copy_name(source.name),
        description=source.description,
        headings=headings,
        with_text=source.with_text,
        prompt=source.prompt,
        voice_profile_id=voice_id,
        target_words=source.target_words,
    )
    session.add(template)
    await session.commit()
    await session.refresh(template)
    if as_admin:
        await _audit_admin_copy(
            request, user, EVENT_TEMPLATE_ADMIN_COPIED, "template_id", source
        )
    return _template_read(template, True, None, 0)


@router.delete(
    "/brief-templates/{template_id}", status_code=204, tags=["brief-templates"]
)
async def delete_template(
    template_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Delete a template (owner only). Its shares go with it."""
    template = await _owned_template(session, template_id, user)
    await session.delete(template)
    await session.commit()


@router.get(
    "/brief-templates/{template_id}/shares",
    response_model=list[BriefShareTarget],
    tags=["brief-templates"],
)
async def list_template_shares(
    template_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """People and groups a template is shared with (owner only)."""
    template = await _owned_template(session, template_id, user)
    return await share_targets(
        session, BriefTemplateShare, BriefTemplateShare.template_id, template.id
    )


@router.post(
    "/brief-templates/{template_id}/shares",
    response_model=list[BriefShareTarget],
    tags=["brief-templates"],
)
async def add_template_share(
    template_id: uuid.UUID,
    body: BriefShareCreate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Share a template with a user (by email) or group (by name); owner only.

    The voice & tone profiles the template uses that the owner owns are
    shared with the same user or group.
    """
    template = await _owned_template(session, template_id, user)
    target = await add_share(
        session,
        BriefTemplateShare,
        BriefTemplateShare.template_id,
        template.id,
        user,
        body.target,
        "template",
    )
    await _share_template_voices(session, template, user, [target])
    return await share_targets(
        session, BriefTemplateShare, BriefTemplateShare.template_id, template.id
    )


@router.delete(
    "/brief-templates/{template_id}/shares/{share_id}",
    status_code=204,
    tags=["brief-templates"],
)
async def remove_template_share(
    template_id: uuid.UUID,
    share_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Stop sharing a template with one user or group (owner only)."""
    template = await _owned_template(session, template_id, user)
    await remove_share(
        session,
        BriefTemplateShare,
        BriefTemplateShare.template_id,
        template.id,
        share_id,
    )


# ---------------------------------------------------------------------------
# Voice & tone profiles
# ---------------------------------------------------------------------------


@router.post(
    "/voice-profiles/", response_model=VoiceProfileRead, tags=["voice-profiles"]
)
async def create_voice_profile(
    body: VoiceProfileCreate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Create a voice & tone profile."""
    profile = VoiceProfile(
        user_id=user.id,
        name=body.name,
        description=body.description,
        instructions=body.instructions,
    )
    session.add(profile)
    await session.commit()
    await session.refresh(profile)
    return _profile_read(profile, True, None, 0)


@router.get("/voice-profiles/", tags=["voice-profiles"])
async def list_voice_profiles(
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """The user's own voice profiles, then profiles shared with them."""
    rows = await list_accessible(
        session,
        VoiceProfile,
        VoiceProfileShare,
        VoiceProfileShare.voice_profile_id,
        user,
        VoiceProfile.created_at.asc(),
    )
    names, counts = await _names_and_counts(
        session, rows, VoiceProfileShare, VoiceProfileShare.voice_profile_id
    )
    return [
        _profile_read(p, own, names.get(p.user_id), counts.get(p.id, 0))
        for p, own in rows
    ]


@router.get(
    "/voice-profiles/all",
    response_model=list[VoiceProfileAdminItem],
    tags=["voice-profiles"],
)
@limiter.limit(_RL_DEFAULT)
async def list_all_voice_profiles(
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Every user's voice & tone profiles with their owners, for administrators."""
    return await all_voice_profiles(session)


@router.put(
    "/voice-profiles/{profile_id}",
    response_model=VoiceProfileRead,
    tags=["voice-profiles"],
)
async def update_voice_profile(
    profile_id: uuid.UUID,
    body: VoiceProfileUpdate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Update a voice profile (owner only)."""
    profile = await _owned_profile(session, profile_id, user)
    if body.name is not None:
        profile.name = body.name
    if body.description is not None:
        profile.description = body.description
    if body.instructions is not None:
        profile.instructions = body.instructions
    await session.commit()
    await session.refresh(profile)
    counts = await share_counts(
        session, VoiceProfileShare, VoiceProfileShare.voice_profile_id, [profile.id]
    )
    return _profile_read(profile, True, None, counts.get(profile.id, 0))


@router.post(
    "/voice-profiles/{profile_id}/copy",
    response_model=VoiceProfileRead,
    tags=["voice-profiles"],
)
async def copy_voice_profile(
    request: Request,
    profile_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Copy a voice profile into a new one the user owns.

    Anyone may copy a profile they own or were given. An administrator may
    copy any profile, and that copy is recorded in the audit log.
    """
    source, as_admin = await _copy_source(
        session,
        user,
        VoiceProfile,
        VoiceProfileShare,
        VoiceProfileShare.voice_profile_id,
        profile_id,
        _PROFILE_NOT_FOUND,
    )
    profile = VoiceProfile(
        user_id=user.id,
        name=_copy_name(source.name),
        description=source.description,
        instructions=source.instructions,
    )
    session.add(profile)
    await session.commit()
    await session.refresh(profile)
    if as_admin:
        await _audit_admin_copy(
            request, user, EVENT_VOICE_ADMIN_COPIED, "voice_profile_id", source
        )
    return _profile_read(profile, True, None, 0)


@router.delete("/voice-profiles/{profile_id}", status_code=204, tags=["voice-profiles"])
async def delete_voice_profile(
    profile_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Delete a voice profile (owner only). Its shares go with it."""
    profile = await _owned_profile(session, profile_id, user)
    await session.delete(profile)
    await session.commit()


@router.get(
    "/voice-profiles/{profile_id}/shares",
    response_model=list[BriefShareTarget],
    tags=["voice-profiles"],
)
async def list_voice_profile_shares(
    profile_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """People and groups a voice profile is shared with (owner only)."""
    profile = await _owned_profile(session, profile_id, user)
    return await share_targets(
        session, VoiceProfileShare, VoiceProfileShare.voice_profile_id, profile.id
    )


@router.post(
    "/voice-profiles/{profile_id}/shares",
    response_model=list[BriefShareTarget],
    tags=["voice-profiles"],
)
async def add_voice_profile_share(
    profile_id: uuid.UUID,
    body: BriefShareCreate,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Share a voice profile with a user (by email) or group (by name); owner only."""
    profile = await _owned_profile(session, profile_id, user)
    await add_share(
        session,
        VoiceProfileShare,
        VoiceProfileShare.voice_profile_id,
        profile.id,
        user,
        body.target,
        "voice & tone profile",
    )
    return await share_targets(
        session, VoiceProfileShare, VoiceProfileShare.voice_profile_id, profile.id
    )


@router.delete(
    "/voice-profiles/{profile_id}/shares/{share_id}",
    status_code=204,
    tags=["voice-profiles"],
)
async def remove_voice_profile_share(
    profile_id: uuid.UUID,
    share_id: uuid.UUID,
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
):
    """Stop sharing a voice profile with one user or group (owner only)."""
    profile = await _owned_profile(session, profile_id, user)
    await remove_share(
        session,
        VoiceProfileShare,
        VoiceProfileShare.voice_profile_id,
        profile.id,
        share_id,
    )
