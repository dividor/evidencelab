"""Voice & tone profiles go with the briefs and templates that use them.

A brief names a profile for the whole brief (the ``voice_profile_id`` column,
also kept as ``content["voiceId"]``) and each section can name its own
(``content["sections"][n]["voiceId"]``). A template names one for the whole
template and one per heading (``headings[n]["voice_profile_id"]``). Each is
only a link to a profile, so:

- Sharing a brief or a template also shares the profiles it names that its
  owner owns, with the same person or group (:func:`share_owned_voices`).
  Someone else's profile cannot be passed on.
- Copying a brief or a template keeps each profile the new owner can already
  use, so later edits to it still apply. A profile they cannot use is replaced
  by one of their own: a profile they own with the same name and instructions,
  or else a new copy (:func:`voices_for_owner`).
- Writing a section with a profile the writer cannot use is refused with a
  message that says so, never done without the voice (:func:`voice_for_writing`).
"""

import copy
import uuid
from typing import Any, Iterable

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ui.backend.auth.models import User, VoiceProfile, VoiceProfileShare
from ui.backend.services.brief_sharing import ShareTarget, ensure_share, load_accessible

# Each profile a brief or template names, and the profile its new owner uses.
VoiceMap = dict[uuid.UUID, uuid.UUID]

PAGE_OUT_OF_DATE = "This page is out of date. Reload it and try again."
_SIGN_IN = "Sign in to write with a voice & tone profile."
_DELETED = "This section's voice & tone profile was deleted. Pick another profile."


def _as_id(value: Any) -> uuid.UUID | None:
    return uuid.UUID(str(value)) if value else None


def brief_voice_ids(content: dict) -> set[uuid.UUID]:
    """Every profile a brief names, for the whole brief or for a section."""
    named = [content.get("voiceId")]
    named += [section.get("voiceId") for section in content.get("sections") or []]
    return {voice_id for voice_id in map(_as_id, named) if voice_id}


def template_voice_ids(
    headings: list[dict[str, Any]], template_voice: uuid.UUID | None
) -> set[uuid.UUID]:
    """Every profile a template names, for the whole template or a heading.

    ``headings`` is the stored JSON form, where ids are strings.
    """
    named = [template_voice] + [h.get("voice_profile_id") for h in headings]
    return {voice_id for voice_id in map(_as_id, named) if voice_id}


def relinked(voice_id: Any, voices: VoiceMap) -> Any:
    """The profile to name instead of ``voice_id``, in the same form (a uuid
    stays a uuid, a string stays a string); unchanged when not in ``voices``."""
    current = _as_id(voice_id)
    if current not in voices:
        return voice_id
    return voices[current] if isinstance(voice_id, uuid.UUID) else str(voices[current])


def relink_brief_content(content: dict, voices: VoiceMap) -> dict:
    """A copy of a brief's content naming each profile as ``voices`` says."""
    out = copy.deepcopy(content)
    if out.get("voiceId"):
        out["voiceId"] = relinked(out["voiceId"], voices)
    for section in out.get("sections") or []:
        if section.get("voiceId"):
            section["voiceId"] = relinked(section["voiceId"], voices)
    return out


def relink_headings(headings: list[dict[str, Any]], voices: VoiceMap) -> list[dict]:
    """A copy of a template's headings naming each profile as ``voices`` says."""
    out = copy.deepcopy(headings)
    for heading in out:
        if heading.get("voice_profile_id"):
            heading["voice_profile_id"] = relinked(heading["voice_profile_id"], voices)
    return out


async def usable_voice(
    session: AsyncSession, user: User, voice_id: uuid.UUID
) -> VoiceProfile | None:
    """The profile when ``user`` owns it or it is shared with them, else None."""
    profile, _ = await load_accessible(
        session,
        VoiceProfile,
        VoiceProfileShare,
        VoiceProfileShare.voice_profile_id,
        voice_id,
        user,
    )
    return profile


async def _own_profile(
    session: AsyncSession, user: User, profile: VoiceProfile
) -> uuid.UUID:
    """A profile ``user`` owns with the same name and instructions, or else a
    new copy of ``profile`` in their account (added, not committed)."""
    result = await session.execute(
        select(VoiceProfile.id)
        .where(
            VoiceProfile.user_id == user.id,
            VoiceProfile.name == profile.name,
            VoiceProfile.instructions == profile.instructions,
        )
        .order_by(VoiceProfile.created_at)
        .limit(1)
    )
    same = result.scalars().first()
    if same is not None:
        return same
    own = VoiceProfile(
        id=uuid.uuid4(),
        user_id=user.id,
        name=profile.name,
        description=profile.description,
        instructions=profile.instructions,
    )
    session.add(own)
    return own.id


async def voices_for_owner(
    session: AsyncSession, user: User, voice_ids: Iterable[uuid.UUID]
) -> VoiceMap:
    """The profile ``user`` writes with, for each profile a brief or template
    they now own names.

    A profile they can use stays as it is. One they cannot use becomes one of
    their own (see :func:`_own_profile`). A deleted profile is left out: there
    is nothing to copy, and writing with it is refused. New profiles are
    flushed, so a brief or template can name them in the same transaction.
    """
    voices: VoiceMap = {}
    for voice_id in sorted(voice_ids, key=str):
        if await usable_voice(session, user, voice_id) is not None:
            voices[voice_id] = voice_id
            continue
        profile = await session.get(VoiceProfile, voice_id)
        if profile is not None:
            voices[voice_id] = await _own_profile(session, user, profile)
    await session.flush()
    return voices


async def share_owned_voices(
    session: AsyncSession,
    owner: User,
    voice_ids: set[uuid.UUID],
    targets: list[ShareTarget],
) -> int:
    """Share each named profile that ``owner`` owns with every target.

    Returns how many shares were added. Does not commit. A profile someone
    else owns is not passed on.
    """
    if not voice_ids or not targets:
        return 0
    owned = await session.execute(
        select(VoiceProfile.id).where(
            VoiceProfile.id.in_(voice_ids), VoiceProfile.user_id == owner.id
        )
    )
    added = 0
    for voice_id in owned.scalars().all():
        for target in targets:
            added += await ensure_share(
                session,
                VoiceProfileShare,
                VoiceProfileShare.voice_profile_id,
                voice_id,
                target,
            )
    return added


async def voice_for_writing(
    session: AsyncSession | None,
    user: Any,
    voice_id: uuid.UUID | None,
    page_text: str | None = None,
) -> str | None:
    """The instructions of the profile a section is written with.

    None when the section names no profile. A profile the writer cannot use
    is refused (400) with a message that says which, so a section is never
    written without the voice it names. ``page_text`` is voice text a page
    sent itself, as pages did before the API looked profiles up: it is
    refused, since that page cannot send the profile it means.
    """
    if page_text:
        raise HTTPException(status_code=400, detail=PAGE_OUT_OF_DATE)
    if voice_id is None:
        return None
    if session is None or getattr(user, "id", None) is None:
        raise HTTPException(status_code=400, detail=_SIGN_IN)
    profile = await usable_voice(session, user, voice_id)
    if profile is not None:
        return profile.instructions
    existing = await session.get(VoiceProfile, voice_id)
    if existing is None:
        raise HTTPException(status_code=400, detail=_DELETED)
    raise HTTPException(
        status_code=400,
        detail=(
            f"This section's voice & tone profile, “{existing.name}”, is not "
            "shared with you. Pick another profile, or ask its owner to share it."
        ),
    )
