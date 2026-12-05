"""SQL sent by scripts/fixes/fix_macroman_mojibake.py.

scan_and_fix() runs against a mock connection; the queries it sends are
rendered with psycopg2's own quoting and compared with the SQL the script
sent before it composed its queries with psycopg2.sql.
"""

import json
from unittest.mock import MagicMock, patch

import pytest

import scripts.fixes.fix_macroman_mojibake as fmm
from pipeline.utilities.text_cleaning import _MACROMAN_MARKERS
from tests.support.sql_render import render

UPDATE_TEXT = 'UPDATE "chunks_uneg" SET sys_text = %s WHERE chunk_id = %s'
UPDATE_TEXT_AND_DATA = (
    'UPDATE "chunks_uneg" SET sys_text = %s, sys_data = %s::jsonb WHERE chunk_id = %s'
)


# One LIKE per marker in _MACROMAN_MARKERS (five of them).
SCAN_SQL = (
    'SELECT chunk_id, doc_id, sys_text, sys_data FROM "chunks_uneg" '
    "WHERE sys_text IS NOT NULL AND (sys_text LIKE %s OR sys_text LIKE %s "
    "OR sys_text LIKE %s OR sys_text LIKE %s OR sys_text LIKE %s)"
)


def _conn(rows):
    cursor = MagicMock()
    cursor.fetchall.return_value = rows
    conn = MagicMock()
    conn.cursor.return_value = cursor
    return conn, cursor


def _sent(cursor, pg_render_conn):
    return [
        (render(c.args[0], pg_render_conn), c.args[1])
        for c in cursor.execute.call_args_list
    ]


@pytest.mark.unit
class TestFixMacromanMojibakeSql:
    def test_scan_and_fix_when_dry_run_then_same_scan_sql(self, pg_render_conn):
        conn, cursor = _conn([])

        with patch.object(fmm, "get_pg_connection", return_value=conn):
            assert fmm.scan_and_fix("UNEG", dry_run=True) == 0

        ((query, params),) = _sent(cursor, pg_render_conn)
        assert len(_MACROMAN_MARKERS) == 5
        assert query == SCAN_SQL
        assert sorted(params) == sorted(f"%{ch}%" for ch in _MACROMAN_MARKERS)

    def test_scan_and_fix_when_applied_then_same_update_sql(self, pg_render_conn):
        clean = (
            "plain text"  # unchanged sys_text, for the row where only sys_data changes
        )
        bad = "lˆ paritŽ"
        fixed = "là parité"
        data = {"sys_chunk_elements": [{"text": bad}]}
        rows = [("c1", "d1", bad, None), ("c2", "d1", clean, data)]
        conn, cursor = _conn(rows)

        with patch.object(fmm, "get_pg_connection", return_value=conn):
            assert fmm.scan_and_fix("uneg", dry_run=False) == 2

        sent = _sent(cursor, pg_render_conn)
        new_data = json.dumps({"sys_chunk_elements": [{"text": fixed}]})
        assert sent[1:] == [
            (UPDATE_TEXT, (fixed, "c1")),
            (UPDATE_TEXT_AND_DATA, (clean, new_data, "c2")),
        ]
