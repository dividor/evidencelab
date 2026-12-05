"""The maintenance scripts build their SQL with psycopg2's sql module.

Each test runs the script's real code with a stand-in connection, takes the
statement the script handed to ``cursor.execute`` and turns it into text with
psycopg2's own quoting. The expected text is what the script sent before it
used the sql module, with the table name now quoted.
"""

from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import scripts.maintenance.backfill_taxonomies as backfill
import scripts.maintenance.find_duplicate_chunks as find_dupes
import scripts.maintenance.optimize_postgres as optimize
import scripts.maintenance.reduce_long_summaries as reduce_summaries
import scripts.maintenance.wipe_taxonomy_data as wipe
import scripts.migration.backpopulate_document_taxonomies as backpopulate
from tests.support.sql_render import render


class _FakePg:
    """A PostgresClient stand-in that records every statement it is given."""

    def __init__(self, docs_table="docs_uneg", chunks_table="chunks_uneg", rows=()):
        self.docs_table = docs_table
        self.chunks_table = chunks_table
        self.cursor = MagicMock()
        self.cursor.fetchall.return_value = list(rows)
        self.cursor.fetchone.return_value = (0,)
        self.cursor.rowcount = 0
        self.conn = MagicMock()
        self.conn.cursor.return_value.__enter__.return_value = self.cursor

    @contextmanager
    def _get_conn(self):
        yield self.conn

    def ensure_sidecar_tables(self):
        return None

    def executed(self, conn):
        """Each call to ``cursor.execute`` as (rendered SQL, parameters)."""
        out = []
        for call in self.cursor.execute.call_args_list:
            params = call.args[1] if len(call.args) > 1 else None
            out.append((render(call.args[0], conn), params))
        return out


@pytest.mark.unit
class TestOptimizePostgresSql:
    def test_optimize_postgres_when_run_then_statements_match_old_sql(
        self, monkeypatch, pg_render_conn
    ):
        pg = _FakePg()
        monkeypatch.setattr(optimize, "PostgresClient", lambda source: pg)

        optimize.optimize_postgres("uneg")

        assert pg.executed(pg_render_conn) == [
            (
                "UPDATE \"docs_uneg\" SET sys_status = sys_data ->> 'sys_status' "
                "WHERE sys_status IS NULL AND sys_data ? 'sys_status';",
                None,
            ),
            (
                'UPDATE "docs_uneg" SET sys_status_timestamp = ( CASE '
                "WHEN sys_data ->> 'sys_status_timestamp' IS NOT NULL "
                "THEN (sys_data ->> 'sys_status_timestamp')::timestamptz "
                "ELSE NULL END ) "
                "WHERE sys_status_timestamp IS NULL AND sys_data ? 'sys_status_timestamp';",
                None,
            ),
            (
                'ALTER TABLE "docs_uneg" ADD COLUMN IF NOT EXISTS sys_file_format TEXT',
                None,
            ),
            (
                "UPDATE \"docs_uneg\" SET sys_file_format = sys_data ->> 'sys_file_format' "
                "WHERE sys_file_format IS NULL AND sys_data ? 'sys_file_format';",
                None,
            ),
            ('ANALYZE "docs_uneg"', None),
        ]


@pytest.mark.unit
class TestWipeTaxonomyDataSql:
    def test_wipe_taxonomy_data_when_run_then_clears_both_tables(
        self, monkeypatch, pg_render_conn
    ):
        pg = _FakePg()
        monkeypatch.setattr(wipe, "get_db", lambda source: SimpleNamespace(pg=pg))

        wipe.wipe_taxonomy_data("uneg")

        assert pg.executed(pg_render_conn) == [
            ('UPDATE "docs_uneg" SET sys_taxonomies = NULL', None),
            ('UPDATE "chunks_uneg" SET sys_taxonomies = NULL', None),
        ]


@pytest.mark.unit
class TestFindDuplicateChunksSql:
    def test_find_postgres_duplicates_when_dupes_then_queries_match_old_sql(
        self, monkeypatch, pg_render_conn
    ):
        pg = _FakePg()
        pg.cursor.fetchall.side_effect = [
            [("doc-1", "hash-1", 2)],
            [("c1", 1, "text"), ("c2", 1, "text")],
        ]
        monkeypatch.setattr(find_dupes, "PostgresClient", lambda source: pg)

        find_dupes.find_postgres_duplicates("uneg", verbose=True)

        assert pg.executed(pg_render_conn) == [
            ('SELECT COUNT(*) FROM "chunks_uneg"', None),
            (
                'SELECT doc_id, md5(sys_text), COUNT(*) AS cnt FROM "chunks_uneg" '
                "WHERE sys_text IS NOT NULL GROUP BY doc_id, md5(sys_text) "
                "HAVING COUNT(*) > 1 ORDER BY cnt DESC",
                None,
            ),
            (
                'SELECT chunk_id, sys_page_num, left(sys_text, 60) FROM "chunks_uneg" '
                "WHERE doc_id = %s AND md5(sys_text) = %s ORDER BY chunk_id",
                ("doc-1", "hash-1"),
            ),
        ]

    def test_compare_counts_when_run_then_count_query_matches_old_sql(
        self, monkeypatch, pg_render_conn
    ):
        pg = _FakePg()
        db = MagicMock()
        db.client.scroll.return_value = ([], None)
        monkeypatch.setattr(find_dupes, "PostgresClient", lambda source: pg)
        monkeypatch.setattr(find_dupes, "get_db", lambda source: db)

        find_dupes.compare_counts("uneg")

        assert pg.executed(pg_render_conn)[0] == (
            'SELECT doc_id, COUNT(*) FROM "chunks_uneg" GROUP BY doc_id',
            None,
        )


