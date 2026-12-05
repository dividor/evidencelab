"""
Unit tests for /docsearch endpoint and helper functions.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest
from fastapi import Request
from qdrant_client.http import models as qmodels

from ui.backend.routes.search import (
    _build_docsearch_filters,
    _build_metadata_filter_condition,
    _format_document_result,
    _get_indexed_doc_ids,
    docsearch,
)
from ui.backend.services.filter_resolution import (
    convert_src_fields_to_doc_ids,
    resolve_pg_filter_fields,
)


class FakeDB:
    """Fake database for testing."""

    def __init__(self, scroll_results=None):
        self.scroll_results = scroll_results or []
        self.documents_collection = "documents_uneg"
        self._scroll_calls = []

    def _search_conditions(self, query):
        """Mock search conditions."""
        from qdrant_client.http import models as qmodels

        return [
            qmodels.FieldCondition(
                key="map_title", match=qmodels.MatchText(text=query)
            ),
            qmodels.FieldCondition(
                key="sys_full_summary", match=qmodels.MatchText(text=query)
            ),
        ]

    def _scroll_documents(self, query_filter, end_idx):
        """Mock scroll documents."""
        self._scroll_calls.append({"filter": query_filter, "end_idx": end_idx})
        return self.scroll_results[:end_idx]

    def facet_documents(self, key, filter_conditions=None, limit=10, exact=False):
        """Mock facet values (no "; "-joined payload values by default)."""
        return {}

    def indexed_payload_keys(self, collection_name):
        """Mock payload indexes: the core map_* fields are faceted."""
        return {"map_organization", "map_document_type", "map_country", "map_theme"}


def create_fake_document(doc_id, title, organization, year, summary="Test summary"):
    """Helper to create fake document points."""
    return SimpleNamespace(
        id=doc_id,
        payload={
            "map_title": title,
            "map_organization": organization,
            "map_published_year": year,
            "sys_full_summary": summary,
        },
    )


@pytest.fixture
def mock_pg():
    """Create a mock Postgres client."""
    mock = MagicMock()
    # By default, return all document IDs as indexed
    mock.fetch_indexed_doc_ids.return_value = ["1", "2", "3"]
    mock.fetch_docs.return_value = {}
    return mock


@pytest.mark.asyncio
async def test_docsearch_empty_query_with_filters(mock_pg):
    """Test docsearch with empty query and filters returns filtered documents."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document("1", "Report 2023", "UNICEF", "2023"),
            create_fake_document("2", "Study 2023", "WHO", "2023"),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["1", "2"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                # Mock threadpool to directly call the function
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=10,
                    organization=None,
                    title=None,
                    published_year="2023",
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.total == 2
    assert len(result.results) == 2
    assert result.results[0].title == "Report 2023"
    assert result.results[1].title == "Study 2023"
    assert result.query == ""


@pytest.mark.asyncio
async def test_docsearch_with_query_searches_title_and_summary(mock_pg):
    """Test docsearch with query searches in title and summary fields."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document("1", "Education Report", "UNICEF", "2023"),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["1"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="education",
                    limit=10,
                    organization=None,
                    title=None,
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.total == 1
    assert len(result.results) == 1
    assert "education" in result.results[0].title.lower()
    # Verify _search_conditions was called with the query
    assert len(fake_db._scroll_calls) == 1


@pytest.mark.asyncio
async def test_docsearch_respects_limit(mock_pg):
    """Test docsearch respects the limit parameter."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document("1", "Doc 1", "Org A", "2023"),
            create_fake_document("2", "Doc 2", "Org B", "2023"),
            create_fake_document("3", "Doc 3", "Org C", "2023"),
            create_fake_document("4", "Doc 4", "Org D", "2023"),
            create_fake_document("5", "Doc 5", "Org E", "2023"),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["1", "2", "3", "4", "5"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=3,
                    organization=None,
                    title=None,
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.total == 3
    assert len(result.results) == 3
    assert fake_db._scroll_calls[0]["end_idx"] == 3


@pytest.mark.asyncio
async def test_docsearch_with_taxonomy_filters(mock_pg):
    """Test docsearch accepts taxonomy filters from query params."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document("1", "SDG Report", "UNICEF", "2023"),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["1"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {"tag_sdg": "sdg4", "tag_theme": "education"}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=10,
                    organization=None,
                    title=None,
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.total == 1
    # Verify scroll was called (taxonomy filters should be included)
    assert len(fake_db._scroll_calls) == 1


@pytest.mark.asyncio
async def test_docsearch_with_organization_filter(mock_pg):
    """Test docsearch filters by organization."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document("1", "UNICEF Report", "UNICEF", "2023"),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["1"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=10,
                    organization="UNICEF",
                    title=None,
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.total == 1
    assert result.results[0].organization == "UNICEF"


@pytest.mark.asyncio
async def test_docsearch_returns_document_level_results(mock_pg):
    """Test docsearch returns document-level results with proper structure."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document(
                "doc123", "Test Report", "Test Org", "2023", "Full summary text here"
            ),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["doc123"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=10,
                    organization=None,
                    title=None,
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.total == 1
    doc_result = result.results[0]
    # Check document-level result structure
    assert doc_result.chunk_id == "doc123"
    assert doc_result.doc_id == "doc123"
    assert doc_result.title == "Test Report"
    assert doc_result.organization == "Test Org"
    assert doc_result.year == "2023"
    assert doc_result.score == 0.0  # No scoring for filter-only
    assert doc_result.page_num == 1


# Tests for helper functions


def test_get_indexed_doc_ids_returns_list_of_doc_ids():
    """Test _get_indexed_doc_ids fetches indexed documents from Postgres."""
    mock_pg = Mock()
    mock_pg.fetch_indexed_doc_ids.return_value = ["1", "2", "3"]

    result = _get_indexed_doc_ids(mock_pg, "uneg")

    assert result == ["1", "2", "3"]
    mock_pg.fetch_indexed_doc_ids.assert_called_once()


def test_get_indexed_doc_ids_returns_empty_list_when_no_indexed_docs():
    """Test _get_indexed_doc_ids returns empty list when no indexed documents."""
    mock_pg = Mock()
    mock_pg.fetch_indexed_doc_ids.return_value = []

    result = _get_indexed_doc_ids(mock_pg, "uneg")

    assert result == []
    mock_pg.fetch_indexed_doc_ids.assert_called_once()


def test_build_metadata_filter_condition_multi_select_uses_match_any():
    """A comma-joined multi-select (as sent by the UI) ORs the values, so
    picking two document types in attribute mode no longer returns nothing."""
    result = _build_metadata_filter_condition(
        "document_type", "Activity,Thematic", "map_document_type"
    )

    assert isinstance(result, qmodels.Filter)
    assert len(result.must) == 1
    assert result.must[0].key == "map_document_type"
    assert isinstance(result.must[0].match, qmodels.MatchAny)
    assert result.must[0].match.any == ["Activity", "Thematic"]


def test_build_metadata_filter_condition_list_value_uses_match_any():
    """An expanded (list) filter value is applied as MatchAny."""
    result = _build_metadata_filter_condition(
        "country", ["Kenya", "Kenya; Ethiopia"], "map_country"
    )

    assert isinstance(result.must[0].match, qmodels.MatchAny)
    assert result.must[0].match.any == ["Kenya", "Kenya; Ethiopia"]


def test_build_metadata_filter_condition_taxonomy_uses_full_value():
    """Test _build_metadata_filter_condition uses full taxonomy value."""
    result = _build_metadata_filter_condition(
        "tag_sdg", "sdg4 - SDG4 Quality Education", "tag_sdg"
    )

    assert isinstance(result, qmodels.Filter)
    assert len(result.must) == 1
    assert result.must[0].key == "tag_sdg"
    assert isinstance(result.must[0].match, qmodels.MatchValue)
    assert result.must[0].match.value == "sdg4 - SDG4 Quality Education"


def test_build_metadata_filter_condition_taxonomy_without_label():
    """Test _build_metadata_filter_condition handles taxonomy code without label."""
    result = _build_metadata_filter_condition("tag_theme", "education", "tag_theme")

    assert isinstance(result, qmodels.Filter)
    assert len(result.must) == 1
    assert isinstance(result.must[0].match, qmodels.MatchValue)
    assert result.must[0].match.value == "education"


def test_build_metadata_filter_condition_standard_field_uses_match_value():
    """Test _build_metadata_filter_condition uses MatchValue for standard fields."""
    result = _build_metadata_filter_condition(
        "organization", "UNICEF", "map_organization"
    )

    assert isinstance(result, qmodels.Filter)
    assert len(result.must) == 1
    assert result.must[0].key == "map_organization"
    assert isinstance(result.must[0].match, qmodels.MatchValue)
    assert result.must[0].match.value == "UNICEF"


def test_build_docsearch_filters_includes_query_conditions():
    """Test _build_docsearch_filters includes search conditions when query provided."""
    mock_db = Mock()
    mock_db._search_conditions.return_value = [
        qmodels.FieldCondition(key="map_title", match=qmodels.MatchText(text="test"))
    ]

    result = _build_docsearch_filters("test query", {}, ["1", "2"], mock_db)

    assert isinstance(result, qmodels.Filter)
    assert len(result.must) >= 2  # At least query filter and indexed_doc_ids filter
    mock_db._search_conditions.assert_called_once_with("test query")


def test_build_docsearch_filters_skips_empty_query():
    """Test _build_docsearch_filters skips search conditions when query is empty."""
    mock_db = Mock()

    with patch(
        "ui.backend.routes.search.map_core_field_to_storage", return_value="map_org"
    ):
        result = _build_docsearch_filters(
            "", {"organization": "UNICEF"}, ["1", "2"], mock_db
        )

    assert isinstance(result, qmodels.Filter)
    mock_db._search_conditions.assert_not_called()


def test_build_docsearch_filters_skips_none_values():
    """Test _build_docsearch_filters skips filters with None values."""
    mock_db = Mock()
    mock_db._search_conditions.return_value = []

    with patch("ui.backend.routes.search.map_core_field_to_storage") as mock_map_field:
        mock_map_field.return_value = "map_org"
        result = _build_docsearch_filters(
            "", {"organization": None, "title": "Test"}, ["1"], mock_db
        )

    # Only title should be processed, not organization
    assert isinstance(result, qmodels.Filter)


def test_build_docsearch_filters_includes_indexed_doc_ids():
    """Test _build_docsearch_filters includes indexed doc IDs filter."""
    mock_db = Mock()
    mock_db._search_conditions.return_value = []
    indexed_ids = ["1", "2", "3"]

    result = _build_docsearch_filters("", {}, indexed_ids, mock_db)

    assert isinstance(result, qmodels.Filter)
    # Find the HasIdCondition in the filters
    has_id_filter = None
    for filter_item in result.must:
        if hasattr(filter_item, "should") and filter_item.should:
            for cond in filter_item.should:
                if isinstance(cond, qmodels.HasIdCondition):
                    has_id_filter = cond
                    break

    assert has_id_filter is not None
    assert has_id_filter.has_id == indexed_ids


def _extract_has_id(filter_obj):
    """Pull the HasIdCondition id list out of a docsearch filter."""
    for item in filter_obj.must:
        if hasattr(item, "should") and item.should:
            for cond in item.should:
                if isinstance(cond, qmodels.HasIdCondition):
                    return cond.has_id
    return None


def test_build_docsearch_filters_intersects_resolved_doc_id_constraint():
    """A resolved doc_id constraint (from language/region) intersects the
    indexed id set instead of being applied as a payload filter — this is the
    fix for doc-level fields (e.g. language) returning no heatmap results."""
    mock_db = Mock()
    mock_db._search_conditions.return_value = []

    # core_filters["doc_id"] is what convert_language_to_doc_ids sets.
    result = _build_docsearch_filters("", {"doc_id": "1,3,9"}, ["1", "2", "3"], mock_db)

    assert _extract_has_id(result) == [
        "1",
        "3",
    ]  # sorted intersection of {1,3,9} ∩ {1,2,3}


def test_build_docsearch_filters_doc_id_not_applied_as_payload_field():
    """The doc_id constraint must NOT become a payload FieldCondition (the
    Qdrant document payload has no doc_id field — it's the point id)."""
    mock_db = Mock()
    mock_db._search_conditions.return_value = []

    with patch(
        "ui.backend.routes.search.map_core_field_to_storage", return_value="map_doc_id"
    ) as mock_map:
        _build_docsearch_filters("", {"doc_id": "1,2"}, ["1", "2"], mock_db)

    # doc_id was popped and handled as a HasIdCondition, so it was never mapped
    # to a payload storage field.
    assert all(call.args[0] != "doc_id" for call in mock_map.call_args_list)


def test_build_docsearch_filters_keeps_payload_fields_alongside_doc_id():
    """Year/document_type stay payload conditions while doc_id intersects ids."""
    mock_db = Mock()
    mock_db._search_conditions.return_value = []

    result = _build_docsearch_filters(
        "", {"doc_id": "1,2", "published_year": "2020"}, ["1", "2", "3"], mock_db
    )

    assert _extract_has_id(result) == ["1", "2"]
    # A payload condition for published_year is present.
    has_year = any(
        getattr(c, "key", None) == "map_published_year"
        or (
            hasattr(c, "must")
            and c.must
            and getattr(c.must[0], "key", None) == "map_published_year"
        )
        for c in result.must
    )
    assert has_year


def test_resolve_pg_filter_fields_language_to_sys_language_doc_ids():
    """language is resolved via the sys_language PostgreSQL column and applied
    as a doc_id constraint (not left as a Qdrant payload filter)."""
    core_filters = {"language": "en", "published_year": "2023"}
    with patch(
        "ui.backend.services.filter_resolution.doc_ids_from_pg_field",
        return_value=["1", "3"],
    ) as mock_field:
        resolve_pg_filter_fields(core_filters, Mock(), "uneg")

    # language popped → doc_id constraint set; year (Qdrant) left untouched.
    assert "language" not in core_filters
    assert set(core_filters["doc_id"].split(",")) == {"1", "3"}
    assert core_filters["published_year"] == "2023"
    assert mock_field.call_args.args[1] == "sys_language"


def test_resolve_pg_filter_fields_region_to_doc_ids():
    """region is resolved via the PostgreSQL containment lookup (like chunk
    search) instead of an exact Qdrant payload match, so multi-region documents
    and a multi-select of regions both count."""
    pg = Mock()
    pg.fetch_doc_ids_by_region.return_value = ["2", "5"]
    core_filters = {"region": "Asia and the Pacific,Eastern and Southern Africa"}

    resolve_pg_filter_fields(core_filters, pg, "wfp")

    assert "region" not in core_filters
    assert set(core_filters["doc_id"].split(",")) == {"2", "5"}
    pg.fetch_doc_ids_by_region.assert_called_once_with(
        "Asia and the Pacific,Eastern and Southern Africa"
    )


def test_resolve_pg_filter_fields_region_and_language_intersect():
    """region and language doc_id sets AND together."""
    pg = Mock()
    pg.fetch_doc_ids_by_region.return_value = ["2", "5", "7"]
    core_filters = {"language": "en", "region": "Asia and the Pacific"}
    with patch(
        "ui.backend.services.filter_resolution.doc_ids_from_pg_field",
        return_value=["5", "7", "9"],
    ):
        resolve_pg_filter_fields(core_filters, pg, "wfp")

    assert set(core_filters["doc_id"].split(",")) == {"5", "7"}


def test_resolve_pg_filter_fields_src_field_to_jsonb_doc_ids():
    """src_* fields are resolved via the src_doc_raw_metadata JSONB column."""
    core_filters = {"src_evaluation_category": "DE", "document_type": "Activity"}
    with patch(
        "ui.backend.services.filter_resolution.get_src_field_mapping",
        return_value={"src_evaluation_category": "Evaluation category"},
    ):
        with patch(
            "ui.backend.services.filter_resolution.doc_ids_from_pg_jsonb",
            return_value=["5", "6"],
        ) as mock_jsonb:
            resolve_pg_filter_fields(core_filters, Mock(), "wfp")

    assert "src_evaluation_category" not in core_filters
    assert set(core_filters["doc_id"].split(",")) == {"5", "6"}
    assert core_filters["document_type"] == "Activity"  # Qdrant field untouched
    # Resolved against the configured raw JSONB key.
    assert mock_jsonb.call_args.args[1] == "Evaluation category"


# ---------------------------------------------------------------------------
# convert_src_fields_to_doc_ids — used by BOTH /docsearch (attribute mode) and
# /search (query mode). src_* values are doc-level (only sparsely stamped onto
# chunks), so query-mode chunk search must resolve them to doc_ids rather than
# filter the chunk payload — regression for "evaluation category × year with a
# search string returns very few documents".
# ---------------------------------------------------------------------------


def test_convert_src_fields_resolves_src_field_to_doc_id_constraint():
    core_filters = {"src_evaluation_category": "CE", "published_year": "2023"}
    with patch(
        "ui.backend.services.filter_resolution.get_src_field_mapping",
        return_value={"src_evaluation_category": "Evaluation category"},
    ):
        with patch(
            "ui.backend.services.filter_resolution.doc_ids_from_pg_jsonb",
            return_value=["a", "b"],
        ) as mock_jsonb:
            convert_src_fields_to_doc_ids(core_filters, Mock(), "wfp")

    assert "src_evaluation_category" not in core_filters
    assert set(core_filters["doc_id"].split(",")) == {"a", "b"}
    # published_year stays a Qdrant payload filter (it lives on chunks).
    assert core_filters["published_year"] == "2023"
    assert mock_jsonb.call_args.args[1] == "Evaluation category"


def test_convert_src_fields_intersects_with_existing_doc_id():
    """A src_* constraint ANDs with an existing doc_id set (e.g. from language),
    rather than overwriting it."""
    core_filters = {"src_evaluation_category": "CE", "doc_id": "a,b,c"}
    with patch(
        "ui.backend.services.filter_resolution.get_src_field_mapping",
        return_value={"src_evaluation_category": "Evaluation category"},
    ):
        with patch(
            "ui.backend.services.filter_resolution.doc_ids_from_pg_jsonb",
            return_value=["b", "c", "d"],
        ):
            convert_src_fields_to_doc_ids(core_filters, Mock(), "wfp")

    assert set(core_filters["doc_id"].split(",")) == {"b", "c"}


def test_convert_src_fields_empty_resolution_yields_no_match():
    """When a src_* value matches no documents, the filter must collapse to the
    no-match sentinel (return nothing) rather than be dropped (return all)."""
    from ui.backend.services.filter_resolution import NO_MATCH_DOC_ID

    core_filters = {"src_evaluation_category": "ZZ"}
    with patch(
        "ui.backend.services.filter_resolution.get_src_field_mapping",
        return_value={"src_evaluation_category": "Evaluation category"},
    ):
        with patch(
            "ui.backend.services.filter_resolution.doc_ids_from_pg_jsonb",
            return_value=[],
        ):
            convert_src_fields_to_doc_ids(core_filters, Mock(), "wfp")

    assert core_filters["doc_id"] == NO_MATCH_DOC_ID


def test_convert_src_fields_leaves_non_src_and_unmapped_fields_untouched():
    core_filters = {
        "published_year": "2023",
        "document_type": "Activity",
        "src_unmapped": "X",
    }
    with patch(
        "ui.backend.services.filter_resolution.get_src_field_mapping",
        return_value={"src_evaluation_category": "Evaluation category"},
    ):
        with patch(
            "ui.backend.services.filter_resolution.doc_ids_from_pg_jsonb"
        ) as mock_jsonb:
            convert_src_fields_to_doc_ids(core_filters, Mock(), "wfp")

    # No configured mapping for src_unmapped → left as-is, no doc_id added.
    mock_jsonb.assert_not_called()
    assert core_filters["src_unmapped"] == "X"
    assert core_filters["published_year"] == "2023"
    assert core_filters["document_type"] == "Activity"
    assert "doc_id" not in core_filters


@pytest.mark.asyncio
async def test_docsearch_language_filter_resolves_to_doc_ids(mock_pg):
    """A language filter is resolved to doc_ids (PostgreSQL) and intersected
    with the indexed set — regression test for 'language vs year' heatmaps
    returning zero documents."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document("1", "English Doc", "WFP", "2023"),
            create_fake_document("3", "Another English Doc", "WFP", "2023"),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["1", "2", "3"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {"language": "English"}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)
                # English resolves (via sys_language) to documents 1 and 3.
                with patch(
                    "ui.backend.services.filter_resolution.doc_ids_from_pg_field",
                    return_value=["1", "3"],
                ):
                    result = await docsearch(
                        request=mock_request,
                        q="",
                        limit=10,
                        organization=None,
                        title=None,
                        published_year=None,
                        document_type=None,
                        country=None,
                        language="English",
                        data_source="uneg",
                    )

    # The language filter was applied as a doc-id intersection on the scroll.
    scroll_filter = fake_db._scroll_calls[0]["filter"]
    assert _extract_has_id(scroll_filter) == ["1", "3"]
    assert result.total == 2


def test_format_document_result_returns_none_for_empty_payload():
    """Test _format_document_result returns None when point has no payload."""
    point = SimpleNamespace(id="123", payload=None)

    result = _format_document_result(point, {}, "uneg")

    assert result is None


def test_format_document_result_formats_document_correctly():
    """Test _format_document_result creates proper SearchResult."""
    point = SimpleNamespace(
        id="doc123",
        payload={
            "map_title": "Test Report",
            "map_organization": "UNICEF",
            "map_published_year": 2023,
            "sys_full_summary": "This is a long summary " * 50,  # > 500 chars
        },
    )
    sys_fields = {
        "sys_parsed_folder": "/data/parsed/uneg/doc123",
        "sys_filepath": "/data/raw/uneg/doc123.pdf",
    }

    with patch("ui.backend.routes.search.normalize_document_payload") as mock_normalize:
        mock_normalize.return_value = {
            "title": "Test Report",
            "organization": "UNICEF",
            "published_year": "2023",  # String, not int
            "sys_full_summary": point.payload["sys_full_summary"],
            "metadata": {},
            "sys_parsed_folder": sys_fields["sys_parsed_folder"],
            "sys_filepath": sys_fields["sys_filepath"],
        }

        result = _format_document_result(point, {"doc123": sys_fields}, "uneg")

    assert result is not None
    assert result.chunk_id == "doc123"
    assert result.doc_id == "doc123"
    assert result.title == "Test Report"
    assert result.organization == "UNICEF"
    assert result.year == "2023"  # String, not int
    assert result.score == 0.0
    assert result.page_num == 1
    assert len(result.headings) == 0
    assert len(result.text) <= 500  # Text should be truncated
    assert result.data_source == "uneg"
    assert result.sys_parsed_folder == sys_fields["sys_parsed_folder"]
    assert result.sys_filepath == sys_fields["sys_filepath"]


def test_format_document_result_merges_sys_fields_from_postgres():
    """Test _format_document_result merges sys fields from Postgres."""
    point = SimpleNamespace(
        id="doc456",
        payload={"map_title": "Report", "map_organization": "WHO"},
    )
    sys_fields_map = {
        "doc456": {"sys_parsed_folder": "/data/parsed", "sys_custom_field": "value"}
    }

    with patch("ui.backend.routes.search.normalize_document_payload") as mock_normalize:
        mock_normalize.return_value = {
            "title": "Report",
            "organization": "WHO",
            "sys_parsed_folder": "/data/parsed",
            "metadata": {},
        }

        _format_document_result(point, sys_fields_map, "uneg")

    # Verify normalize_document_payload was called with merged data
    call_args = mock_normalize.call_args[0][0]
    assert "doc_id" in call_args
    assert call_args["doc_id"] == "doc456"
    assert "sys_parsed_folder" in call_args


@pytest.mark.asyncio
async def test_docsearch_returns_empty_when_no_indexed_documents(mock_pg):
    """Test docsearch returns empty response when no indexed documents exist."""
    mock_pg.fetch_indexed_doc_ids.return_value = []  # No indexed documents

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    fake_db = FakeDB(scroll_results=[])

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="test",
                    limit=10,
                    organization=None,
                    title=None,
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.total == 0
    assert len(result.results) == 0
    assert result.query == "test"


@pytest.mark.asyncio
async def test_docsearch_filters_out_documents_without_payload(mock_pg):
    """Test docsearch filters out documents that have no payload."""
    fake_db = FakeDB(
        scroll_results=[
            create_fake_document("1", "Valid Doc", "UNICEF", "2023"),
            SimpleNamespace(id="2", payload=None),  # No payload
            create_fake_document("3", "Another Valid", "WHO", "2023"),
        ]
    )
    mock_pg.fetch_indexed_doc_ids.return_value = ["1", "2", "3"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)

                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=10,
                    organization=None,
                    title=None,
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    # Should only return 2 valid documents, filtering out the one without payload
    assert result.total == 2
    assert len(result.results) == 2
    assert result.results[0].doc_id == "1"
    assert result.results[1].doc_id == "3"


def _extract_has_id_from_filter(combined):
    """Return the HasIdCondition ids from a combined docsearch filter."""
    for cond in combined.must:
        should = getattr(cond, "should", None)
        if should and isinstance(should[0], qmodels.HasIdCondition):
            return should[0].has_id
    return None


@pytest.mark.asyncio
async def test_docsearch_title_multi_select_resolves_exact_titles(mock_pg):
    """Two titles picked in the UI arrive comma-joined; each is resolved to its
    document (exact display title) and applied as a doc_id constraint, not as
    one substring match on the joined string (which matched nothing)."""
    fake_db = FakeDB(scroll_results=[create_fake_document("1", "A", "WFP", "2023")])
    mock_pg.fetch_indexed_doc_ids.return_value = ["1", "2", "3"]
    mock_pg.fetch_doc_ids_by_exact_titles.return_value = ["1", "3"]
    mock_pg.fetch_doc_ids_by_title.return_value = []

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)
                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=10,
                    organization=None,
                    title="Title A,Title B",
                    published_year=None,
                    document_type=None,
                    country=None,
                    language=None,
                    data_source="uneg",
                )

    assert result.filters == {"title": ["Title A,Title B"]}
    candidates = mock_pg.fetch_doc_ids_by_exact_titles.call_args.args[0]
    assert "Title A" in candidates and "Title B" in candidates
    combined = fake_db._scroll_calls[0]["filter"]
    assert _extract_has_id_from_filter(combined) == ["1", "3"]
    # No payload MatchText condition on map_title remains.
    assert not any(
        getattr(getattr(c, "must", [None])[0], "key", None) == "map_title"
        for c in combined.must
        if getattr(c, "must", None)
    )


@pytest.mark.asyncio
async def test_docsearch_country_filter_matches_joined_payload_values(mock_pg):
    """A country selection also matches documents whose payload stores several
    countries as one "; "-joined string (regression: Kenya facet 26, filter 8)."""
    fake_db = FakeDB(scroll_results=[create_fake_document("1", "A", "WFP", "2023")])
    fake_db.facet_documents = lambda key, **kwargs: {
        "Kenya": 8,
        "Kenya; Ethiopia": 3,
        "Malawi": 5,
    }
    mock_pg.fetch_indexed_doc_ids.return_value = ["1"]

    mock_request = Mock(spec=Request)
    mock_request.query_params = {}

    with patch("ui.backend.routes.search.get_db_for_source", return_value=fake_db):
        with patch("ui.backend.routes.search.get_pg_for_source", return_value=mock_pg):
            with patch("ui.backend.routes.search.run_in_threadpool") as mock_threadpool:
                mock_threadpool.side_effect = lambda func, **kwargs: func(**kwargs)
                result = await docsearch(
                    request=mock_request,
                    q="",
                    limit=10,
                    organization=None,
                    title=None,
                    published_year=None,
                    document_type=None,
                    country="Kenya",
                    language=None,
                    data_source="uneg",
                )

    assert result.filters["country"] == ["Kenya", "Kenya; Ethiopia"]
    combined = fake_db._scroll_calls[0]["filter"]
    country_matches = [
        c.must[0].match
        for c in combined.must
        if getattr(c, "must", None) and c.must[0].key == "map_country"
    ]
    assert len(country_matches) == 1
    assert isinstance(country_matches[0], qmodels.MatchAny)
    assert country_matches[0].any == ["Kenya", "Kenya; Ethiopia"]


class TestDocsearchMaxResults:
    """DOCSEARCH_MAX_RESULTS caps how many documents one search returns."""

    def test_setting_when_unset_then_50000(self, monkeypatch):
        from ui.backend.routes.search import _docsearch_max_results

        monkeypatch.delenv("DOCSEARCH_MAX_RESULTS", raising=False)
        assert _docsearch_max_results() == 50000

    def test_setting_when_set_then_used(self, monkeypatch):
        from ui.backend.routes.search import _docsearch_max_results

        monkeypatch.setenv("DOCSEARCH_MAX_RESULTS", "1200")
        assert _docsearch_max_results() == 1200

    @pytest.mark.parametrize("raw", ["0", "-5", "lots"])
    def test_setting_when_invalid_then_refused(self, monkeypatch, raw):
        from ui.backend.routes.search import _docsearch_max_results

        monkeypatch.setenv("DOCSEARCH_MAX_RESULTS", raw)
        with pytest.raises(ValueError, match="DOCSEARCH_MAX_RESULTS"):
            _docsearch_max_results()

    def test_route_when_limit_above_setting_then_422(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient

        from ui.backend.routes import search as search_routes

        app = FastAPI()
        app.include_router(search_routes.router)
        client = TestClient(app)
        over = search_routes.DOCSEARCH_DEFAULT_LIMIT + 1
        assert client.get(f"/docsearch?limit={over}").status_code == 422
        assert client.get("/docsearch?limit=0").status_code == 422
