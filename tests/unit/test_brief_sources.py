"""A brief's sources: the search filters every section's research is limited to."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from ui.backend.auth.schemas import BriefRunCreate
from ui.backend.services import brief_citations as bc
from ui.backend.services import brief_sources as bs
from ui.backend.services.assistant_graph import SearchTracker
from ui.backend.services.assistant_service import _brief_done_fields
from ui.backend.services.brief_rules import ALL_ON

pytestmark = pytest.mark.unit

FIELDS = {
    "organization": "Organization",
    "title": "Document Title",
    "published_year": "Year Published",
    "country": "Country",
}
TAXONOMY = {"tag_sdg": "SDGs"}


@pytest.fixture(autouse=True)
def config_fields():
    with patch.object(
        bs, "get_default_filter_fields", return_value=FIELDS
    ), patch.object(bs, "get_taxonomy_filter_fields", return_value=TAXONOMY):
        yield


def parsed(raw):
    return bs.parse_source_filters(raw)


class TestShape:
    def test_parse_when_none_or_empty_then_no_sources(self):
        assert parsed(None) is None
        assert parsed({"version": 1, "values": {}, "ranges": {}}) is None

    def test_parse_when_values_and_range_then_kept(self):
        f = parsed(
            {"values": {"country": ["Benin"]}, "ranges": {"src_budget": {"min": 5}}}
        )
        assert f.values == {"country": ["Benin"]}
        assert f.ranges["src_budget"].min == 5
        assert f.fields() == frozenset({"country", "src_budget"})

    @pytest.mark.parametrize(
        "raw, reason",
        [
            ({"version": 2}, "unknown sources version"),
            ({"values": {"country": []}}, "choose at least one value"),
            ({"values": {"country": ["  "]}}, "values must be 1 to"),
            ({"values": {"bad key": ["x"]}}, "not a filter field name"),
            ({"ranges": {"src_x": {}}}, "a range needs a minimum"),
            ({"ranges": {"src_x": {"min": 5, "max": 1}}}, "minimum is above"),
            (
                {"values": {"country": ["a"]}, "ranges": {"country": {"min": 1}}},
                "either",
            ),
            ({"values": {"country": ["a"]}, "extra": 1}, "Extra inputs"),
        ],
    )
    def test_parse_when_malformed_then_readable_error(self, raw, reason):
        with pytest.raises(ValueError, match=reason):
            parsed(raw)

    def test_parse_when_too_many_fields_then_refused(self):
        raw = {"values": {f"src_f{i}": ["x"] for i in range(bs.MAX_FIELDS + 1)}}
        with pytest.raises(ValueError, match="at most"):
            parsed(raw)


class TestCheck:
    def test_check_when_known_fields_then_labels_from_config(self):
        f = parsed(
            {
                "values": {
                    "country": ["Benin", "Togo"],
                    "published_year": ["2024", "2022", "2023"],
                },
                "ranges": {"tag_sdg": {"max": 4}},
            }
        )
        check = bs.check_source_filters(f, "wfp")
        assert check.problems == []
        assert check.labels == [
            "Country: Benin, Togo",
            "Year Published: 2022–2024",
            "SDGs: up to 4",
        ]

    def test_check_when_years_have_a_gap_then_listed(self):
        f = parsed({"values": {"published_year": ["2020", "2022", "2023"]}})
        assert bs.check_source_filters(f, "wfp").labels == [
            "Year Published: 2020, 2022, 2023"
        ]

    def test_check_when_field_dropped_from_config_then_problem_names_it(self):
        f = parsed({"values": {"region": ["West Africa"], "country": ["Benin"]}})
        check = bs.check_source_filters(f, "wfp")
        assert check.problems == [
            {
                "field": "region",
                "message": '"region" is no longer a filter in this library. '
                "Remove it, or pick another field.",
            }
        ]
        assert "region: West Africa" in check.labels

    def test_check_when_title_then_not_a_source_field(self):
        f = parsed({"values": {"title": ["Benin"]}})
        assert bs.check_source_filters(f, "wfp").problems[0]["field"] == "title"

    def test_check_when_range_both_ends_then_span(self):
        f = parsed({"ranges": {"tag_sdg": {"min": 2, "max": 5.5}}})
        assert bs.check_source_filters(f, "wfp").labels == ["SDGs: 2–5.5"]


class TestSave:
    def test_save_when_new_unknown_field_then_422(self):
        with pytest.raises(HTTPException) as err:
            bs.validate_saved_source_filters({"values": {"region": ["x"]}}, None, "wfp")
        assert err.value.status_code == 422
        assert '"region"' in err.value.detail

    def test_save_when_field_kept_from_before_then_allowed(self):
        old = {"values": {"region": ["x"]}}
        new = {"values": {"region": ["x"], "country": ["Benin"]}}
        bs.validate_saved_source_filters(new, old, "wfp")

    def test_save_when_malformed_then_422(self):
        with pytest.raises(HTTPException) as err:
            bs.validate_saved_source_filters({"values": {"country": []}}, None, "wfp")
        assert err.value.status_code == 422

    def test_save_when_cleared_then_allowed(self):
        bs.validate_saved_source_filters(
            None, {"values": {"country": ["Benin"]}}, "wfp"
        )


class TestPrepare:
    def test_search_filters_when_values_and_ranges_then_search_form(self):
        f = parsed(
            {"values": {"country": ["Benin"]}, "ranges": {"tag_sdg": {"min": 2}}}
        )
        assert bs.search_filters(f) == {"country": ["Benin"], "tag_sdg_min": 2.0}

    def test_prepare_when_none_then_none(self):
        assert bs.prepare_source_filters(None, "wfp", MagicMock(), MagicMock()) is None

    def test_prepare_when_problem_then_raises(self):
        f = parsed({"values": {"region": ["x"]}})
        with pytest.raises(bs.SourceFiltersProblem, match="no longer a filter"):
            bs.prepare_source_filters(f, "wfp", MagicMock(), MagicMock())

    def test_prepare_when_valid_then_resolved_like_search(self):
        f = parsed({"values": {"country": ["Benin"]}})
        db, pg = MagicMock(), MagicMock()

        def resolve(filters, db_arg, pg_arg, source):
            assert (db_arg, pg_arg, source) == (db, pg, "wfp")
            filters["country"] = ["Benin", "Benin; Togo"]

        with patch(
            "ui.backend.services.filter_resolution.resolve_chunk_search_filters",
            side_effect=resolve,
        ):
            prepared = bs.prepare_source_filters(f, "wfp", db, pg)
        assert prepared.filters == {"country": ["Benin", "Benin; Togo"]}
        assert prepared.fields == frozenset({"country"})
        assert prepared.labels == ("Country: Benin",)

    def test_prepare_when_range_field_not_numeric_then_raises(self):
        f = parsed({"ranges": {"tag_sdg": {"min": 2}}})
        with patch.object(bs, "numeric_range_fields", return_value=frozenset()):
            with pytest.raises(
                bs.SourceFiltersProblem, match="no longer holds numbers"
            ):
                bs.prepare_source_filters(f, "wfp", MagicMock(), MagicMock())

    def test_prepare_when_range_field_numeric_then_bounds_kept(self):
        f = parsed({"ranges": {"tag_sdg": {"min": 2}}})
        with patch.object(
            bs, "numeric_range_fields", return_value=frozenset({"tag_sdg"})
        ), patch("ui.backend.services.filter_resolution.resolve_chunk_search_filters"):
            prepared = bs.prepare_source_filters(f, "wfp", MagicMock(), MagicMock())
        assert prepared.filters == {"tag_sdg_min": 2.0}


class TestOtherSources:
    def content(self, run_labels):
        run = {"id": "r1", "mode": "generate"}
        if run_labels is not None:
            run["sourceFilters"] = run_labels
        return {
            "sections": [
                {"id": "s1", "currentRunId": "r1", "runs": [run]},
                {"id": "s2", "currentRunId": None, "runs": []},
            ]
        }

    def test_other_sources_when_run_matches_then_none(self):
        content = self.content(["Country: Benin"])
        assert bs.sections_with_other_sources(content, ["Country: Benin"]) == []

    def test_other_sources_when_run_differs_then_section_listed(self):
        content = self.content(["Country: Togo"])
        assert bs.sections_with_other_sources(content, ["Country: Benin"]) == ["s1"]

    def test_other_sources_when_older_run_and_new_sources_then_listed(self):
        content = self.content(None)
        assert bs.sections_with_other_sources(content, ["Country: Benin"]) == ["s1"]
        assert bs.sections_with_other_sources(content, []) == []


class TestRunAndDone:
    def test_run_when_source_filters_then_recorded(self):
        run = BriefRunCreate(
            mode="generate", content="Text [1]", source_filters=["Country: Benin"]
        ).to_run()
        assert run["sourceFilters"] == ["Country: Benin"]

    def test_run_when_no_source_filters_then_not_recorded(self):
        run = BriefRunCreate(
            mode="generate", content="Text", source_filters=[]
        ).to_run()
        assert "sourceFilters" not in run

    def test_done_when_sources_then_labels_reported(self):
        prepared = bs.PreparedSourceFilters(
            filters={"country": ["Benin"]},
            fields=frozenset({"country"}),
            labels=("Country: Benin",),
        )
        done = _brief_done_fields(True, ALL_ON, prepared, None)
        assert done == {
            "section_written": True,
            "briefRulesOff": [],
            "briefSourceFilters": ["Country: Benin"],
        }
        assert _brief_done_fields(False, ALL_ON, None, None)["briefSourceFilters"] == []

    def test_done_when_section_not_written_then_reason_reported(self):
        reason = "Nothing was written: the search found no passages for this section."
        done = _brief_done_fields(False, ALL_ON, None, None, reason)
        assert done["section_unwritten_reason"] == reason
        # A written section, or one whose reason isn't known, carries none.
        assert "section_unwritten_reason" not in _brief_done_fields(
            True, ALL_ON, None, None, reason
        )
        assert "section_unwritten_reason" not in _brief_done_fields(
            False, ALL_ON, None, None
        )

    def test_saved_run_when_written_with_the_brief_sources_then_not_flagged(self):
        labels = ["Country: Benin"]
        content = {
            "citationsVersion": 2,
            "title": "Brief",
            "referenceGrouping": "passage",
            "sources": [],
            "sections": [{"id": "s1", "title": "S1", "level": 1, "status": "pending"}],
        }
        run = BriefRunCreate(
            mode="generate", content="Text.", sources=[], source_filters=labels
        ).to_run()
        bc.record_run(content, "s1", run, now_ms=1)
        assert bs.sections_with_other_sources(content, labels) == []
        assert bs.sections_with_other_sources(content, ["Country: Togo"]) == ["s1"]


class TestResearchSearch:
    def tracker(self, sources=None, boost=True):
        settings = (
            {"field_boost_enabled": True, "field_boost_fields": {"country": 1.0}}
            if boost
            else {}
        )
        return SearchTracker("wfp", None, settings, None, sources)

    def run_search(self, tracker, narrowing):
        calls = []

        def fake_search(**kwargs):
            calls.append(kwargs.get("filters"))
            return []

        with patch(
            "ui.backend.services.assistant_graph.search_chunks", side_effect=fake_search
        ), patch(
            "ui.backend.services.search_models.exclusive_candidate_filters",
            return_value=narrowing,
        ), patch.object(
            SearchTracker, "_resolve_known_values", return_value={}
        ), patch.object(
            SearchTracker, "_enrich_from_postgres"
        ), patch.object(
            SearchTracker, "_enrich_doc_links"
        ):
            tracker.search("school feeding in Togo")
        return calls

    def test_search_when_sources_then_every_search_limited(self):
        sources = bs.PreparedSourceFilters(
            filters={"country": ["Benin"], "doc_id": "a,b"},
            fields=frozenset({"country"}),
            labels=("Country: Benin",),
        )
        calls = self.run_search(
            self.tracker(sources), {"country": ["Togo"], "organization": ["WFP"]}
        )
        # The query names Togo, but the brief chose Benin: country stays Benin;
        # the narrowed search keeps the sources and adds the other field.
        assert calls == [
            {"country": ["Benin"], "doc_id": "a,b"},
            {"country": ["Benin"], "doc_id": "a,b", "organization": ["WFP"]},
        ]

    def test_search_when_narrowing_only_on_chosen_field_then_one_search(self):
        sources = bs.PreparedSourceFilters(
            filters={"country": ["Benin"]},
            fields=frozenset({"country"}),
            labels=("Country: Benin",),
        )
        calls = self.run_search(self.tracker(sources), {"country": ["Togo"]})
        assert calls == [{"country": ["Benin"]}]

    def test_search_when_no_sources_then_unchanged(self):
        calls = self.run_search(self.tracker(None), {"country": ["Togo"]})
        assert calls == [None, {"country": ["Togo"]}]


class TestAssistantRoute:
    """The assistant route decides a Brief request's sources on the server."""

    def body(self, **kw):
        from ui.backend.auth.schemas import AssistantChatRequest

        return AssistantChatRequest(query="School feeding", data_source="wfp", **kw)

    def section(self):
        from ui.backend.auth.schemas import BriefOutlineSection, BriefSectionPrompt

        return BriefSectionPrompt(
            outline=[BriefOutlineSection(title="School feeding")], current=0
        )

    @staticmethod
    async def filters_for(module, body, user, session):
        """What the chat route does: read the stored brief, then its sources."""
        stored = await module._stored_research(body, user, session)
        return await module._brief_source_filters(body, stored)

    def session_returning(self, row):
        from unittest.mock import AsyncMock

        result = MagicMock()
        result.first.return_value = row
        session = MagicMock()
        session.execute = AsyncMock(return_value=result)
        return session

    @pytest.fixture(autouse=True)
    def user_module(self, monkeypatch):
        from ui.backend.auth.models import Brief
        from ui.backend.routes import assistant

        monkeypatch.setattr(assistant, "_USER_MODULE", True)
        monkeypatch.setattr(assistant, "Brief", Brief, raising=False)
        monkeypatch.setattr(assistant, "get_db_for_source", lambda s: "db")
        monkeypatch.setattr(assistant, "get_pg_for_source", lambda s: "pg")
        return assistant

    @pytest.mark.asyncio
    async def test_route_when_not_a_brief_request_then_no_sources(self, user_module):
        assert (
            await self.filters_for(user_module, self.body(), MagicMock(), None) is None
        )

    @pytest.mark.asyncio
    async def test_route_when_brief_not_owned_then_404(self, user_module):
        import uuid

        user = MagicMock(id=uuid.uuid4())
        body = self.body(brief_section=self.section(), brief_id=uuid.uuid4())
        session = self.session_returning(
            (uuid.uuid4(), "wfp", {"values": {"country": ["Benin"]}}, None)
        )
        with pytest.raises(HTTPException) as err:
            await self.filters_for(user_module, body, user, session)
        assert err.value.status_code == 404

    @pytest.mark.asyncio
    async def test_route_when_brief_of_another_library_then_400(self, user_module):
        import uuid

        user = MagicMock(id=uuid.uuid4())
        body = self.body(brief_section=self.section(), brief_id=uuid.uuid4())
        session = self.session_returning((user.id, "uneg", None, None))
        with pytest.raises(HTTPException) as err:
            await self.filters_for(user_module, body, user, session)
        assert err.value.status_code == 400

    @pytest.mark.asyncio
    async def test_route_when_stored_field_dropped_then_409(self, user_module):
        import uuid

        user = MagicMock(id=uuid.uuid4())
        body = self.body(brief_section=self.section(), brief_id=uuid.uuid4())
        session = self.session_returning(
            (user.id, "wfp", {"values": {"region": ["West"]}}, None)
        )
        with pytest.raises(HTTPException) as err:
            await self.filters_for(user_module, body, user, session)
        assert err.value.status_code == 409
        assert "no longer a filter" in err.value.detail

    @pytest.mark.asyncio
    async def test_route_when_stored_sources_then_prepared_from_the_brief(
        self, user_module
    ):
        import uuid

        user = MagicMock(id=uuid.uuid4())
        body = self.body(brief_section=self.section(), brief_id=uuid.uuid4())
        session = self.session_returning(
            (user.id, "wfp", {"values": {"country": ["Benin"]}}, None)
        )
        with patch(
            "ui.backend.services.filter_resolution.resolve_chunk_search_filters"
        ):
            prepared = await self.filters_for(user_module, body, user, session)
        assert prepared.labels == ("Country: Benin",)
        assert prepared.filters == {"country": ["Benin"]}

    @pytest.mark.asyncio
    async def test_route_when_survey_names_unknown_field_then_422(self, user_module):
        from ui.backend.auth.schemas import BriefSurveyPrompt

        body = self.body(
            brief_survey=BriefSurveyPrompt(
                topic="Benin", source_filters={"values": {"region": ["West"]}}
            )
        )
        with pytest.raises(HTTPException) as err:
            await self.filters_for(user_module, body, None, None)
        assert err.value.status_code == 422

    @pytest.mark.asyncio
    async def test_route_when_survey_has_sources_then_prepared(self, user_module):
        from ui.backend.auth.schemas import BriefSurveyPrompt

        body = self.body(
            brief_survey=BriefSurveyPrompt(
                topic="Benin", source_filters={"values": {"country": ["Benin"]}}
            )
        )
        with patch(
            "ui.backend.services.filter_resolution.resolve_chunk_search_filters"
        ):
            prepared = await self.filters_for(user_module, body, None, None)
        assert prepared.fields == frozenset({"country"})


