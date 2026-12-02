"""Tests for the administrators' lists of every template and voice & tone
profile, and for copying one an administrator neither owns nor was given."""

import inspect
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from ui.backend.auth.models import BriefTemplate, VoiceProfile
from ui.backend.auth.users import current_superuser
from ui.backend.routes import brief_library
from ui.backend.services import brief_library_admin as admin

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 1, tzinfo=timezone.utc)


def _sql(columns) -> str:
    return str(select(*columns).compile(dialect=postgresql.dialect()))


def _owner(first="Ada", email="ada@example.org"):
    return SimpleNamespace(
        id=uuid.uuid4(), email=email, full_name=first, first_name=first, last_name=None
    )


class TestListColumns:
    def test_template_columns_never_select_the_headings_or_the_prompt_text(self):
        sql = _sql(admin.template_list_columns())
        selected = sql.split("FROM jsonb_array_elements")[0]
        # Headings are only read inside the subquery that builds the outline.
        assert "brief_templates.headings" not in selected
        assert "brief_templates.prompt, " not in sql.replace(
            "coalesce(brief_templates.prompt, ", ""
        )
        assert "jsonb_array_elements(brief_templates.headings)" in sql

    def test_voice_columns_read_only_the_start_of_the_instructions(self):
        sql = _sql(admin.voice_list_columns())
        assert "left(voice_profiles.instructions" in sql
        assert "voice_profiles.instructions," not in sql.replace(
            "left(voice_profiles.instructions,", ""
        )


class TestCardText:
    def test_note_when_template_has_everything_then_lists_each_part(self):
        assert admin.template_note(6, 2, True, 4) == (
            "6 headings · 2 prompts · includes text · used 4 times"
        )

    def test_note_when_counts_are_one_then_singular(self):
        assert admin.template_note(1, 1, False, 1) == (
            "1 heading · 1 prompt · used 1 time"
        )

    def test_note_when_nothing_extra_then_only_the_headings(self):
        assert admin.template_note(3, 0, False, 0) == "3 headings"

    def test_opening_when_instructions_are_short_then_whole_text(self):
        assert admin.instructions_opening("Plain English.") == "Plain English."

    def test_opening_when_instructions_fill_the_card_exactly_then_not_cut(self):
        text = "x" * admin.VOICE_OPENING_CHARS
        assert admin.instructions_opening(text) == text

    def test_opening_when_instructions_are_longer_then_cut_with_an_ellipsis(self):
        start = "word " * 40  # 200 characters; the query returns 181 of them
        opening = admin.instructions_opening(start[: admin.VOICE_OPENING_CHARS + 1])
        assert opening.endswith("…")
        assert len(opening) <= admin.VOICE_OPENING_CHARS + 1
        assert not opening[:-1].endswith(" ")


class TestItems:
    def test_template_item_numbers_headings_and_counts_prompts(self):
        row = SimpleNamespace(
            id=uuid.uuid4(),
            name="Country brief",
            description="For country offices",
            with_text=False,
            use_count=2,
            user_id=uuid.uuid4(),
            created_at=NOW,
            updated_at=NOW,
            has_prompt=True,
            outline=[
                ["Context", False, False],
                ["Findings", False, True],
                ["Nutrition", True, False],
            ],
        )
        item = admin.template_item(row, _owner(), 3)

        assert [(h.num, h.title, h.sub, h.has_prompt) for h in item.headings] == [
            ("1", "Context", False, False),
            ("2", "Findings", False, True),
            ("2.1", "Nutrition", True, False),
        ]
        # One heading prompt and the template's own prompt.
        assert item.note == "3 headings · 2 prompts · used 2 times"
        assert (item.owner_name, item.owner_email) == ("Ada", "ada@example.org")
        assert item.share_count == 3

    def test_template_item_when_owner_is_gone_then_no_owner_is_named(self):
        row = SimpleNamespace(
            id=uuid.uuid4(),
            name="Orphan",
            description=None,
            with_text=True,
            use_count=None,
            user_id=uuid.uuid4(),
            created_at=NOW,
            updated_at=NOW,
            has_prompt=False,
            outline=[],
        )
        item = admin.template_item(row, None, 0)
        assert (item.owner_name, item.owner_email) == (None, None)
        assert item.note == "0 headings · includes text"

    def test_voice_item_carries_the_opening_and_the_owner(self):
        row = SimpleNamespace(
            id=uuid.uuid4(),
            name="Donor memo",
            description=None,
            user_id=uuid.uuid4(),
            created_at=NOW,
            updated_at=NOW,
            start="Plain English, findings first.",
        )
        item = admin.voice_item(row, _owner("Grace", "grace@example.org"), 1)
        assert item.instructions_opening == "Plain English, findings first."
        assert (item.owner_name, item.owner_email, item.share_count) == (
            "Grace",
            "grace@example.org",
            1,
        )


