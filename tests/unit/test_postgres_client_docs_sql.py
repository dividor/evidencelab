"""The document queries of PostgresClient, as sent to Postgres.

The queries are built with psycopg2's ``sql`` module. Each expected text is
the statement the client sent before that change, with table and column
names now quoted (every name here is lowercase, so quoting doesn't change
which table or column Postgres uses) and whitespace collapsed.
"""

import pytest

from tests.support.pg_client_stub import executed, make_pg_client

pytestmark = pytest.mark.unit


def _run(pg_render_conn, call):
    client, cursor = make_pg_client()
    call(client)
    return executed(cursor, pg_render_conn)


# On an existing row the upsert merges sys_data key by key and the stage
# records stage by stage, so it keeps the stages it doesn't bring.
MERGES_SYS_DATA = (
    '"sys_data" = COALESCE(t."sys_data", \'{}\'::jsonb) || '
    "COALESCE(EXCLUDED.\"sys_data\", '{}'::jsonb) || CASE WHEN "
    "EXCLUDED.\"sys_data\" ? 'sys_stages' THEN jsonb_build_object('sys_stages', "
    "COALESCE(t.\"sys_data\" -> 'sys_stages', '{}'::jsonb) || "
    "(EXCLUDED.\"sys_data\" -> 'sys_stages')) ELSE '{}'::jsonb END"
)
MERGES_SYS_STAGES = (
    '"sys_stages" = CASE WHEN EXCLUDED."sys_stages" IS NULL THEN '
    't."sys_stages" ELSE COALESCE(t."sys_stages", \'{}\'::jsonb) || '
    'EXCLUDED."sys_stages" END'
)