_BACKFILL_SELECT = (
    "SELECT doc_id, sys_full_summary, sys_stages, map_title, src_doc_raw_metadata "
    'FROM "docs_uneg"'
)


@pytest.mark.unit
class TestBackfillTaxonomiesSql:
    def test_select_docs_query_when_one_doc_then_filters_by_doc_id(
        self, pg_render_conn
    ):
        query, params = backfill.select_docs_query("docs_uneg", target_doc_id="d1")

        assert render(query, pg_render_conn) == f"{_BACKFILL_SELECT} WHERE doc_id = %s"
        assert params == ("d1",)

    def test_select_docs_query_when_records_then_one_placeholder_each(
        self, pg_render_conn
    ):
        query, params = backfill.select_docs_query(
            "docs_uneg", target_records=["a", "b", "c"]
        )

        assert render(query, pg_render_conn) == (
            f"{_BACKFILL_SELECT} WHERE doc_id IN (%s,%s,%s)"
        )
        assert params == ("a", "b", "c")

    def test_select_docs_query_when_no_target_then_indexed_with_summary(
        self, pg_render_conn
    ):
        query, params = backfill.select_docs_query("docs_uneg")

        assert render(query, pg_render_conn) == (
            f"{_BACKFILL_SELECT} WHERE sys_status = 'indexed' "
            "AND sys_full_summary IS NOT NULL ORDER BY sys_last_updated DESC"
        )
        assert params is None

    def test_backfill_taxonomies_when_run_then_uses_client_docs_table(
        self, monkeypatch, pg_render_conn
    ):
        pg = _FakePg(docs_table="docs_world_bank")
        monkeypatch.setattr(backfill, "get_db", lambda source: SimpleNamespace(pg=pg))

        backfill.backfill_taxonomies("world bank", target_doc_id="d1")

        sql_text, params = pg.executed(pg_render_conn)[0]
        assert 'FROM "docs_world_bank" WHERE doc_id = %s' in sql_text
        assert params == ("d1",)


@pytest.mark.unit
class TestDocsQueries:
    def test_summarised_docs_query_when_rendered_then_matches_old_sql(
        self, pg_render_conn
    ):
        query = reduce_summaries.summarised_docs_query("docs_uneg")

        assert render(query, pg_render_conn) == (
            'SELECT doc_id, sys_data, map_title FROM "docs_uneg" '
            "WHERE sys_data ->> 'sys_full_summary' IS NOT NULL"
        )

    def test_fix_long_summaries_when_run_then_queries_client_docs_table(
        self, monkeypatch, pg_render_conn
    ):
        pg = _FakePg()
        monkeypatch.setattr(
            reduce_summaries, "get_db", lambda source: SimpleNamespace(pg=pg)
        )

        reduce_summaries.fix_long_summaries("uneg", dry_run=True)

        assert pg.executed(pg_render_conn)[0] == (
            'SELECT doc_id, sys_data, map_title FROM "docs_uneg" '
            "WHERE sys_data ->> 'sys_full_summary' IS NOT NULL",
            None,
        )

    def test_tagged_docs_query_when_rendered_then_matches_old_sql(self, pg_render_conn):
        query = backpopulate.tagged_docs_query("docs_uneg")

        assert render(query, pg_render_conn) == (
            'SELECT doc_id, sys_taxonomies FROM "docs_uneg" '
            "WHERE sys_taxonomies IS NOT NULL ORDER BY doc_id"
        )

    def test_backpopulate_taxonomies_when_run_then_queries_client_docs_table(
        self, monkeypatch, pg_render_conn
    ):
        pg = _FakePg()
        db = MagicMock()
        db._load_pipeline_config.return_value = {"tag": {"taxonomies": {"sdg": {}}}}
        monkeypatch.setattr(backpopulate, "get_db", lambda source: db)
        monkeypatch.setattr(backpopulate, "PostgresClient", lambda source: pg)

        backpopulate.backpopulate_taxonomies("uneg", dry_run=True)

        assert pg.executed(pg_render_conn) == [
            (
                'SELECT doc_id, sys_taxonomies FROM "docs_uneg" '
                "WHERE sys_taxonomies IS NOT NULL ORDER BY doc_id",
                None,
            )
        ]
