"""Group management routes — CRUD, membership, datasource access (admin only)."""

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from ui.backend.auth.db import get_async_session
from ui.backend.auth.models import (
    GroupDatasourceAccess,
    User,
    UserGroup,
    UserGroupMember,
)
from ui.backend.auth.schemas import (
    GroupCreate,
    GroupDatasourceSet,
    GroupMemberAdd,
    GroupRead,
    GroupUpdate,
)
from ui.backend.auth.users import current_superuser
from ui.backend.services.admin_audit import record_admin_change
from ui.backend.services.assistant_settings import (
    AssistantSettings,
    assistant_site_defaults,
    validate_assistant_settings,
)
from ui.backend.services.brief_rules import brief_rules_listing, validate_brief_rules
from ui.backend.services.brief_section_prompt import (
    brief_section_prompt_default,
    validate_brief_citation_check,
    validate_brief_section_prompt,
)
from ui.backend.services.group_settings import (
    CITATION_CHECK_DEFAULT,
    PERSONAL_IMPACT_SETTING,
)
from ui.backend.services.llm_choice import validate_group_model_choices
from ui.backend.services.llm_service import default_summary_prompt

router = APIRouter()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _changed_keys(before: dict, after: dict) -> list[str]:
    """The Group Settings whose values differ between BEFORE and AFTER."""
    return sorted(
        key for key in before.keys() | after.keys() if before.get(key) != after.get(key)
    )


async def _group_to_read(session: AsyncSession, group: UserGroup) -> GroupRead:
    """Convert a UserGroup ORM object to a GroupRead response."""
    ds_stmt = select(GroupDatasourceAccess.datasource_key).where(
        GroupDatasourceAccess.group_id == group.id
    )
    ds_result = await session.execute(ds_stmt)
    datasource_keys = list(ds_result.scalars().all())

    member_stmt = select(func.count()).where(UserGroupMember.group_id == group.id)
    member_result = await session.execute(member_stmt)
    member_count = member_result.scalar() or 0

    return GroupRead(
        id=group.id,
        name=group.name,
        description=group.description,
        is_default=group.is_default,
        created_at=group.created_at,
        datasource_keys=datasource_keys,
        member_count=member_count,
        search_settings=group.search_settings,
        summary_prompt=group.summary_prompt,
    )


# ---------------------------------------------------------------------------
# CRUD
# ---------------------------------------------------------------------------


