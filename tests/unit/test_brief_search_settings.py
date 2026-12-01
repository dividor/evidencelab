"""A brief's search and content settings (ui/backend/services/brief_search_settings)."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from ui.backend.auth.schemas import BriefRunCreate, BriefSurveyPrompt
from ui.backend.services import brief_citations as bc
from ui.backend.services import brief_search_settings as bss
from ui.backend.services.assistant_service import _brief_done_fields
from ui.backend.services.brief_rules import ALL_ON

pytestmark = pytest.mark.unit

DEFAULT_SECTIONS = "executive_summary,findings,conclusions,other"
FIELD_LABELS = {"country": "Country", "organization": "Organization"}


@pytest.fixture(autouse=True)
def config():
    with patch.object(
        bss, "default_section_types", return_value=DEFAULT_SECTIONS
    ), patch.object(bss, "source_fields", return_value=FIELD_LABELS):
        yield


def defaults(groups=None):
    return bss.group_defaults(groups)


def effective(saved=None, groups=None):
    return bss.effective_settings(bss.parse_search_settings(saved), defaults(groups))


class TestShape:
    def test_parse_when_none_then_no_settings(self):
        assert bss.parse_search_settings(None) is None

    def test_parse_when_valid_then_sections_in_pipeline_order(self):
        saved = bss.parse_search_settings(
            {"rerank": False, "sectionTypes": ["findings", "executive_summary"]}
        )
        assert saved.rerank is False
        assert saved.sectionTypes == ["executive_summary", "findings"]

    @pytest.mark.parametrize(
        "raw, reason",
        [
            ({"semanticHighlighting": True}, "Extra inputs"),
            ({"denseWeight": 1.5}, "less than or equal to 1"),
            ({"wideLimit": 0}, "greater than or equal to 1"),
            ({"sectionTypes": ["chapter_one"]}, "not a section type: chapter_one"),
            ({"fieldBoostFields": {"country": 0}}, "above 0 and at most 5"),
            ({"fieldBoostFields": {"bad key": 1}}, "not a field name"),
            ({"version": 2}, "unknown settings version 2"),
        ],
    )
    def test_parse_when_invalid_then_readable_reason(self, raw, reason):
        with pytest.raises(ValueError) as err:
            bss.parse_search_settings(raw)
        assert "Search settings are not valid" in str(err.value)
        assert reason in str(err.value)

    def test_save_when_invalid_then_422(self):
        with pytest.raises(HTTPException) as err:
            bss.validate_saved_search_settings({"minChunkSize": -1})
        assert err.value.status_code == 422

    def test_save_when_absent_then_accepted(self):
        bss.validate_saved_search_settings(None)


class TestDefaults:
    def test_defaults_when_no_group_settings_then_system_defaults(self):
        d = defaults()
        assert d["denseWeight"] == 0.8
        assert d["rerank"] is True
        assert d["fieldBoostFields"] == {"country": 1.0, "organization": 0.5}
        assert d["sectionTypes"] == [
            "executive_summary",
            "findings",
            "conclusions",
            "other",
        ]
        assert d["minChunkSize"] == 100

    def test_defaults_when_group_overrides_then_they_win(self):
        d = defaults(
            {
                "rerank": False,
                "wideSearch": True,
                "wideGroupSize": 10,
                "sectionTypes": "findings,conclusions",
                "fieldBoostFields": "country:1",
                # Not a research setting: ignored here.
                "semanticHighlighting": False,
            }
        )
        assert d["rerank"] is False
        assert d["wideSearch"] is True and d["wideGroupSize"] == 10
        assert d["sectionTypes"] == ["findings", "conclusions"]
        assert d["fieldBoostFields"] == {"country": 1.0}
        assert "semanticHighlighting" not in d

    def test_effective_when_brief_saves_some_then_rest_from_defaults(self):
        e = effective({"rerank": False}, {"wideSearch": True})
        assert e["rerank"] is False
        assert e["wideSearch"] is True
        assert e["denseWeight"] == 0.8

    def test_effective_when_nothing_saved_then_group_defaults(self):
        assert effective(None, {"rerank": False}) == defaults({"rerank": False})


class TestSearchKwargs:
    def test_kwargs_when_settings_then_research_search_names(self):
        kwargs = bss.search_kwargs(effective({"sectionTypes": ["findings"]}))
        assert kwargs["section_types"] == ["findings"]
        assert kwargs["field_boost_enabled"] is True
        assert kwargs["field_boost_fields"] == {"country": 1.0, "organization": 0.5}
        assert kwargs["dense_weight"] == 0.8
        assert "rerank" not in kwargs

    def test_kwargs_when_all_sections_then_empty_list_searches_all(self):
        assert bss.search_kwargs(effective({"sectionTypes": []}))["section_types"] == []


class TestLabels:
    def labels(self, saved, groups=None):
        return bss.setting_labels(effective(saved, groups), defaults(groups), "wfp")

    def test_labels_when_all_defaults_then_none(self):
        assert self.labels({}) == []

    def test_labels_when_changed_then_plain_words_with_search_page_names(self):
        labels = self.labels(
            {
                "denseWeight": 0.5,
                "keywordBoostShortQueries": False,
                "rerank": False,
                "recencyBoost": True,
                "recencyWeight": 0.3,
                "recencyScaleDays": 730,
                "fieldBoostFields": {"country": 2},
                "wideSearch": True,
                "wideGroupSize": 3,
                "wideLimit": 40,
                "minChunkSize": 300,
                "sectionTypes": ["findings", "conclusions"],
            }
        )
        assert labels == [
            "Search Mode: 50% semantic",
            "Keyword Boost Short Queries: off",
            "Reranker: off",
            "Boost Recent Reports: weight 0.3, over 2 years",
            "Field Level Boosting: Country 2",
            "Wide Search: 40 documents, up to 3 results each",
            "Min Chunk Size: 300 characters",
            "Sections: Findings, Conclusions",
        ]

    def test_labels_when_switched_off_or_all_sections_then_says_so(self):
        groups = {"recencyBoost": True, "wideSearch": True}
        labels = self.labels(
            {
                "recencyBoost": False,
                "wideSearch": False,
                "fieldBoost": False,
                "sectionTypes": [],
            },
            groups,
        )
        assert labels == [
            "Boost Recent Reports: off",
            "Field Level Boosting: off",
            "Wide Search: off",
            "Sections: all",
        ]

    def test_labels_when_same_as_group_default_then_not_listed(self):
        assert self.labels({"rerank": False}, {"rerank": False}) == []

    def test_labels_when_scale_in_months_or_days_then_readable(self):
        assert self.labels({"recencyBoost": True, "recencyScaleDays": 180}) == [
            "Boost Recent Reports: weight 0.15, over 6 months"
        ]
        assert self.labels({"recencyBoost": True, "recencyScaleDays": 400}) == [
            "Boost Recent Reports: weight 0.15, over 400 days"
        ]


class TestOtherSettings:
    def content(self, run_settings):
        run = {"id": "r1", "mode": "generate"}
        if run_settings is not None:
            run["searchSettings"] = run_settings
        return {"sections": [{"id": "s1", "currentRunId": "r1", "runs": [run]}]}

    def test_flag_when_run_recorded_no_settings_then_not_flagged(self):
        assert bss.sections_with_other_settings(self.content(None), effective()) == []

    def test_flag_when_run_used_the_same_settings_then_not_flagged(self):
        current = effective({"rerank": False})
        assert bss.sections_with_other_settings(self.content(current), current) == []

    def test_flag_when_run_used_other_settings_then_flagged(self):
        used = effective({"rerank": False})
        assert bss.sections_with_other_settings(self.content(used), effective()) == [
            "s1"
        ]

    def test_flag_when_recorded_settings_unreadable_then_flagged(self):
        content = self.content({"wideLimit": 0})
        assert bss.sections_with_other_settings(content, effective()) == ["s1"]


class TestRunAndDone:
    def test_done_when_brief_settings_then_reported(self):
        used = effective({"rerank": False})
        done = _brief_done_fields(True, ALL_ON, None, used)
        assert done["briefSearchSettings"] == used

    def test_done_when_no_brief_settings_then_left_out(self):
        assert "briefSearchSettings" not in _brief_done_fields(True, ALL_ON, None, None)

    def test_run_when_settings_then_kept_with_the_run(self):
        used = effective({"rerank": False})
        run = BriefRunCreate(
            mode="generate", content="Text.", sources=[], search_settings=used
        )
        content = {
            "citationsVersion": 2,
            "title": "Brief",
            "referenceGrouping": "passage",
            "sources": [],
            "sections": [{"id": "s1", "title": "One", "level": 1, "status": "pending"}],
        }
        bc.record_run(content, "s1", run.to_run(), now_ms=1)
        assert bc.find_section(content, "s1")["runs"][0]["searchSettings"] == used

    def test_run_when_settings_invalid_then_refused(self):
        with pytest.raises(ValueError):
            BriefRunCreate(
                mode="generate", content="Text.", search_settings={"wideLimit": 0}
            )


class TestResearchRoute:
    @pytest.fixture(autouse=True)
    def user_module(self, monkeypatch):
        from ui.backend.auth.models import Brief
        from ui.backend.routes import assistant

        monkeypatch.setattr(assistant, "_USER_MODULE", True)
        monkeypatch.setattr(assistant, "Brief", Brief, raising=False)
        monkeypatch.setattr(
            assistant,
            "user_effective_settings",
            AsyncMock(return_value={"wideSearch": True}),
        )
        return assistant

    def body(self, **kw):
        from ui.backend.auth.schemas import AssistantChatRequest

        return AssistantChatRequest(query="School feeding", data_source="wfp", **kw)

    def section(self):
        from ui.backend.auth.schemas import BriefOutlineSection, BriefSectionPrompt

        return BriefSectionPrompt(
            outline=[BriefOutlineSection(title="School feeding")], current=0
        )

    async def settings_for(self, module, body, settings_column):
        user = MagicMock(id=uuid.uuid4())
        result = MagicMock()
        result.first.return_value = (user.id, "wfp", None, settings_column)
        session = MagicMock()
        session.execute = AsyncMock(return_value=result)
        stored = await module._stored_research(body, user, session)
        return await module._brief_search_settings(body, stored, user, session)

    @pytest.mark.asyncio
    async def test_route_when_not_a_brief_request_then_page_settings_kept(
        self, user_module
    ):
        assert await self.settings_for(user_module, self.body(), None) is None

    @pytest.mark.asyncio
    async def test_route_when_section_of_saved_brief_then_its_settings_over_group(
        self, user_module
    ):
        body = self.body(brief_section=self.section(), brief_id=uuid.uuid4())
        settings = await self.settings_for(user_module, body, {"rerank": False})
        assert settings["rerank"] is False
        # The owner's group default fills what the brief didn't save.
        assert settings["wideSearch"] is True

    @pytest.mark.asyncio
    async def test_route_when_saved_brief_has_no_settings_then_group_defaults(
        self, user_module
    ):
        body = self.body(brief_section=self.section(), brief_id=uuid.uuid4())
        settings = await self.settings_for(user_module, body, None)
        assert settings == defaults({"wideSearch": True})

    @pytest.mark.asyncio
    async def test_route_when_stored_settings_invalid_then_409(self, user_module):
        body = self.body(brief_section=self.section(), brief_id=uuid.uuid4())
        with pytest.raises(HTTPException) as err:
            await self.settings_for(user_module, body, {"wideLimit": 0})
        assert err.value.status_code == 409

    @pytest.mark.asyncio
    async def test_route_when_survey_carries_settings_then_used(self, user_module):
        body = self.body(
            brief_survey=BriefSurveyPrompt(
                topic="Benin", search_settings={"sectionTypes": ["findings"]}
            )
        )
        settings = await self.settings_for(user_module, body, None)
        assert settings["sectionTypes"] == ["findings"]

    @pytest.mark.asyncio
    async def test_route_when_survey_settings_invalid_then_422(self, user_module):
        body = self.body(
            brief_survey=BriefSurveyPrompt(topic="Benin", search_settings={"rerank": 3})
        )
        with pytest.raises(HTTPException) as err:
            await self.settings_for(user_module, body, None)
        assert err.value.status_code == 422

    def test_merge_when_brief_settings_then_they_replace_the_page_ones(
        self, user_module
    ):
        page = {
            "dense_weight": 0.2,
            "embedding_model": "titan",
            "published_after": "2024-01-01",
        }
        kwargs, reranker = user_module._with_brief_settings(
            page, "jina", effective({"rerank": False})
        )
        assert kwargs["dense_weight"] == 0.8
        assert kwargs["embedding_model"] == "titan"
        assert kwargs["published_after"] == "2024-01-01"
        assert reranker is None

    def test_merge_when_brief_reranks_then_page_reranker_kept(self, user_module):
        _, reranker = user_module._with_brief_settings(None, "jina", effective())
        assert reranker == "jina"

    def test_merge_when_not_a_brief_then_page_settings_unchanged(self, user_module):
        assert user_module._with_brief_settings({"a": 1}, "jina", None) == (
            {"a": 1},
            "jina",
        )


class TestBriefRoutes:
    def brief(self, content):
        brief = MagicMock()
        brief.content = content
        brief.data_source = "wfp"
        brief.user_id = uuid.uuid4()
        return brief

    @pytest.fixture(autouse=True)
    def owner_groups(self, monkeypatch):
        from ui.backend.routes import brief_central

        monkeypatch.setattr(
            brief_central,
            "user_effective_settings",
            AsyncMock(return_value={"rerank": False}),
        )
        return brief_central

    @pytest.mark.asyncio
    async def test_read_when_settings_saved_then_effective_and_changed_labels(
        self, owner_groups
    ):
        from ui.backend.services.brief_sources import SourceFiltersCheck

        check = await owner_groups._search_settings_check(
            MagicMock(),
            self.brief({"searchSettings": {"sectionTypes": ["findings"]}}),
            SourceFiltersCheck(),
        )
        assert check.effective["rerank"] is False
        assert check.effective["sectionTypes"] == ["findings"]
        # The owner's group turns the reranker off, so that isn't listed.
        assert check.labels == ["Sections: Findings"]

    @pytest.mark.asyncio
    async def test_read_when_settings_unreadable_then_a_problem_research_refuses(
        self, owner_groups
    ):
        from ui.backend.services.brief_sources import SourceFiltersCheck

        sources = SourceFiltersCheck()
        check = await owner_groups._search_settings_check(
            MagicMock(), self.brief({"searchSettings": {"wideLimit": 0}}), sources
        )
        assert check.labels == []
        assert sources.problems[0]["field"] == ""
        assert "Search settings are not valid" in sources.problems[0]["message"]

    @pytest.mark.asyncio
    async def test_describe_when_new_brief_settings_then_labels(self, owner_groups):
        from ui.backend.auth.schemas import BriefSearchSettingsDescribe

        session = MagicMock()
        session.close = AsyncMock()
        with patch.object(owner_groups, "validate_data_source", return_value="wfp"):
            answer = await owner_groups.describe_search_settings.__wrapped__(
                BriefSearchSettingsDescribe(
                    data_source="wfp", search_settings={"rerank": True}
                ),
                MagicMock(),
                MagicMock(id=uuid.uuid4()),
                session,
            )
        assert answer.labels == ["Reranker: on"]

    @pytest.mark.asyncio
    async def test_describe_when_invalid_then_422(self, owner_groups):
        from ui.backend.auth.schemas import BriefSearchSettingsDescribe

        with patch.object(owner_groups, "validate_data_source", return_value="wfp"):
            with pytest.raises(HTTPException) as err:
                await owner_groups.describe_search_settings.__wrapped__(
                    BriefSearchSettingsDescribe(
                        data_source="wfp", search_settings={"wideLimit": 0}
                    ),
                    MagicMock(),
                    MagicMock(id=uuid.uuid4()),
                    MagicMock(),
                )
        assert err.value.status_code == 422
