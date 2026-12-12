"""SQL sent by scripts/fixes/fix_language_detection.py.

The real functions run against a mock connection; the queries they send are
rendered with psycopg2's own quoting and compared with the SQL the script
sent before it composed its queries with psycopg2.sql.
"""

from unittest.mock import MagicMock, patch

import pytest

import scripts.fixes.fix_language_detection as fld
from tests.support.sql_render import render

SCAN = (
    'SELECT doc_id, map_title, sys_language, sys_filepath FROM "docs_uneg" '
    "WHERE sys_filepath IS NOT NULL AND sys_language IS NOT NULL"
)
ORDER = " ORDER BY sys_language, map_title"
UPDATE = 'UPDATE "docs_uneg" SET sys_language = %s WHERE doc_id = %s'
SYNC = 'SELECT doc_id, sys_language FROM "docs_uneg" WHERE sys_language IS NOT NULL'


def _conn():
    cursor = MagicMock()
    cursor.fetchall.return_value = []
    conn = MagicMock()
    conn.cursor.return_value = cursor
    return conn, cursor


def _sent(cursor, pg_render_conn):
    return [
        (render(c.args[0], pg_render_conn), c.args[1] if len(c.args) > 1 else None)
        for c in cursor.execute.call_args_list
    ]


@pytest.mark.unit
class TestFixLanguageDetectionSql:
    def test_scan_documents_when_all_languages_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn()

        with patch.object(fld, "get_pg_connection", return_value=conn):
            assert fld.scan_documents("uneg") == []

        assert _sent(cursor, pg_render_conn) == [(SCAN + ORDER, ())]

    def test_scan_documents_when_one_language_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn()

        with patch.object(fld, "get_pg_connection", return_value=conn):
            fld.scan_documents("uneg", current_lang="French")

        assert _sent(cursor, pg_render_conn) == [
            (SCAN + " AND sys_language = %s" + ORDER, ("French",))
        ]

    def test_apply_postgres_when_changes_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn()
        changes = [("d1", "T", "English", "French", 0.9)]

        with patch.object(fld, "get_pg_connection", return_value=conn):
            assert fld.apply_postgres("uneg", changes) == 1

        assert _sent(cursor, pg_render_conn) == [(UPDATE, ("French", "d1"))]
        conn.commit.assert_called_once()

    def test_sync_qdrant_from_postgres_when_no_rows_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn()

        with patch.object(fld, "get_pg_connection", return_value=conn):
            fld.sync_qdrant_from_postgres("uneg")

        assert _sent(cursor, pg_render_conn) == [(SYNC, None)]

    def test_docs_table_name_when_source_has_capitals_then_lowercase(self):
        assert fld.docs_table_name("UNEG") == "docs_uneg"