@router.get("/", response_model=List[GroupRead], tags=["groups"])
async def list_groups(
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """List all groups (superuser only)."""
    result = await session.execute(select(UserGroup).order_by(UserGroup.name))
    groups = result.scalars().all()
    return [await _group_to_read(session, g) for g in groups]


@router.post("/", response_model=GroupRead, status_code=201, tags=["groups"])
async def create_group(
    body: GroupCreate,
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Create a new group (superuser only)."""
    group = UserGroup(name=body.name, description=body.description)
    session.add(group)
    await session.commit()
    await session.refresh(group)
    await record_admin_change(
        "group_created", admin, request, group_id=group.id, group_name=group.name
    )
    return await _group_to_read(session, group)


# NOTE: concrete paths MUST come before the catch-all /{group_id} routes.


@router.get(
    "/assistant-defaults",
    response_model=AssistantSettings,
    response_model_exclude_none=True,
    dependencies=[Depends(current_superuser)],
    tags=["groups"],
)
def get_assistant_defaults(model: Optional[str] = None):
    """Show the site's default research settings to group administrators.

    ``model`` is a ``supported_llms`` key: the default planning prompt is that
    model's ``planning_instructions`` from ``config.json`` when it has one.
    """
    return assistant_site_defaults(model)


@router.get(
    "/brief-defaults", dependencies=[Depends(current_superuser)], tags=["groups"]
)
def get_brief_defaults() -> dict[str, str | bool]:
    return {
        "sectionPrompt": brief_section_prompt_default(),
        "citationCheck": CITATION_CHECK_DEFAULT,
    }


@router.get("/brief-rules", dependencies=[Depends(current_superuser)], tags=["groups"])
def get_brief_rules() -> list[dict]:
    """The Brief writer's rules that Group Settings > Brief can switch off."""
    return brief_rules_listing()


@router.get(
    "/summary-defaults", dependencies=[Depends(current_superuser)], tags=["groups"]
)
def get_summary_defaults() -> dict[str, str]:
    return {"systemPrompt": default_summary_prompt()}


@router.get("/datasource-keys", tags=["groups"])
async def list_datasource_keys(
    admin: User = Depends(current_superuser),
):
    """List all configured datasource keys (superuser only).

    Used by the admin UI to populate the datasource access checkboxes
    when editing group permissions.
    """
    import pipeline.db as pipeline_db

    config = pipeline_db.load_datasources_config()
    return list(config.get("datasources", {}).keys())


@router.get("/{group_id}", response_model=GroupRead, tags=["groups"])
async def get_group(
    group_id: uuid.UUID,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Get a single group by ID (superuser only)."""
    result = await session.execute(select(UserGroup).where(UserGroup.id == group_id))
    group = result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return await _group_to_read(session, group)


@router.patch("/{group_id}", response_model=GroupRead, tags=["groups"])
async def update_group(
    group_id: uuid.UUID,
    body: GroupUpdate,
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Update a group (superuser only)."""
    result = await session.execute(select(UserGroup).where(UserGroup.id == group_id))
    group = result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    settings_before = dict(group.search_settings or {})
    if body.name is not None:
        group.name = body.name
    if body.description is not None:
        group.description = body.description
    if body.search_settings is not None:
        if not isinstance(
            body.search_settings.get(PERSONAL_IMPACT_SETTING, True), bool
        ):
            raise HTTPException(
                status_code=422,
                detail="Personal environmental impact must be on or off.",
            )
        validate_group_model_choices(body.search_settings)
        validate_assistant_settings(body.search_settings)
        validate_brief_section_prompt(body.search_settings)
        validate_brief_citation_check(body.search_settings)
        validate_brief_rules(body.search_settings)
        group.search_settings = body.search_settings if body.search_settings else None
        flag_modified(group, "search_settings")
    if body.summary_prompt is not None:
        # Empty string clears the override; non-empty sets it
        group.summary_prompt = body.summary_prompt or None
    await session.commit()
    await session.refresh(group)
    await record_admin_change(
        "group_updated",
        admin,
        request,
        group_id=group.id,
        group_name=group.name,
        changed=sorted(body.model_dump(exclude_none=True)),
        settings_changed=_changed_keys(settings_before, group.search_settings or {}),
    )
    return await _group_to_read(session, group)


@router.delete("/{group_id}", status_code=204, tags=["groups"])
async def delete_group(
    group_id: uuid.UUID,
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Delete a group (superuser only). Cannot delete the default group."""
    result = await session.execute(select(UserGroup).where(UserGroup.id == group_id))
    group = result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    if group.is_default:
        raise HTTPException(status_code=400, detail="Cannot delete the default group")
    group_name = group.name
    await session.delete(group)
    await session.commit()
    await record_admin_change(
        "group_deleted", admin, request, group_id=group_id, group_name=group_name
    )


# ---------------------------------------------------------------------------
# Membership
# ---------------------------------------------------------------------------


@router.get("/{group_id}/members", tags=["groups"])
async def list_group_members(
    group_id: uuid.UUID,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """List members of a group (superuser only)."""
    stmt = (
        select(User)
        .join(UserGroupMember, UserGroupMember.user_id == User.id)
        .where(UserGroupMember.group_id == group_id)
        .order_by(User.email)
    )
    result = await session.execute(stmt)
    users = result.unique().scalars().all()
    return [
        {
            "id": str(u.id),
            "email": u.email,
            "display_name": u.full_name,
            "is_active": u.is_active,
        }
        for u in users
    ]


@router.post("/{group_id}/members", status_code=201, tags=["groups"])
async def add_group_member(
    group_id: uuid.UUID,
    body: GroupMemberAdd,
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Add a user to a group (superuser only)."""
    # Verify group exists
    g_result = await session.execute(select(UserGroup).where(UserGroup.id == group_id))
    group = g_result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    # Verify user exists
    u_result = await session.execute(
        select(User).where(User.id == body.user_id)  # type: ignore[arg-type]
    )
    member = u_result.scalars().first()
    if member is None:
        raise HTTPException(status_code=404, detail="User not found")
    group_name, member_email = group.name, member.email
    # Check if already a member
    existing = await session.execute(
        select(UserGroupMember).where(
            UserGroupMember.user_id == body.user_id,
            UserGroupMember.group_id == group_id,
        )
    )
    if existing.scalars().first() is not None:
        raise HTTPException(status_code=409, detail="User already in group")
    membership = UserGroupMember(user_id=body.user_id, group_id=group_id)
    session.add(membership)
    await session.commit()
    await record_admin_change(
        "group_member_added",
        admin,
        request,
        group_id=group_id,
        group_name=group_name,
        target_user_id=body.user_id,
        target_email=member_email,
    )
    return {"status": "added"}


@router.delete("/{group_id}/members/{user_id}", status_code=204, tags=["groups"])
async def remove_group_member(
    group_id: uuid.UUID,
    user_id: uuid.UUID,
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Remove a user from a group (superuser only)."""
    result = await session.execute(
        delete(UserGroupMember).where(
            UserGroupMember.user_id == user_id,
            UserGroupMember.group_id == group_id,
        )
    )
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise HTTPException(status_code=404, detail="Membership not found")
    await session.commit()
    await record_admin_change(
        "group_member_removed",
        admin,
        request,
        group_id=group_id,
        target_user_id=user_id,
    )


# ---------------------------------------------------------------------------
# Datasource access
# ---------------------------------------------------------------------------


@router.put("/{group_id}/datasources", response_model=GroupRead, tags=["groups"])
async def set_group_datasources(
    group_id: uuid.UUID,
    body: GroupDatasourceSet,
    request: Request,
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Replace the set of datasource keys a group can access (superuser only)."""
    result = await session.execute(select(UserGroup).where(UserGroup.id == group_id))
    group = result.scalars().first()
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")

    before = await session.execute(
        select(GroupDatasourceAccess.datasource_key).where(
            GroupDatasourceAccess.group_id == group_id
        )
    )
    previous = set(before.scalars().all())
    # Remove existing grants
    await session.execute(
        delete(GroupDatasourceAccess).where(GroupDatasourceAccess.group_id == group_id)
    )
    # Insert new grants
    for key in body.datasource_keys:
        session.add(GroupDatasourceAccess(group_id=group_id, datasource_key=key))
    await session.commit()
    await record_admin_change(
        "group_datasources_set",
        admin,
        request,
        group_id=group_id,
        group_name=group.name,
        before=previous,
        after=set(body.datasource_keys),
    )
    return await _group_to_read(session, group)
