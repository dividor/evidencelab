"""The admin, chunk and stats queries of PostgresClient, as sent to Postgres.

The queries are built with psycopg2's ``sql`` module. Each expected text is
the statement the client sent before that change, with table and column
names now quoted (every name here is lowercase, so quoting doesn't change
which table or column Postgres uses) and whitespace collapsed.
"""

import pytest
from psycopg2.extras import Json

from tests.support.pg_client_stub import executed, make_pg_client

pytestmark = pytest.mark.unit


DOCS_TABLE_DDL = (
    'CREATE TABLE IF NOT EXISTS "docs_uneg" ( doc_id TEXT PRIMARY KEY, '
    "src_doc_raw_metadata JSONB, map_title TEXT, map_organization TEXT, "
    "map_published_year TEXT, map_document_type TEXT, map_country TEXT, "
    "map_language TEXT, map_region TEXT, map_theme TEXT, map_pdf_url TEXT, "
    "map_report_url TEXT, sys_summary TEXT, sys_full_summary TEXT, "
    "sys_taxonomies JSONB, sys_status TEXT, sys_status_timestamp TIMESTAMPTZ, "
    "sys_file_format TEXT, sys_data JSONB, sys_qdrant_legacy JSONB )"
)
CHUNKS_TABLE_DDL = (
    'CREATE TABLE IF NOT EXISTS "chunks_uneg" ( chunk_id TEXT PRIMARY KEY, '
    'doc_id TEXT REFERENCES "docs_uneg"(doc_id) ON DELETE CASCADE, '
    "sys_text TEXT, sys_page_num INTEGER, sys_headings JSONB, "
    "tag_section_type TEXT, sys_taxonomies JSONB, sys_data JSONB, "
    "sys_qdrant_legacy JSONB )"
)


