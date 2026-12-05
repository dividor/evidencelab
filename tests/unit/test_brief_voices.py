"""Voice & tone profiles travel with briefs and templates (services/brief_voices.py).

The pure helpers are tested directly. The database helpers run against a small
fake session; who may use a profile is decided by SQL, so that is also covered
against the real database in tests/integration/test_brief_library_db.py.
"""

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from ui.backend.auth.models import VoiceProfile
from ui.backend.services import brief_voices
from ui.backend.services.brief_voices import (
    PAGE_OUT_OF_DATE,
    brief_voice_ids,
    relink_brief_content,
    relink_headings,
    relinked,
    share_owned_voices,
    template_voice_ids,
    voice_for_writing,
    voices_for_owner,
)

pytestmark = pytest.mark.unit

BRIEF_VOICE, SECTION_VOICE, OTHER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()


def _content():
    return {
        "voiceId": str(BRIEF_VOICE),
        "sections": [
            {"id": "s1", "title": "Context", "voiceId": str(SECTION_VOICE)},
            {"id": "s2", "title": "Findings"},
        ],
    }


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def scalars(self):
        return self

    def first(self):
        return self.rows[0] if self.rows else None

    def all(self):
        return self.rows


class _Session:
    """Stands in for AsyncSession: profiles by id, and one canned query answer."""

    def __init__(self, profiles=(), query_rows=()):
        self.profiles = {p.id: p for p in profiles}
        self.query_rows = list(query_rows)
        self.added = []
        self.flushed = False

    async def get(self, _model, key):
        return self.profiles.get(key)

    async def execute(self, _statement):
        return _Result(self.query_rows)

    def add(self, item):
        self.added.append(item)

    async def flush(self):
        self.flushed = True


def _profile(owner, name="Board memo", instructions="Plain English."):
    return VoiceProfile(
        id=uuid.uuid4(),
        user_id=owner,
        name=name,
        description="For the board",
        instructions=instructions,
    )


def _user():
    return SimpleNamespace(id=uuid.uuid4())


def _usable(monkeypatch, *profiles):
    """Make ``profiles`` the only ones the user may use."""
    allowed = {p.id: p for p in profiles}

    async def fake(_session, _user, voice_id):
        return allowed.get(voice_id)

    monkeypatch.setattr(brief_voices, "usable_voice", fake)


class TestNamedVoices:
    def test_brief_voice_ids_collects_brief_and_section_voices(self):
        assert brief_voice_ids(_content()) == {BRIEF_VOICE, SECTION_VOICE}

    def test_brief_voice_ids_empty_when_none_named(self):
        assert brief_voice_ids({"sections": [{"id": "s1"}]}) == set()

    def test_template_voice_ids_collects_template_and_heading_voices(self):
        headings = [
            {"title": "A", "sub": False},
            {"title": "B", "sub": True, "voice_profile_id": str(SECTION_VOICE)},
        ]
        assert template_voice_ids(headings, BRIEF_VOICE) == {
            BRIEF_VOICE,
            SECTION_VOICE,
        }


class TestRelink:
    def test_relink_brief_content_names_the_new_profiles(self):
        content = _content()
        mine = uuid.uuid4()

        out = relink_brief_content(content, {SECTION_VOICE: mine})

        assert out["voiceId"] == str(BRIEF_VOICE)
        assert out["sections"][0]["voiceId"] == str(mine)
        assert "voiceId" not in out["sections"][1]
        assert content["sections"][0]["voiceId"] == str(SECTION_VOICE)

    def test_relink_headings_names_the_new_profiles(self):
        mine = uuid.uuid4()
        headings = [{"title": "B", "voice_profile_id": str(SECTION_VOICE)}]

        assert relink_headings(headings, {SECTION_VOICE: mine}) == [
            {"title": "B", "voice_profile_id": str(mine)}
        ]
        assert headings[0]["voice_profile_id"] == str(SECTION_VOICE)

    def test_relinked_keeps_the_form_it_was_given(self):
        mine = uuid.uuid4()
        voices = {BRIEF_VOICE: mine}

        assert relinked(BRIEF_VOICE, voices) == mine
        assert relinked(str(BRIEF_VOICE), voices) == str(mine)
        assert relinked(OTHER, voices) == OTHER
        assert relinked(None, voices) is None