class TestMatchingDocuments:
    def test_count_when_filters_then_same_filters_as_docsearch(self):
        from ui.backend.routes import search

        db = MagicMock()
        db.documents_collection = "documents_wfp"
        db.client.count.side_effect = [MagicMock(count=4), MagicMock(count=332)]
        with patch.object(
            search, "_get_indexed_doc_ids", return_value=["a", "b"]
        ), patch.object(search, "resolve_docsearch_filters") as resolve, patch.object(
            search,
            "_build_docsearch_filters",
            side_effect=lambda q, f, ids, d: ("filter", dict(f)),
        ), patch.object(
            search, "exclude_hidden", side_effect=lambda f: f
        ):
            counts = search.count_matching_documents(
                core_filters={"country": ["Benin"]}, source="wfp", db=db, pg=MagicMock()
            )
        assert counts == (4, 332)
        assert resolve.call_args.args[0] == {"country": ["Benin"]}
        first, second = db.client.count.call_args_list
        assert first.kwargs["count_filter"] == ("filter", {"country": ["Benin"]})
        assert second.kwargs["count_filter"] == ("filter", {})

    def test_count_when_nothing_indexed_then_zero(self):
        from ui.backend.routes import search

        with patch.object(search, "_get_indexed_doc_ids", return_value=[]):
            assert search.count_matching_documents(
                core_filters={}, source="wfp", db=MagicMock(), pg=MagicMock()
            ) == (0, 0)


class TestBriefRead:
    def brief(self, content):
        brief = MagicMock()
        brief.content = content
        brief.data_source = "wfp"
        return brief

    def test_read_when_sources_then_labels(self):
        from ui.backend.routes.brief_central import _source_filters_check

        check = _source_filters_check(
            self.brief({"sourceFilters": {"values": {"country": ["Benin"]}}})
        )
        assert check.labels == ["Country: Benin"]
        assert check.problems == []

    def test_read_when_malformed_then_one_problem_without_a_field(self):
        from ui.backend.routes.brief_central import _source_filters_check

        check = _source_filters_check(
            self.brief({"sourceFilters": {"values": {"country": []}}})
        )
        assert check.problems[0]["field"] == ""
        assert "choose at least one value" in check.problems[0]["message"]

    def test_read_when_no_sources_then_nothing(self):
        from ui.backend.routes.brief_central import _source_filters_check

        check = _source_filters_check(self.brief({}))
        assert check.labels == [] and check.problems == []
