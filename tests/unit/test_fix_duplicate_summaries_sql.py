"""SQL sent by scripts/fixes/fix_duplicate_summaries.py.

fix_duplicate_summaries() runs against a mock database; the query it sends is
rendered with psycopg2's own quoting and compared with the SQL the script
sent before it composed its queries with psycopg2.sql.
"""

from unittest.mock import MagicMock, patch

import pytest

import scripts.fixes.fix_duplicate_summaries as fds
from tests.support.sql_render import render

SUMMARIZED_DOCS = (
    'SELECT doc_id, sys_data, map_title FROM "docs_uneg" '
    "WHERE sys_data ->> 'sys_full_summary' IS NOT NULL"
)


@pytest.mark.unit
class TestFixDuplicateSummariesSql:
    def test_summarized_docs_query_when_rendered_then_same_sql(self, pg_render_conn):
        query = fds.summarized_docs_query("docs_uneg")

        assert render(query, pg_render_conn) == SUMMARIZED_DOCS

    def test_fix_duplicate_summaries_when_no_docs_then_sends_same_sql(
        self, pg_render_conn
    ):
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cursor
        db = MagicMock()
        db.pg.docs_table = "docs_uneg"
        db.pg._get_conn.return_value.__enter__.return_value = conn

        with patch.object(fds, "get_db", return_value=db):
            fds.fix_duplicate_summaries("uneg", dry_run=True)

        (call,) = cursor.execute.call_args_list
        assert render(call.args[0], pg_render_conn) == SUMMARIZED_DOCS