class TestDocWrites:
    def test_upsert_doc_when_map_and_sys_fields_then_insert_with_upsert(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client._ensured_doc_map_columns = {"map_title", "map_country"}
        client._ensured_doc_sys_columns = {"sys_status", "sys_page_count"}
        client.upsert_doc(
            doc_id="d1",
            src_doc_raw_metadata=None,
            map_fields={"map_title": "T", "map_country": ["A", "B"]},
            sys_summary="S",
            sys_fields={"sys_status": "parsed", "sys_page_count": 3},
        )

        [(text, values)] = executed(cursor, pg_render_conn)
        assert text == (
            'INSERT INTO "docs_uneg" AS t ("doc_id", "src_doc_raw_metadata", '
            '"sys_summary", "sys_taxonomies", "sys_status", '
            '"sys_status_timestamp", "sys_data", "map_country", "map_title", '
            '"sys_page_count") VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) '
            'ON CONFLICT (doc_id) DO UPDATE SET "src_doc_raw_metadata" = '
            'EXCLUDED."src_doc_raw_metadata", '
            '"sys_summary" = COALESCE(EXCLUDED."sys_summary", t."sys_summary"), '
            '"sys_taxonomies" = COALESCE(EXCLUDED."sys_taxonomies", '
            't."sys_taxonomies"), '
            '"sys_status" = EXCLUDED."sys_status", '
            '"sys_status_timestamp" = EXCLUDED."sys_status_timestamp", '
            '"sys_data" = COALESCE(t."sys_data", \'{}\'::jsonb) || '
            "COALESCE(EXCLUDED.\"sys_data\", '{}'::jsonb) || CASE WHEN "
            "EXCLUDED.\"sys_data\" ? 'sys_stages' THEN jsonb_build_object("
            "'sys_stages', COALESCE(t.\"sys_data\" -> 'sys_stages', '{}'::jsonb) "
            "|| (EXCLUDED.\"sys_data\" -> 'sys_stages')) ELSE '{}'::jsonb END"
            ', "map_country" = '
            'EXCLUDED."map_country", "map_title" = EXCLUDED."map_title", '
            '"sys_page_count" = EXCLUDED."sys_page_count"'
        )
        assert values[:6] == ["d1", None, "S", None, "parsed", None]
        assert values[7:] == ["A; B", "T", 3]

    def test_upsert_doc_when_legacy_payload_then_legacy_column_last(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.upsert_doc(
            doc_id="d1",
            src_doc_raw_metadata={"id": "1"},
            map_fields={},
            sys_summary=None,
            sys_fields={},
            sys_qdrant_legacy={"old": True},
        )

        statements = executed(cursor, pg_render_conn)
        # ensure_qdrant_legacy_columns ran first (two ALTERs), then the upsert.
        assert len(statements) == 3
        text, values = statements[-1]
        assert text == (
            'INSERT INTO "docs_uneg" AS t ("doc_id", "src_doc_raw_metadata", '
            '"sys_summary", "sys_taxonomies", "sys_status", '
            '"sys_status_timestamp", "sys_data", "sys_qdrant_legacy") VALUES '
            "(%s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (doc_id) DO UPDATE "
            'SET "src_doc_raw_metadata" = EXCLUDED."src_doc_raw_metadata", '
            '"sys_summary" = COALESCE(EXCLUDED."sys_summary", t."sys_summary"), '
            '"sys_taxonomies" = COALESCE(EXCLUDED."sys_taxonomies", '
            't."sys_taxonomies"), '
            '"sys_status" = EXCLUDED."sys_status", '
            '"sys_status_timestamp" = EXCLUDED."sys_status_timestamp", '
            '"sys_data" = COALESCE(t."sys_data", \'{}\'::jsonb) || '
            "COALESCE(EXCLUDED.\"sys_data\", '{}'::jsonb) || CASE WHEN "
            "EXCLUDED.\"sys_data\" ? 'sys_stages' THEN jsonb_build_object("
            "'sys_stages', COALESCE(t.\"sys_data\" -> 'sys_stages', '{}'::jsonb) "
            "|| (EXCLUDED.\"sys_data\" -> 'sys_stages')) ELSE '{}'::jsonb END"
            ', "sys_qdrant_legacy" = EXCLUDED."sys_qdrant_legacy"'
        )
        assert values[-1].adapted == {"old": True}

    def test_upsert_doc_when_stages_given_then_other_stages_kept(self, pg_render_conn):
        client, cursor = make_pg_client()
        client._ensured_doc_sys_columns = {"sys_status", "sys_stages"}
        client.upsert_doc(
            doc_id="d1",
            src_doc_raw_metadata=None,
            map_fields={},
            sys_summary=None,
            sys_fields={"sys_status": "indexed", "sys_stages": {"download": {}}},
        )

        [(text, values)] = executed(cursor, pg_render_conn)
        assert text.endswith(MERGES_SYS_DATA + ", " + MERGES_SYS_STAGES)
        assert values[-1].adapted == {"download": {}}

    def test_upsert_doc_when_map_field_is_none_then_column_cleared(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client._ensured_doc_map_columns = {"map_country"}
        client.upsert_doc(
            doc_id="d1",
            src_doc_raw_metadata=None,
            map_fields={"map_country": None},
            sys_summary=None,
            sys_fields={},
        )

        [(text, values)] = executed(cursor, pg_render_conn)
        assert text.endswith('"map_country" = EXCLUDED."map_country"')
        assert values[-1] is None

    def test_fetch_doc_raw_metadata_when_row_exists_then_returns_it(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        cursor.fetchone.return_value = ({"country": "Kenya"},)

        assert client.fetch_doc_raw_metadata("d1") == {"country": "Kenya"}
        [(text, values)] = executed(cursor, pg_render_conn)
        assert text == (
            'SELECT src_doc_raw_metadata FROM "docs_uneg" WHERE doc_id = %s'
        )
        assert values == ["d1"]

    @pytest.mark.parametrize("row", [None, (None,)])
    def test_fetch_doc_raw_metadata_when_none_stored_then_empty(
        self, pg_render_conn, row
    ):
        client, cursor = make_pg_client()
        cursor.fetchone.return_value = row

        assert client.fetch_doc_raw_metadata("d1") == {}

    def test_merge_doc_sys_fields_when_status_and_extras_then_each_set(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client._ensured_doc_sys_columns = {
            "sys_status",
            "sys_chunk_count",
            "sys_last_updated",
        }
        client.merge_doc_sys_fields(
            doc_id="d1",
            sys_fields={"sys_status": "indexed", "sys_chunk_count": 4},
            sys_summary="S",
        )

        statements = executed(cursor, pg_render_conn)
        assert statements[0] == (
            'SELECT doc_id, sys_data FROM "docs_uneg" WHERE doc_id IN (%s)',
            ["d1"],
        )
        text, values = statements[1]
        assert text == (
            'UPDATE "docs_uneg" SET "sys_data" = %s, "sys_summary" = %s, '
            '"sys_status" = %s, "sys_chunk_count" = %s, "sys_last_updated" = %s '
            "WHERE doc_id = %s"
        )
        assert values[1:4] == ["S", "indexed", 4]
        assert values[-1] == "d1"

    def test_delete_docs_by_title_when_called_then_delete_returning_ids(
        self, pg_render_conn
    ):
        assert _run(pg_render_conn, lambda c: c.delete_docs_by_title("T")) == [
            ('DELETE FROM "docs_uneg" WHERE map_title = %s RETURNING doc_id', ("T",))
        ]


class TestDocReads:
    def test_fetch_docs_when_ids_then_one_placeholder_each(self, pg_render_conn):
        assert _run(pg_render_conn, lambda c: c.fetch_docs(["a", None, "b"])) == [
            (
                "SELECT doc_id, src_doc_raw_metadata, sys_summary, "
                "sys_full_summary, sys_taxonomies, sys_status, "
                "sys_status_timestamp, sys_data, map_title, map_organization, "
                "map_published_year, map_document_type, map_country, map_language, "
                "map_region, map_theme, map_pdf_url, map_report_url, "
                'sys_parsed_folder, sys_filepath, sys_language FROM "docs_uneg" '
                "WHERE doc_id IN (%s, %s)",
                ["a", "b"],
            )
        ]

    def test_fetch_doc_sys_fields_when_no_ids_then_whole_table(self, pg_render_conn):
        assert _run(pg_render_conn, lambda c: c.fetch_doc_sys_fields()) == [
            ('SELECT doc_id, sys_data FROM "docs_uneg"', [])
        ]

    def test_fetch_doc_ids_indexed_without_chunks_when_called_then_both_tables(
        self, pg_render_conn
    ):
        result = _run(
            pg_render_conn, lambda c: c.fetch_doc_ids_indexed_without_chunks()
        )
        assert result == [
            (
                'SELECT d.doc_id FROM "docs_uneg" d '
                "WHERE d.sys_status = 'indexed' AND NOT EXISTS ( "
                'SELECT 1 FROM "chunks_uneg" c WHERE c.doc_id = d.doc_id )',
                None,
            )
        ]

    def test_fetch_docs_by_status_when_year_then_year_clause_added(
        self, pg_render_conn
    ):
        select = (
            "SELECT doc_id, sys_data, map_title, map_organization, "
            "map_published_year, map_document_type, map_country, map_language, "
            "map_region, map_theme, map_pdf_url, map_report_url, sys_status, "
            'sys_parsed_folder FROM "docs_uneg" WHERE sys_status = %s'
        )
        assert _run(pg_render_conn, lambda c: c.fetch_docs_by_status("parsed")) == [
            (select, ["parsed"])
        ]
        assert _run(
            pg_render_conn, lambda c: c.fetch_docs_by_status("parsed", year=2024)
        ) == [
            (
                "SELECT doc_id, sys_data, map_title, map_organization, "
                "map_published_year, map_document_type, map_country, map_language, "
                "map_region, map_theme, map_pdf_url, map_report_url, sys_status, "
                'sys_parsed_folder FROM "docs_uneg" WHERE sys_status = %s '
                "AND map_published_year = %s",
                ["parsed", "2024"],
            )
        ]

    def test_fetch_doc_ids_by_language_when_codes_then_placeholders_and_limit(
        self, pg_render_conn
    ):
        result = _run(
            pg_render_conn, lambda c: c.fetch_doc_ids_by_language(["en", "fr"], 10)
        )
        assert result == [
            (
                'SELECT doc_id FROM "docs_uneg" WHERE sys_language IN (%s, %s) '
                "LIMIT %s",
                ["en", "fr", 10],
            )
        ]

    def test_fetch_doc_ids_by_region_when_names_then_any_array(self, pg_render_conn):
        result = _run(
            pg_render_conn, lambda c: c.fetch_doc_ids_by_region([" Asia "], 7)
        )
        assert result == [
            (
                'SELECT doc_id FROM "docs_uneg" WHERE map_region IS NOT NULL '
                "AND EXISTS ( SELECT 1 FROM unnest(string_to_array(map_region, '; ')) "
                "AS region_segment WHERE lower(btrim(region_segment)) = ANY(%s) ) "
                "LIMIT %s",
                [["asia"], 7],
            )
        ]

    def test_fetch_doc_ids_by_title_when_called_then_ilike_parameter(
        self, pg_render_conn
    ):
        assert _run(pg_render_conn, lambda c: c.fetch_doc_ids_by_title("x", 3)) == [
            (
                'SELECT doc_id FROM "docs_uneg" WHERE map_title ILIKE %s LIMIT %s',
                ("%x%", 3),
            )
        ]

    def test_fetch_doc_ids_by_exact_titles_when_called_then_lowercased_any(
        self, pg_render_conn
    ):
        result = _run(
            pg_render_conn, lambda c: c.fetch_doc_ids_by_exact_titles([" A "], 3)
        )
        assert result == [
            (
                'SELECT doc_id FROM "docs_uneg" WHERE LOWER(map_title) = ANY(%s) '
                "LIMIT %s",
                (["a"], 3),
            )
        ]

    def test_fetch_indexed_doc_ids_when_called_then_status_indexed(
        self, pg_render_conn
    ):
        assert _run(pg_render_conn, lambda c: c.fetch_indexed_doc_ids()) == [
            ("SELECT doc_id FROM \"docs_uneg\" WHERE sys_status = 'indexed'", None)
        ]

    def test_fetch_all_docs_when_called_then_every_listed_column(self, pg_render_conn):
        assert _run(pg_render_conn, lambda c: c.fetch_all_docs()) == [
            (
                "SELECT doc_id, src_doc_raw_metadata, sys_summary, sys_taxonomies, "
                "sys_status, sys_status_timestamp, sys_data, map_title, "
                "map_organization, map_published_year, map_document_type, "
                "map_country, map_language, map_region, map_theme, map_pdf_url, "
                'map_report_url FROM "docs_uneg"',
                None,
            )
        ]

    def test_fetch_years_for_status_when_called_then_distinct_non_empty_years(
        self, pg_render_conn
    ):
        assert _run(pg_render_conn, lambda c: c.fetch_years_for_status("indexed")) == [
            (
                'SELECT DISTINCT map_published_year FROM "docs_uneg" '
                "WHERE sys_status = %s AND map_published_year IS NOT NULL "
                "AND map_published_year <> ''",
                ("indexed",),
            )
        ]

    def test_fetch_docs_by_file_checksum_when_called_then_columns_quoted(
        self, pg_render_conn
    ):
        assert _run(
            pg_render_conn, lambda c: c.fetch_docs_by_file_checksum("abc", 2)
        ) == [
            (
                'SELECT "doc_id", "src_doc_raw_metadata", "sys_summary", '
                '"sys_taxonomies", "sys_data", "map_title", "map_organization", '
                '"map_published_year", "map_document_type", "map_country", '
                '"map_language", "map_region", "map_theme", "map_pdf_url", '
                '"map_report_url" FROM "docs_uneg" WHERE sys_data ->> '
                "'sys_file_checksum' = %s LIMIT %s",
                ("abc", 2),
            )
        ]

    def test_fetch_doc_by_sys_filepath_when_called_then_limit_one(self, pg_render_conn):
        client, cursor = make_pg_client()
        cursor.fetchone.return_value = None
        assert client.fetch_doc_by_sys_filepath("a/b.pdf") is None
        assert executed(cursor, pg_render_conn) == [
            (
                "SELECT doc_id, src_doc_raw_metadata, sys_summary, sys_taxonomies, "
                "sys_data, map_title, map_organization, map_published_year, "
                "map_document_type, map_country, map_language, map_region, "
                "map_theme, map_pdf_url, map_report_url "
                "FROM \"docs_uneg\" WHERE sys_data ->> 'sys_filepath' = %s LIMIT 1",
                ("a/b.pdf",),
            )
        ]


class TestPaginatedDocumentsSql:
    def test_paginated_when_filters_then_count_and_page_share_where_clause(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.get_paginated_documents(
            page=3,
            page_size=10,
            filters={"organization": ["UNDP", "WFP"], "search": "girls"},
            sort_by="title",
            sort_order="asc",
        )

        params = ["UNDP", "WFP", "%girls%", "%girls%"]
        assert executed(cursor, pg_render_conn) == [
            (
                'SELECT COUNT(*) FROM "docs_uneg" WHERE (sys_data ->> '
                "'sys_hidden')::boolean IS NOT TRUE AND map_organization IN (%s, "
                "%s) AND (map_title ILIKE %s OR sys_summary ILIKE %s)",
                params,
            ),
            (
                "SELECT doc_id, src_doc_raw_metadata, sys_summary, "
                "sys_full_summary, sys_taxonomies, sys_status, "
                "sys_status_timestamp, sys_data, sys_file_format, sys_file_size_mb, "
                "sys_page_count, sys_language, sys_stages, sys_last_updated, "
                "sys_error_message, map_title, map_organization, "
                "map_published_year, map_document_type, map_country, map_language, "
                "map_region, map_theme, map_pdf_url, map_report_url, "
                'sys_ocr_applied FROM "docs_uneg" WHERE (sys_data ->> '
                "'sys_hidden')::boolean IS NOT TRUE AND map_organization IN (%s, "
                "%s) AND (map_title ILIKE %s OR sys_summary ILIKE %s) ORDER BY "
                "map_title ASC LIMIT %s OFFSET %s",
                params + [10, 20],
            ),
        ]

    def test_paginated_when_hidden_included_and_no_filters_then_no_where(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.get_paginated_documents(filters={"include_hidden": True})

        assert executed(cursor, pg_render_conn) == [
            ('SELECT COUNT(*) FROM "docs_uneg"', []),
            (
                "SELECT doc_id, src_doc_raw_metadata, sys_summary, "
                "sys_full_summary, sys_taxonomies, sys_status, "
                "sys_status_timestamp, sys_data, sys_file_format, sys_file_size_mb, "
                "sys_page_count, sys_language, sys_stages, sys_last_updated, "
                "sys_error_message, map_title, map_organization, "
                "map_published_year, map_document_type, map_country, map_language, "
                "map_region, map_theme, map_pdf_url, map_report_url, "
                'sys_ocr_applied FROM "docs_uneg" ORDER BY map_published_year DESC '
                "LIMIT %s OFFSET %s",
                [20, 0],
            ),
        ]