class TestVoicesForOwner:
    @pytest.mark.asyncio
    async def test_a_profile_the_user_can_use_stays(self, monkeypatch):
        user = _user()
        theirs = _profile(uuid.uuid4())
        _usable(monkeypatch, theirs)
        session = _Session([theirs])

        assert await voices_for_owner(session, user, {theirs.id}) == {
            theirs.id: theirs.id
        }
        assert session.added == []

    @pytest.mark.asyncio
    async def test_a_profile_the_user_cannot_use_is_copied_to_them(self, monkeypatch):
        user = _user()
        theirs = _profile(uuid.uuid4())
        _usable(monkeypatch)
        session = _Session([theirs])

        voices = await voices_for_owner(session, user, {theirs.id})

        [copy] = session.added
        assert voices == {theirs.id: copy.id}
        assert (copy.user_id, copy.name, copy.description, copy.instructions) == (
            user.id,
            theirs.name,
            theirs.description,
            theirs.instructions,
        )
        assert session.flushed

    @pytest.mark.asyncio
    async def test_an_identical_profile_the_user_owns_is_reused(self, monkeypatch):
        user = _user()
        theirs = _profile(uuid.uuid4())
        already_mine = uuid.uuid4()
        _usable(monkeypatch)
        session = _Session([theirs], query_rows=[already_mine])

        assert await voices_for_owner(session, user, {theirs.id}) == {
            theirs.id: already_mine
        }
        assert session.added == []

    @pytest.mark.asyncio
    async def test_a_deleted_profile_is_left_out(self, monkeypatch):
        _usable(monkeypatch)
        session = _Session()

        assert await voices_for_owner(session, _user(), {OTHER}) == {}
        assert session.added == []


class TestShareOwnedVoices:
    @pytest.mark.asyncio
    async def test_shares_each_owned_profile_with_each_target(self, monkeypatch):
        owner, reader, group = _user(), uuid.uuid4(), uuid.uuid4()
        shared = []

        async def fake_ensure(_session, _cls, _col, voice_id, target):
            shared.append((voice_id, target))
            return True

        monkeypatch.setattr(brief_voices, "ensure_share", fake_ensure)
        session = _Session(query_rows=[BRIEF_VOICE])
        targets = [(reader, None), (None, group)]

        added = await share_owned_voices(session, owner, {BRIEF_VOICE, OTHER}, targets)

        assert shared == [(BRIEF_VOICE, (reader, None)), (BRIEF_VOICE, (None, group))]
        assert added == 2

    @pytest.mark.asyncio
    async def test_nothing_to_share_without_voices_or_targets(self, monkeypatch):
        async def fail(*_args):
            raise AssertionError("nothing should be shared")

        monkeypatch.setattr(brief_voices, "ensure_share", fail)
        session = _Session(query_rows=[BRIEF_VOICE])

        assert (
            await share_owned_voices(session, _user(), set(), [(uuid.uuid4(), None)])
            == 0
        )
        assert await share_owned_voices(session, _user(), {BRIEF_VOICE}, []) == 0


class TestVoiceForWriting:
    @pytest.mark.asyncio
    async def test_no_profile_means_no_voice(self):
        assert await voice_for_writing(_Session(), _user(), None) is None

    @pytest.mark.asyncio
    async def test_a_usable_profile_gives_its_instructions(self, monkeypatch):
        mine = _profile(uuid.uuid4(), instructions="Short sentences.")
        _usable(monkeypatch, mine)

        assert await voice_for_writing(_Session([mine]), _user(), mine.id) == (
            "Short sentences."
        )

    @pytest.mark.asyncio
    async def test_a_profile_not_shared_is_refused_by_name(self, monkeypatch):
        theirs = _profile(uuid.uuid4(), name="Board memo")
        _usable(monkeypatch)

        with pytest.raises(HTTPException) as err:
            await voice_for_writing(_Session([theirs]), _user(), theirs.id)

        assert err.value.status_code == 400
        assert "“Board memo”, is not shared with you" in err.value.detail

    @pytest.mark.asyncio
    async def test_a_deleted_profile_is_refused(self, monkeypatch):
        _usable(monkeypatch)

        with pytest.raises(HTTPException) as err:
            await voice_for_writing(_Session(), _user(), OTHER)

        assert err.value.status_code == 400
        assert "was deleted" in err.value.detail

    @pytest.mark.asyncio
    async def test_signed_out_cannot_write_with_a_profile(self):
        with pytest.raises(HTTPException) as err:
            await voice_for_writing(None, None, OTHER)

        assert err.value.status_code == 400
        assert "Sign in" in err.value.detail

    @pytest.mark.asyncio
    async def test_voice_text_sent_by_a_page_is_refused(self):
        with pytest.raises(HTTPException) as err:
            await voice_for_writing(_Session(), _user(), None, page_text="Plain.")

        assert err.value.detail == PAGE_OUT_OF_DATE