class TestAdminSql:
    def test_fetch_existing_ids_when_called_then_select_from_each_table(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.fetch_existing_doc_ids()
        client.fetch_existing_chunk_ids()
        assert executed(cursor, pg_render_conn) == [
            ('SELECT doc_id FROM "docs_uneg"', None),
            ('SELECT chunk_id FROM "chunks_uneg"', None),
        ]

    def test_truncate_tables_when_called_then_both_tables_named(self, pg_render_conn):
        client, cursor = make_pg_client()
        client.truncate_tables()
        assert executed(cursor, pg_render_conn) == [
            ('TRUNCATE TABLE "docs_uneg", "chunks_uneg"', None)
        ]

    def test_ensure_sidecar_tables_when_called_then_same_statements_in_order(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.ensure_sidecar_tables()

        docs_alter = 'ALTER TABLE "docs_uneg" ADD COLUMN IF NOT EXISTS '
        chunks_alter = 'ALTER TABLE "chunks_uneg" ADD COLUMN IF NOT EXISTS '
        index = 'CREATE INDEX IF NOT EXISTS "ix_docs_uneg_{}" ON "docs_uneg"({})'
        assert [text for text, _ in executed(cursor, pg_render_conn)] == [
            "CREATE EXTENSION IF NOT EXISTS pg_trgm",
            DOCS_TABLE_DDL,
            CHUNKS_TABLE_DDL,
            'CREATE INDEX IF NOT EXISTS "ix_chunks_uneg_doc_id" ON "chunks_uneg"(doc_id)',
            docs_alter + "sys_file_format TEXT",
            docs_alter + "sys_full_summary TEXT",
            docs_alter + "sys_taxonomies JSONB",
            chunks_alter + "sys_taxonomies JSONB",
            docs_alter + "src_doc_raw_metadata JSONB",
            docs_alter + "sys_status TEXT, ADD COLUMN IF NOT EXISTS "
            "sys_status_timestamp TIMESTAMPTZ",
            chunks_alter + "tag_section_type TEXT",
            docs_alter + "sys_parsed_folder TEXT, ADD COLUMN IF NOT EXISTS "
            "sys_ocr_applied BOOLEAN DEFAULT FALSE",
            index.format("org", "map_organization"),
            index.format("type", "map_document_type"),
            index.format("year", "map_published_year"),
            index.format("lang", "map_language"),
            index.format("status", "sys_status"),
            index.format(
                "params", "map_organization, map_published_year, map_document_type"
            ),
            index.format("ts", "sys_status_timestamp DESC"),
            index.format("org_status", "map_organization, sys_status"),
            index.format("type_status", "map_document_type, sys_status"),
            index.format("year_status", "map_published_year, sys_status"),
            index.format("lang_status", "map_language, sys_status"),
            index.format("format_status", "sys_file_format, sys_status"),
        ]

    def test_ensure_sys_doc_columns_when_new_fields_then_typed_columns_added_once(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        fields = {
            "sys_done_timestamp": "2026-01-01",
            "sys_flag": True,
            "sys_count": 3,
            "sys_score": 0.5,
            "sys_meta": {"a": 1},
            "sys_note": "text",
            "sys_data": {},
            "sys_summary": "skipped",
            "other": "skipped",
        }
        client.ensure_sys_doc_columns(fields)
        client.ensure_sys_doc_columns(fields)

        add = "ADD COLUMN IF NOT EXISTS "
        assert executed(cursor, pg_render_conn) == [
            (
                'ALTER TABLE "docs_uneg" '
                f'{add}"sys_done_timestamp" TIMESTAMPTZ, '
                f'{add}"sys_flag" BOOLEAN, '
                f'{add}"sys_count" BIGINT, '
                f'{add}"sys_score" DOUBLE PRECISION, '
                f'{add}"sys_meta" JSONB, '
                f'{add}"sys_note" TEXT',
                None,
            )
        ]

    def test_ensure_map_doc_columns_when_new_fields_then_text_columns_sorted(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.ensure_map_doc_columns({"map_topic": "x", "map_abstract": "y", "z": 1})
        assert executed(cursor, pg_render_conn) == [
            (
                'ALTER TABLE "docs_uneg" ADD COLUMN IF NOT EXISTS "map_abstract" TEXT, '
                'ADD COLUMN IF NOT EXISTS "map_topic" TEXT',
                None,
            )
        ]

    def test_ensure_sys_chunk_columns_when_new_fields_then_added_to_chunks(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.ensure_sys_chunk_columns(
            {"sys_summary": "kept for chunks", "sys_data": {}, "sys_n": 2}
        )
        assert executed(cursor, pg_render_conn) == [
            (
                'ALTER TABLE "chunks_uneg" ADD COLUMN IF NOT EXISTS "sys_summary" TEXT, '
                'ADD COLUMN IF NOT EXISTS "sys_n" BIGINT',
                None,
            )
        ]

    def test_ensure_qdrant_legacy_columns_when_called_then_both_tables_altered(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.ensure_qdrant_legacy_columns()
        add = "ADD COLUMN IF NOT EXISTS sys_qdrant_legacy JSONB"
        assert executed(cursor, pg_render_conn) == [
            (f'ALTER TABLE "docs_uneg" {add}', None),
            (f'ALTER TABLE "chunks_uneg" {add}', None),
        ]


class TestStatsSql:
    def test_fetch_status_counts_when_called_then_grouped_by_status(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.fetch_status_counts()
        assert executed(cursor, pg_render_conn) == [
            (
                "SELECT sys_status AS status, COUNT(*) AS count "
                'FROM "docs_uneg" GROUP BY status',
                None,
            )
        ]

    def test_fetch_field_counts_when_column_then_column_quoted(self, pg_render_conn):
        client, cursor = make_pg_client()
        client.fetch_field_counts("map_organization")
        assert executed(cursor, pg_render_conn) == [
            (
                'SELECT "map_organization" AS field_value, COUNT(*) AS count '
                'FROM "docs_uneg" GROUP BY field_value',
                (),
            )
        ]

    def test_fetch_field_counts_when_sys_data_then_key_is_a_parameter(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.fetch_field_counts("sys_language", from_sys_data=True)
        assert executed(cursor, pg_render_conn) == [
            (
                "SELECT sys_data ->> %s AS field_value, COUNT(*) AS count "
                'FROM "docs_uneg" GROUP BY field_value',
                ("sys_language",),
            )
        ]

    def test_fetch_field_status_breakdown_when_column_then_column_quoted(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.fetch_field_status_breakdown("map_language")
        assert executed(cursor, pg_render_conn) == [
            (
                'SELECT "map_language" AS field_value, sys_status AS status, '
                'COUNT(*) AS count FROM "docs_uneg" GROUP BY field_value, status',
                (),
            )
        ]

    def test_fetch_field_status_breakdown_when_sys_data_then_key_is_a_parameter(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.fetch_field_status_breakdown("sys_file_format", from_sys_data=True)
        assert executed(cursor, pg_render_conn) == [
            (
                "SELECT sys_data ->> %s AS field_value, sys_status AS status, "
                'COUNT(*) AS count FROM "docs_uneg" GROUP BY field_value, status',
                ("sys_file_format",),
            )
        ]

    def test_fetch_field_counts_when_field_not_allowed_then_rejected_before_sql(self):
        client, cursor = make_pg_client()
        with pytest.raises(ValueError, match="Invalid map field"):
            client.fetch_field_counts("map_title; DROP TABLE docs_uneg")
        cursor.execute.assert_not_called()


CHUNK_SELECT = (
    "SELECT chunk_id, doc_id, sys_text, sys_page_num, sys_headings, "
    'tag_section_type, sys_taxonomies, sys_data FROM "chunks_uneg"'
)


class TestChunkSql:
    def test_upsert_chunk_when_extra_fields_then_insert_with_upsert(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client._ensured_chunk_sys_columns = {"sys_b", "sys_a"}
        client.upsert_chunk(
            chunk_id="c1",
            doc_id="d1",
            sys_text="text",
            sys_page_num=2,
            sys_headings=["H"],
            sys_heading_path=None,
            tag_section_type=None,
            sys_fields={"sys_b": {"x": 1}, "sys_a": 5},
            sys_qdrant_legacy={"old": True},
        )

        statements = executed(cursor, pg_render_conn)
        # ensure_qdrant_legacy_columns ran first (two ALTERs), then the upsert.
        assert len(statements) == 3
        text, values = statements[-1]
        assert text == (
            'INSERT INTO "chunks_uneg" ("chunk_id", "doc_id", "sys_text", '
            '"sys_page_num", "sys_headings", "tag_section_type", "sys_taxonomies", '
            '"sys_data", "sys_a", "sys_b", "sys_qdrant_legacy") '
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            'ON CONFLICT (chunk_id) DO UPDATE SET "doc_id" = EXCLUDED."doc_id", '
            '"sys_text" = EXCLUDED."sys_text", '
            '"sys_page_num" = EXCLUDED."sys_page_num", '
            '"sys_headings" = EXCLUDED."sys_headings", '
            '"tag_section_type" = EXCLUDED."tag_section_type", '
            '"sys_taxonomies" = EXCLUDED."sys_taxonomies", '
            '"sys_data" = EXCLUDED."sys_data", "sys_a" = EXCLUDED."sys_a", '
            '"sys_b" = EXCLUDED."sys_b", '
            '"sys_qdrant_legacy" = EXCLUDED."sys_qdrant_legacy"'
        )
        assert values[:4] == ["c1", "d1", "text", 2]
        assert values[8] == 5
        assert isinstance(values[9], Json) and values[9].adapted == {"x": 1}
        assert values[10].adapted == {"old": True}

    def test_merge_chunk_sys_fields_when_extras_then_each_set_from_a_parameter(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client._ensured_chunk_sys_columns = {"sys_n", "sys_taxonomies"}
        client.ensure_chunk_tag_section_type = lambda: None
        client.ensure_sys_chunk_taxonomies_column = lambda: None
        client.merge_chunk_sys_fields(
            chunk_id="c1",
            sys_fields={"sys_n": 3, "sys_taxonomies": {"skip": 1}},
            tag_section_type="findings",
            sys_taxonomies={"sdg": []},
        )

        [(text, values)] = executed(cursor, pg_render_conn)
        assert text == (
            'UPDATE "chunks_uneg" SET sys_data = sys_data || %s, '
            '"tag_section_type" = %s, "sys_taxonomies" = %s, "sys_n" = %s '
            "WHERE chunk_id = %s"
        )
        assert values[1:] == ["findings", values[2], 3, "c1"]
        assert values[2].adapted == {"sdg": []}

    def test_merge_chunk_sys_fields_when_no_extras_then_only_sys_data_set(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.merge_chunk_sys_fields(chunk_id="c1", sys_fields={})
        [(text, values)] = executed(cursor, pg_render_conn)
        assert text == (
            'UPDATE "chunks_uneg" SET sys_data = sys_data || %s WHERE chunk_id = %s'
        )
        assert values[1:] == ["c1"]

    def test_fetch_chunks_when_ids_then_one_placeholder_each(self, pg_render_conn):
        client, cursor = make_pg_client()
        client.fetch_chunks(["c1", None, "c2"])
        assert executed(cursor, pg_render_conn) == [
            (f"{CHUNK_SELECT} WHERE chunk_id IN (%s, %s)", ["c1", "c2"])
        ]

    def test_fetch_chunks_for_doc_when_called_then_filtered_by_doc(
        self, pg_render_conn
    ):
        client, cursor = make_pg_client()
        client.fetch_chunks_for_doc("d1")
        assert executed(cursor, pg_render_conn) == [
            (f"{CHUNK_SELECT} WHERE doc_id = %s", ("d1",))
        ]

    def test_delete_chunks_for_doc_when_called_then_delete_by_doc(self, pg_render_conn):
        client, cursor = make_pg_client()
        client.delete_chunks_for_doc("d1")
        assert executed(cursor, pg_render_conn) == [
            ('DELETE FROM "chunks_uneg" WHERE doc_id = %s', ("d1",))
        ]
