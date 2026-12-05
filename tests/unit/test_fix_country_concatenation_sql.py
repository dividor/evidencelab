"""SQL sent by scripts/fixes/fix_country_concatenation.py.

The script runs the real function against a mock connection; the queries it
sends are rendered with psycopg2's own quoting and compared with the SQL the
script sent before it composed its queries with psycopg2.sql.
"""

from unittest.mock import MagicMock

import pytest

import scripts.fixes.fix_country_concatenation as fcc
from tests.support.sql_render import render

SELECT_ALL = (
    'SELECT DISTINCT map_country FROM "docs_uneg" '
    "WHERE map_country IS NOT NULL AND map_country != ''"
)
SELECT_ONE = SELECT_ALL + " AND doc_id = %s"
UPDATE_ALL = 'UPDATE "docs_uneg" SET map_country = %s WHERE map_country = %s'
UPDATE_ONE = UPDATE_ALL + " AND doc_id = %s"


def _conn(values):
    cursor = MagicMock()
    cursor.fetchone.return_value = (1,)
    cursor.fetchall.return_value = [(v,) for v in values]
    cursor.rowcount = 1
    conn = MagicMock()
    conn.cursor.return_value = cursor
    return conn, cursor


def _composed_calls(cursor, pg_render_conn):
    """(rendered SQL, params) for each query after the column check."""
    out = []
    for call in cursor.execute.call_args_list[1:]:
        query = call.args[0]
        params = call.args[1] if len(call.args) > 1 else None
        out.append((render(query, pg_render_conn), params))
    return out


@pytest.mark.unit
class TestFixPostgresTableSql:
    def test_fix_postgres_table_when_all_docs_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn(["NepalIndia"])

        fixed = fcc.fix_postgres_table(conn, "docs_uneg", dry_run=False)

        assert fixed == 1
        assert _composed_calls(cursor, pg_render_conn) == [
            (SELECT_ALL, None),
            (UPDATE_ALL, ("Nepal; India", "NepalIndia")),
        ]
        conn.commit.assert_called_once()

    def test_fix_postgres_table_when_one_doc_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn(["NepalIndia"])

        fcc.fix_postgres_table(conn, "docs_uneg", dry_run=False, file_id=42)

        assert _composed_calls(cursor, pg_render_conn) == [
            (SELECT_ONE, ("42",)),
            (UPDATE_ONE, ("Nepal; India", "NepalIndia", "42")),
        ]

    def test_fix_postgres_table_when_dry_run_then_only_selects(self, pg_render_conn):
        conn, cursor = _conn(["NepalIndia"])

        fcc.fix_postgres_table(conn, "docs_uneg", dry_run=True)

        assert _composed_calls(cursor, pg_render_conn) == [(SELECT_ALL, None)]
        conn.commit.assert_not_called()