class TestRoutes:
    @pytest.mark.parametrize(
        "route",
        [brief_library.list_all_templates, brief_library.list_all_voice_profiles],
    )
    def test_all_lists_require_a_superuser(self, route):
        route = inspect.unwrap(route)
        dependency = inspect.signature(route).parameters["admin"].default.dependency
        assert dependency is current_superuser

    def test_all_lists_are_registered_before_any_item_route(self):
        paths = [r.path for r in brief_library.router.routes]
        assert "/brief-templates/all" in paths and "/voice-profiles/all" in paths


def _user(superuser=False):
    return SimpleNamespace(
        id=uuid.uuid4(), is_superuser=superuser, email="u@example.org"
    )


class TestCopySource:
    @pytest.mark.asyncio
    async def test_source_when_owned_or_given_then_not_an_admin_copy(self, monkeypatch):
        item = object()
        monkeypatch.setattr(
            brief_library, "load_accessible", AsyncMock(return_value=(item, False))
        )
        session = MagicMock(get=AsyncMock())

        found = await brief_library._copy_source(
            session, _user(True), BriefTemplate, None, None, uuid.uuid4(), "nf"
        )

        assert found == (item, False)
        session.get.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_source_when_administrator_was_not_given_it_then_admin_copy(
        self, monkeypatch
    ):
        item = object()
        monkeypatch.setattr(
            brief_library, "load_accessible", AsyncMock(return_value=(None, False))
        )
        session = MagicMock(get=AsyncMock(return_value=item))

        found = await brief_library._copy_source(
            session, _user(True), VoiceProfile, None, None, uuid.uuid4(), "nf"
        )

        assert found == (item, True)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("superuser, exists", [(False, True), (True, False)])
    async def test_source_when_not_allowed_or_missing_then_404(
        self, monkeypatch, superuser, exists
    ):
        monkeypatch.setattr(
            brief_library, "load_accessible", AsyncMock(return_value=(None, False))
        )
        session = MagicMock(get=AsyncMock(return_value=object() if exists else None))

        with pytest.raises(HTTPException) as refused:
            await brief_library._copy_source(
                session, _user(superuser), BriefTemplate, None, None, uuid.uuid4(), "nf"
            )

        assert (refused.value.status_code, refused.value.detail) == (404, "nf")
        if not superuser:
            # Someone who isn't an administrator never reaches the item itself.
            session.get.assert_not_awaited()


class TestCopiedVoices:
    @pytest.mark.asyncio
    async def test_copies_only_the_voices_the_administrator_cannot_use(
        self, monkeypatch
    ):
        usable, theirs, gone = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        original = SimpleNamespace(
            name="House style", description="d", instructions="Short sentences."
        )

        async def accessible(_s, _m, _sc, _col, voice_id, _user):
            return (object(), False) if voice_id == usable else (None, False)

        async def get(_model, voice_id):
            return original if voice_id == theirs else None

        monkeypatch.setattr(brief_library, "load_accessible", accessible)
        session = MagicMock(get=AsyncMock(side_effect=get), flush=AsyncMock())
        admin_user = _user(True)

        copies = await brief_library._own_copies_of_voices(
            session, admin_user, {usable, theirs, gone}
        )

        assert set(copies) == {theirs, gone}
        assert copies[gone] is None
        # Saved before the template that points at them is.
        session.flush.assert_awaited_once()
        made = session.add.call_args.args[0]
        assert copies[theirs] == made.id != theirs
        assert (made.user_id, made.name, made.instructions) == (
            admin_user.id,
            "Copy of House style",
            "Short sentences.",
        )

    def test_headings_and_template_name_the_copies_in_place_of_the_originals(self):
        theirs, mine, gone, kept = (uuid.uuid4() for _ in range(4))
        headings = [
            {"title": "A", "voice_profile_id": str(theirs)},
            {"title": "B", "voice_profile_id": str(gone)},
            {"title": "C", "voice_profile_id": str(kept)},
            {"title": "D"},
        ]

        out, template_voice = brief_library._with_copied_voices(
            headings, theirs, {theirs: mine, gone: None}
        )

        assert [h.get("voice_profile_id") for h in out] == [
            str(mine),
            None,
            str(kept),
            None,
        ]
        assert template_voice == mine

    @pytest.mark.asyncio
    async def test_audit_names_the_item_its_owner_and_the_address(self, monkeypatch):
        written = AsyncMock()
        monkeypatch.setattr(brief_library, "write_audit_event", written)
        source = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), name="House")
        admin_user = _user(True)
        request = SimpleNamespace(client=SimpleNamespace(host="203.0.113.7"))

        await brief_library._audit_admin_copy(
            request,
            admin_user,
            brief_library.EVENT_TEMPLATE_ADMIN_COPIED,
            "template_id",
            source,
        )

        written.assert_awaited_once_with(
            "brief_template_admin_copied",
            user_id=admin_user.id,
            user_email="u@example.org",
            ip_address="203.0.113.7",
            details={
                "template_id": str(source.id),
                "owner_id": str(source.user_id),
                "name": "House",
            },
        )
