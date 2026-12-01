"""The administrators' lists of every template and every voice & tone profile.

An administrator sees every user's library with each item's owner, as the
"All Briefs" list does for briefs. A list selects only what its cards show: a
template's headings can hold whole sections of text, and a voice's style
instructions run to thousands of characters, and neither is needed to list
rows. Heading titles and the start of the instructions are read in SQL.
"""

import uuid
from typing import Any, Iterable

from sqlalchemy import column, func, literal_column, select
from sqlalchemy.dialects.postgresql import JSONB, aggregate_order_by
from sqlalchemy.ext.asyncio import AsyncSession

from ui.backend.auth.models import (
    BriefTemplate,
    BriefTemplateShare,
    User,
    VoiceProfile,
    VoiceProfileShare,
)
from ui.backend.auth.schemas import (
    BriefTemplateAdminItem,
    LibraryHeadingRead,
    VoiceProfileAdminItem,
)
from ui.backend.services.brief_outline_numbers import outline_numbers
from ui.backend.services.brief_sharing import owner_name, share_counts

# How much of a voice's style instructions a card shows.
VOICE_OPENING_CHARS = 180


def _counted(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def template_note(headings: int, prompts: int, with_text: bool, uses: int) -> str:
    """The line under a template's headings: what it holds and how often it
    has been used."""
    parts = [
        _counted(headings, "heading"),
        _counted(prompts, "prompt") if prompts else "",
        "includes text" if with_text else "",
        f"used {_counted(uses, 'time')}" if uses else "",
    ]
    return " · ".join(part for part in parts if part)


def instructions_opening(start: str) -> str:
    """The start of a voice's style instructions as a card shows it.

    ``start`` holds at most one character more than a card shows, so a longer
    text is known to have been cut.
    """
    if len(start) <= VOICE_OPENING_CHARS:
        return start
    return f"{start[:VOICE_OPENING_CHARS].rstrip()}…"


def _outline() -> Any:
    """Each heading's title, level and whether it has a prompt, in order, as a
    JSON array built by Postgres (no heading text or prompt is read)."""
    entries = (
        func.jsonb_array_elements(BriefTemplate.headings)
        .table_valued(column("value", JSONB), with_ordinality="position")
        .render_derived()
    )
    entry = func.jsonb_build_array(
        entries.c.value["title"].astext,
        func.coalesce(entries.c.value["sub"].as_boolean(), False),
        func.coalesce(entries.c.value["prompt"].astext, "") != "",
    )
    return (
        select(
            func.coalesce(
                func.jsonb_agg(
                    aggregate_order_by(entry, entries.c.position), type_=JSONB
                ),
                literal_column("'[]'::jsonb", JSONB),
            )
        )
        .select_from(entries)
        .correlate(BriefTemplate)
        .scalar_subquery()
    )


def template_list_columns() -> tuple[Any, ...]:
    """What the "All Templates" list reads of each template. Never the
    ``headings`` column itself, or the template's prompt."""
    return (
        BriefTemplate.id,
        BriefTemplate.name,
        BriefTemplate.description,
        BriefTemplate.with_text,
        BriefTemplate.use_count,
        BriefTemplate.user_id,
        BriefTemplate.created_at,
        BriefTemplate.updated_at,
        (func.coalesce(BriefTemplate.prompt, "") != "").label("has_prompt"),
        _outline().label("outline"),
    )


def voice_list_columns() -> tuple[Any, ...]:
    """What the "All Voice & Tone" list reads of each profile: the start of its
    style instructions, never the whole text."""
    return (
        VoiceProfile.id,
        VoiceProfile.name,
        VoiceProfile.description,
        VoiceProfile.user_id,
        VoiceProfile.created_at,
        VoiceProfile.updated_at,
        func.left(VoiceProfile.instructions, VOICE_OPENING_CHARS + 1).label("start"),
    )


async def owners_by_id(
    session: AsyncSession, user_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, User]:
    """The owners of a set of items, in one query."""
    ids = set(user_ids)
    if not ids:
        return {}
    result = await session.execute(select(User).where(User.id.in_(ids)))
    # unique(): User eager-loads collections (oauth accounts), which
    # SQLAlchemy requires be de-duplicated before iterating.
    return {user.id: user for user in result.scalars().unique().all()}


def template_item(row: Any, owner: User | None, shares: int) -> BriefTemplateAdminItem:
    """One template as the list shows it, from a ``template_list_columns`` row."""
    outline = row.outline or []
    numbers = outline_numbers(bool(sub) for _, sub, _ in outline)
    prompts = sum(1 for _, _, has_prompt in outline if has_prompt)
    return BriefTemplateAdminItem(
        id=row.id,
        name=row.name,
        description=row.description,
        headings=[
            LibraryHeadingRead(
                num=num, title=title or "", sub=bool(sub), has_prompt=bool(prompt)
            )
            for num, (title, sub, prompt) in zip(numbers, outline)
        ],
        note=template_note(
            len(outline),
            prompts + (1 if row.has_prompt else 0),
            bool(row.with_text),
            row.use_count or 0,
        ),
        owner_name=owner_name(owner) if owner else None,
        owner_email=owner.email if owner else None,
        share_count=shares,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def voice_item(row: Any, owner: User | None, shares: int) -> VoiceProfileAdminItem:
    """One voice profile as the list shows it, from a ``voice_list_columns`` row."""
    return VoiceProfileAdminItem(
        id=row.id,
        name=row.name,
        description=row.description,
        instructions_opening=instructions_opening(row.start or ""),
        owner_name=owner_name(owner) if owner else None,
        owner_email=owner.email if owner else None,
        share_count=shares,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


async def all_templates(session: AsyncSession) -> list[BriefTemplateAdminItem]:
    """Every user's templates, most recently changed first."""
    rows = (
        await session.execute(
            select(*template_list_columns()).order_by(BriefTemplate.updated_at.desc())
        )
    ).all()
    owners = await owners_by_id(session, (row.user_id for row in rows))
    shares = await share_counts(
        session,
        BriefTemplateShare,
        BriefTemplateShare.template_id,
        (row.id for row in rows),
    )
    return [
        template_item(row, owners.get(row.user_id), shares.get(row.id, 0))
        for row in rows
    ]


async def all_voice_profiles(session: AsyncSession) -> list[VoiceProfileAdminItem]:
    """Every user's voice & tone profiles, most recently changed first."""
    rows = (
        await session.execute(
            select(*voice_list_columns()).order_by(VoiceProfile.updated_at.desc())
        )
    ).all()
    owners = await owners_by_id(session, (row.user_id for row in rows))
    shares = await share_counts(
        session,
        VoiceProfileShare,
        VoiceProfileShare.voice_profile_id,
        (row.id for row in rows),
    )
    return [
        voice_item(row, owners.get(row.user_id), shares.get(row.id, 0)) for row in rows
    ]
