"""Which group wins when a person's groups set the same Group Setting.

The order is decided by the database query in ``user_groups``, so these tests
run that query, on an in-memory SQLite database, and pass its result to the
real merges. A stubbed session would return the groups in whatever order the
test listed them and could not catch a wrong ``ORDER BY``.
"""

import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from ui.backend.auth.models import (
    Base,
    GroupDatasourceAccess,
    UserGroup,
    UserGroupMember,
)
from ui.backend.routes import summary
from ui.backend.services.assistant_settings import assistant_settings_for_groups
from ui.backend.services.brief_rules import brief_rules_for_groups
from ui.backend.services.brief_section_prompt import (
    brief_citation_check_for_groups,
    brief_section_prompt_for_groups,
)
from ui.backend.services.group_settings import (
    personal_impact_enabled,
    user_effective_settings,
    user_groups,
)

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]

# "Research" sorts after "Default", so ordering by name alone put Default first.
DEFAULT = "Default"
NAMED = "Research"


@compiles(JSONB, "sqlite")
def _jsonb_as_json(_element, _compiler, **_kw):
    """SQLite has no JSONB column type; its JSON one stores the same values."""
    return "JSON"


@pytest.fixture
def database():
    engine = create_engine("sqlite://")
    models = (UserGroup, UserGroupMember, GroupDatasourceAccess)
    Base.metadata.create_all(engine, tables=[model.__table__ for model in models])
    with Session(engine) as db:
        yield db
    engine.dispose()


@pytest.fixture
def session(database):
    """The async interface the API uses, answered by the real database."""
    return SimpleNamespace(execute=AsyncMock(side_effect=database.execute))


@pytest.fixture
def member_of(database):
    """Put one person in the given groups and return their id."""

    def _member_of(*groups):
        user_id = uuid.uuid4()
        database.add_all(groups)
        database.flush()
        database.add_all(
            UserGroupMember(user_id=user_id, group_id=group.id) for group in groups
        )
        database.flush()
        return user_id

    return _member_of


def _group(name, settings=None, *, is_default=False, summary_prompt=None):
    return UserGroup(
        name=name,
        is_default=is_default,
        search_settings=settings,
        summary_prompt=summary_prompt,
    )


def _default(settings=None, name=DEFAULT, **kwargs):
    return _group(name, settings, is_default=True, **kwargs)


class TestUserGroups:
    async def test_order_when_default_sorts_first_by_name_then_it_is_last(
        self, session, member_of
    ):
        user_id = member_of(_default(), _group("Research"), _group("Analysts"))
        groups = await user_groups(session, user_id)
        assert [group.name for group in groups] == ["Analysts", "Research", DEFAULT]

    async def test_order_when_default_is_renamed_then_it_is_still_last(
        self, session, member_of
    ):
        user_id = member_of(_default(name="All staff"), _group("Research"))
        groups = await user_groups(session, user_id)
        assert [group.name for group in groups] == ["Research", "All staff"]

    async def test_groups_when_person_is_not_a_member_then_left_out(
        self, session, member_of
    ):
        member_of(_group("Analysts"))
        user_id = member_of(_default())
        assert [g.name for g in await user_groups(session, user_id)] == [DEFAULT]


