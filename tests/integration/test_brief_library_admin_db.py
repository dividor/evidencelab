"""Administrators' lists of every template and voice & tone profile, and
their copies of items they were not given, against the real database.

A superuser lists every user's templates and voice profiles with their
owners, and can copy any of them into their own library. A copied template
brings copies of the voices it names that the administrator cannot use, and
each such copy is recorded in the audit log. Everyone else still cannot copy
what they were not given, and nobody but the owner can change an item.
Each test runs in a rolled-back transaction; audit writes (which use their
own session) are captured instead of stored.

Requires the Docker stack (Postgres with migrations applied).
"""

import uuid
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from ui.backend.auth.db import DATABASE_URL
from ui.backend.auth.models import User
from ui.backend.auth.schemas import (
    BriefShareCreate,
    BriefTemplateCreate,
    BriefTemplateHeading,
    BriefTemplateUpdate,
    VoiceProfileCreate,
)
from ui.backend.routes import brief_library
from ui.backend.services.brief_library_admin import (
    VOICE_OPENING_CHARS,
    all_templates,
    all_voice_profiles,
)

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

HASH = "not-a-real-password-hash"  # pragma: allowlist secret
REQUEST = SimpleNamespace(client=SimpleNamespace(host="203.0.113.7"))
SECTION_TEXT = "Whole section text that a list must never carry."
HEADING_PROMPT = "Lead with outcomes and name the evaluations."


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine(DATABASE_URL)
    async with engine.connect() as conn:
        outer = await conn.begin()
        db = AsyncSession(
            bind=conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        try:
            yield db
        finally:
            await db.close()
            await outer.rollback()
    await engine.dispose()


@pytest.fixture
def audit(monkeypatch):
    events = []

    async def capture(event_type, **kwargs):
        events.append((event_type, kwargs))

    monkeypatch.setattr(brief_library, "write_audit_event", capture)
    return events


async def _user(db, label, superuser=False):
    user = User(
        email=f"{label}-{uuid.uuid4().hex[:8]}@example.org",
        hashed_password=HASH,
        first_name=label.capitalize(),
        is_superuser=superuser,
    )
    db.add(user)
    await db.flush()
    return user


async def _voice(db, owner, name="Donor memo", instructions="Plain English."):
    body = VoiceProfileCreate(name=name, instructions=instructions)
    return await brief_library.create_voice_profile(body=body, user=owner, session=db)


async def _template(db, owner, name="Country brief", **extra):
    body = BriefTemplateCreate(
        name=name,
        headings=[
            BriefTemplateHeading(title="Context", text=SECTION_TEXT),
            BriefTemplateHeading(title="Findings", prompt=HEADING_PROMPT),
            BriefTemplateHeading(title="Nutrition", sub=True),
        ],
        **extra,
    )
    return await brief_library.create_template(body=body, user=owner, session=db)


async def _expect_404(coro):
    with pytest.raises(HTTPException) as err:
        await coro
    assert err.value.status_code == 404


def _by_id(items, item_id):
    return next(item for item in items if item.id == item_id)


# ---------------------------------------------------------------------------
# The lists
# ---------------------------------------------------------------------------


async def test_admin_lists_every_template_with_its_owner_and_outline(session):
    owner, reader = await _user(session, "owner"), await _user(session, "reader")
    template = await _template(
        session, owner, with_text=True, prompt="Write for country directors."
    )
    await brief_library.add_template_share(
        template_id=template.id,
        body=BriefShareCreate(target=reader.email),
        user=owner,
        session=session,
    )

    item = _by_id(await all_templates(session), template.id)

    assert (item.owner_name, item.owner_email) == ("Owner", owner.email)
    assert [(h.num, h.title, h.sub, h.has_prompt) for h in item.headings] == [
        ("1", "Context", False, False),
        ("2", "Findings", False, True),
        ("2.1", "Nutrition", True, False),
    ]
    # One heading prompt and the template's own prompt.
    assert item.note == "3 headings · 2 prompts · includes text"
    assert item.share_count == 1


async def test_template_list_carries_no_heading_text_or_prompt(session):
    owner = await _user(session, "owner")
    template = await _template(session, owner, with_text=True, prompt="Top prompt.")

    listed = _by_id(await all_templates(session), template.id).model_dump_json()

    assert SECTION_TEXT not in listed
    assert HEADING_PROMPT not in listed
    assert "Top prompt." not in listed


async def test_template_without_headings_text_lists_newest_first(session):
    owner = await _user(session, "owner")
    older = await _template(session, owner, name="Older")
    newer = await _template(session, owner, name="Newer")

    ids = [item.id for item in await all_templates(session)]

    assert ids.index(newer.id) < ids.index(older.id)


async def test_admin_lists_every_voice_with_its_owner_and_opening(session):
    owner = await _user(session, "owner")
    long_text = "Write plainly. " * 40
    voice = await _voice(session, owner, instructions=long_text)
    short = await _voice(session, owner, name="Short", instructions="Be brief.")

    items = await all_voice_profiles(session)
    item = _by_id(items, voice.id)

    assert (item.owner_name, item.owner_email) == ("Owner", owner.email)
    assert item.instructions_opening.endswith("…")
    assert len(item.instructions_opening) <= VOICE_OPENING_CHARS + 1
    assert long_text.startswith(item.instructions_opening[:-1])
    assert _by_id(items, short.id).instructions_opening == "Be brief."


# ---------------------------------------------------------------------------
# Copies
# ---------------------------------------------------------------------------


async def test_admin_copies_any_template_with_its_voices_and_it_is_audited(
    session, audit
):
    owner = await _user(session, "owner")
    admin = await _user(session, "admin", superuser=True)
    house = await _voice(session, owner, name="House style")
    memo = await _voice(session, owner, name="Donor memo")
    template = await brief_library.create_template(
        body=BriefTemplateCreate(
            name="Country brief",
            voice_profile_id=house.id,
            headings=[
                BriefTemplateHeading(title="Context"),
                BriefTemplateHeading(title="Findings", voice_profile_id=memo.id),
            ],
        ),
        user=owner,
        session=session,
    )

    copied = await brief_library.copy_template(
        request=REQUEST, template_id=template.id, user=admin, session=session
    )

    assert (copied.name, copied.can_edit) == ("Copy of Country brief", True)
    mine = {
        v.name: v
        for v in await brief_library.list_voice_profiles(user=admin, session=session)
    }
    assert set(mine) == {"Copy of House style", "Copy of Donor memo"}
    assert all(v.can_edit for v in mine.values())
    assert copied.voice_profile_id == mine["Copy of House style"].id
    assert copied.headings[1].voice_profile_id == mine["Copy of Donor memo"].id
    # The original still names its owner's voices.
    original = _by_id(
        await brief_library.list_templates(user=owner, session=session), template.id
    )
    assert original.voice_profile_id == house.id
    assert audit == [
        (
            "brief_template_admin_copied",
            {
                "user_id": admin.id,
                "user_email": admin.email,
                "ip_address": "203.0.113.7",
                "details": {
                    "template_id": str(template.id),
                    "owner_id": str(owner.id),
                    "name": "Country brief",
                },
            },
        )
    ]


async def test_admin_copies_any_voice_and_it_is_audited(session, audit):
    owner = await _user(session, "owner")
    admin = await _user(session, "admin", superuser=True)
    voice = await _voice(session, owner, name="House style")

    copied = await brief_library.copy_voice_profile(
        request=REQUEST, profile_id=voice.id, user=admin, session=session
    )

    assert (copied.name, copied.can_edit) == ("Copy of House style", True)
    assert copied.instructions == "Plain English."
    assert [event for event, _ in audit] == ["voice_profile_admin_copied"]
    assert audit[0][1]["details"] == {
        "voice_profile_id": str(voice.id),
        "owner_id": str(owner.id),
        "name": "House style",
    }


async def test_copies_of_own_and_shared_items_are_not_audited(session, audit):
    owner = await _user(session, "owner")
    admin = await _user(session, "admin", superuser=True)
    own = await _template(session, admin, name="Mine")
    shared = await _template(session, owner, name="Shared")
    await brief_library.add_template_share(
        template_id=shared.id,
        body=BriefShareCreate(target=admin.email),
        user=owner,
        session=session,
    )

    for template in (own, shared):
        await brief_library.copy_template(
            request=REQUEST, template_id=template.id, user=admin, session=session
        )

    assert audit == []


async def test_other_users_still_cannot_copy_what_they_were_not_given(session, audit):
    owner, outsider = await _user(session, "owner"), await _user(session, "outsider")
    template = await _template(session, owner)
    voice = await _voice(session, owner)

    await _expect_404(
        brief_library.copy_template(
            request=REQUEST, template_id=template.id, user=outsider, session=session
        )
    )
    await _expect_404(
        brief_library.copy_voice_profile(
            request=REQUEST, profile_id=voice.id, user=outsider, session=session
        )
    )
    assert audit == []


async def test_admin_cannot_change_someone_elses_template_or_voice(session):
    owner = await _user(session, "owner")
    admin = await _user(session, "admin", superuser=True)
    template = await _template(session, owner)
    voice = await _voice(session, owner)

    await _expect_404(
        brief_library.update_template(
            template_id=template.id,
            body=BriefTemplateUpdate(name="Taken over"),
            user=admin,
            session=session,
        )
    )
    await _expect_404(
        brief_library.delete_template(
            template_id=template.id, user=admin, session=session
        )
    )
    await _expect_404(
        brief_library.delete_voice_profile(
            profile_id=voice.id, user=admin, session=session
        )
    )
