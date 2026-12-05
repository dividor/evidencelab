"""SQL sent by scripts/fixes/fix_duplicate_chunks.py.

fix_duplicates() runs against a mock Postgres client and a mock Qdrant; the
queries it sends are rendered with psycopg2's own quoting and compared with
the SQL the script sent before it composed its queries with psycopg2.sql.
"""

from unittest.mock import MagicMock, patch

import pytest

import scripts.fixes.fix_duplicate_chunks as fdc
from tests.support.sql_render import render

COUNT = 'SELECT COUNT(*) FROM "chunks_uneg"'
DUPLICATE_IDS = (
    "SELECT chunk_id FROM ( SELECT chunk_id, ROW_NUMBER() OVER ( "
    "PARTITION BY doc_id, sys_page_num, md5(sys_text) ORDER BY chunk_id ) AS rn "
    'FROM "chunks_uneg" ) ranked WHERE rn > 1'
)
TOP_DOCS = (
    'SELECT c.doc_id, d.map_title, COUNT(*) as dupes FROM "chunks_uneg" c '
    'LEFT JOIN "docs_uneg" d ON c.doc_id = d.doc_id '
    "WHERE c.chunk_id IN (%s,%s) GROUP BY c.doc_id, d.map_title "
    "ORDER BY dupes DESC LIMIT 10"
)
DELETE = 'DELETE FROM "chunks_uneg" WHERE chunk_id IN (%s,%s)'


def _pg(cursor):
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    pg = MagicMock()
    pg.chunks_table = "chunks_uneg"
    pg.docs_table = "docs_uneg"
    pg._get_conn.return_value.__enter__.return_value = conn
    return pg


def _cursor():
    cursor = MagicMock()
    cursor.fetchone.side_effect = [(10,), (8,)]
    cursor.fetchall.side_effect = [[("c2",), ("c3",)], [("d1", "Title", 2)]]
    cursor.rowcount = 2
    return cursor


def _run(cursor, confirm):
    with (
        patch.object(fdc, "PostgresClient", return_value=_pg(cursor)),
        patch.object(fdc, "get_db") as get_db,
    ):
        get_db.return_value.client.count.return_value.count = 8
        return fdc.fix_duplicates("uneg", confirm=confirm)


def _sent(cursor, pg_render_conn):
    return [
        (render(c.args[0], pg_render_conn), c.args[1] if len(c.args) > 1 else None)
        for c in cursor.execute.call_args_list
    ]


@pytest.mark.unit
class TestFixDuplicatesSql:
    def test_fix_duplicates_when_dry_run_then_same_sql(self, pg_render_conn):
        cursor = _cursor()

        assert _run(cursor, confirm=False) == 2

        assert _sent(cursor, pg_render_conn) == [
            (COUNT, None),
            (DUPLICATE_IDS, None),
            (TOP_DOCS, ["c2", "c3"]),
        ]

    def test_fix_duplicates_when_confirmed_then_deletes_with_same_sql(
        self, pg_render_conn
    ):
        cursor = _cursor()

        assert _run(cursor, confirm=True) == 2

        assert _sent(cursor, pg_render_conn) == [
            (COUNT, None),
            (DUPLICATE_IDS, None),
            (TOP_DOCS, ["c2", "c3"]),
            (DELETE, ["c2", "c3"]),
            (COUNT, None),
        ]