class TestEffectiveSettings:
    async def test_merge_when_default_and_named_group_differ_then_named_wins(
        self, session, member_of
    ):
        user_id = member_of(
            _default({"docSummaryPrompt": "Default prompt", "denseWeight": 0.8}),
            _group(NAMED, {"docSummaryPrompt": "Research prompt", "denseWeight": 0.3}),
        )
        assert await user_effective_settings(session, user_id) == {
            "docSummaryPrompt": "Research prompt",
            "denseWeight": 0.3,
        }

    async def test_merge_when_only_default_sets_a_key_then_default_supplies_it(
        self, session, member_of
    ):
        user_id = member_of(
            _default({"rerank": False, "denseWeight": 0.8}),
            _group(NAMED, {"denseWeight": 0.3}),
        )
        assert await user_effective_settings(session, user_id) == {
            "rerank": False,
            "denseWeight": 0.3,
        }

    async def test_merge_when_two_named_groups_differ_then_first_by_name_wins(
        self, session, member_of
    ):
        user_id = member_of(
            _group("Research", {"denseWeight": 0.3}),
            _group("Analysts", {"denseWeight": 0.5}),
            _default({"denseWeight": 0.8}),
        )
        merged = await user_effective_settings(session, user_id)
        assert merged == {"denseWeight": 0.5}

    async def test_tabs_when_both_groups_label_one_then_named_label_is_used(
        self, session, member_of
    ):
        user_id = member_of(
            _default(
                {
                    "tabs": {
                        "brief": {"enabled": True, "label": "Default label"},
                        "heatmap": {"enabled": True, "label": "Default map"},
                    }
                }
            ),
            _group(
                NAMED,
                {
                    "tabs": {
                        "brief": {"enabled": True, "label": "Research label"},
                        "heatmap": {"enabled": False, "label": None},
                    }
                },
            ),
        )
        tabs = (await user_effective_settings(session, user_id))["tabs"]
        assert tabs["brief"] == {"enabled": True, "label": "Research label"}
        # A tab still shows when any group turns it on, under that group's label.
        assert tabs["heatmap"] == {"enabled": True, "label": "Default map"}

    @pytest.mark.parametrize("named_choice", [True, False])
    async def test_personal_impact_when_groups_differ_then_named_choice_decides(
        self, session, member_of, named_choice
    ):
        user_id = member_of(
            _default({"personalEnvironmentalImpact": not named_choice}),
            _group(NAMED, {"personalEnvironmentalImpact": named_choice}),
        )
        merged = await user_effective_settings(session, user_id)
        assert personal_impact_enabled(merged) is named_choice


class TestAssistantAndBriefSettings:
    """These read the groups themselves instead of the merged settings."""

    async def test_assistant_when_groups_differ_then_named_wins(
        self, session, member_of
    ):
        user_id = member_of(
            _default({"assistant": {"answerInstructions": "Default", "searches": 9}}),
            _group(NAMED, {"assistant": {"answerInstructions": "Research"}}),
        )
        settings = assistant_settings_for_groups(await user_groups(session, user_id))
        assert settings.answerInstructions == "Research"
        assert settings.searches == 9

    async def test_assistant_default_mode_when_groups_differ_then_named_wins(
        self, session, member_of
    ):
        user_id = member_of(
            _default({"assistant": {"deepResearchByDefault": True}}),
            _group(NAMED, {"assistant": {"deepResearchByDefault": False}}),
        )
        merged = await user_effective_settings(session, user_id)
        assert merged == {"assistantDeepResearchByDefault": False}

    async def test_brief_when_groups_differ_then_named_wins(self, session, member_of):
        user_id = member_of(
            _default(
                {
                    "briefSectionPrompt": "Default prompt",
                    "briefCitationCheck": True,
                    "briefRules": {"dropUncited": False},
                }
            ),
            _group(
                NAMED,
                {
                    "briefSectionPrompt": "Research prompt",
                    "briefCitationCheck": False,
                    "briefRules": {"dropUncited": True},
                },
            ),
        )
        groups = await user_groups(session, user_id)
        assert brief_section_prompt_for_groups(groups) == "Research prompt"
        assert brief_citation_check_for_groups(groups) is False
        assert brief_rules_for_groups(groups).on("dropUncited") is True


async def test_search_summary_prompt_and_settings_when_groups_differ_then_same_group(
    session, member_of, monkeypatch
):
    """The search summary prompt has its own query, which must pick the group
    the other settings come from."""
    monkeypatch.setattr(summary, "_USER_MODULE", True)
    monkeypatch.setattr(summary, "UserGroup", UserGroup, raising=False)
    monkeypatch.setattr(summary, "UserGroupMember", UserGroupMember, raising=False)
    user_id = member_of(
        _default({"docSummaryPrompt": DEFAULT}, summary_prompt=DEFAULT),
        _group(NAMED, {"docSummaryPrompt": NAMED}, summary_prompt=NAMED),
    )
    user = SimpleNamespace(id=user_id, email="member@example.org")
    merged = await user_effective_settings(session, user_id)
    prompt = await summary._resolve_summary_prompt(user, session)
    assert prompt == merged["docSummaryPrompt"] == NAMED
