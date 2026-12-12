"""SQL sent by scripts/fixes/fix_duplicate_countries.py.

The real functions run against a mock connection; the queries they send are
rendered with psycopg2's own quoting and compared with the SQL the script
sent before it composed its queries with psycopg2.sql.
"""

import json
from collections import Counter
from unittest.mock import MagicMock

import pytest

import scripts.fixes.fix_duplicate_countries as fdc
from tests.support.sql_render import render

REWRITE = {"Tanzania": "United Republic of Tanzania"}
OLD = "Tanzania; Kenya"
NEW = "United Republic of Tanzania; Kenya"

SCAN = "SELECT map_country, src_doc_raw_metadata->>'Country' FROM \"docs_wfp\""
SELECT_COLUMN = (
    'SELECT doc_id, map_country FROM "docs_wfp" '
    "WHERE map_country IS NOT NULL AND map_country <> ''"
)
UPDATE_COLUMN = (
    'UPDATE "docs_wfp" SET map_country = %s WHERE doc_id = %s AND map_country = %s'
)
SELECT_JSONB = (
    "SELECT doc_id, src_doc_raw_metadata->>'Country' FROM \"docs_wfp\" "
    "WHERE src_doc_raw_metadata->>'Country' IS NOT NULL "
    "AND src_doc_raw_metadata->>'Country' <> ''"
)
UPDATE_JSONB = (
    'UPDATE "docs_wfp" SET src_doc_raw_metadata = jsonb_set( '
    "src_doc_raw_metadata, '{Country}', %s::jsonb) "
    "WHERE doc_id = %s AND src_doc_raw_metadata->>'Country' = %s"
)


def _conn(fetchall_results):
    cursor = MagicMock()
    cursor.fetchall.side_effect = fetchall_results
    cursor.rowcount = 1
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    return conn, cursor


def _sent(cursor, pg_render_conn):
    return [
        (render(c.args[0], pg_render_conn), c.args[1] if len(c.args) > 1 else None)
        for c in cursor.execute.call_args_list
    ]


@pytest.mark.unit
class TestFixDuplicateCountriesSql:
    def test_pg_scan_tokens_when_called_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn([[(OLD, "Kenya")]])

        counts = fdc._pg_scan_tokens(conn, "docs_wfp")

        assert counts == Counter({"Tanzania": 1, "Kenya": 2})
        assert _sent(cursor, pg_render_conn) == [(SCAN, None)]

    def test_fix_postgres_when_applied_then_same_sql(self, pg_render_conn):
        conn, cursor = _conn([[("d1", OLD)], [("d1", OLD)]])

        stats = fdc.fix_postgres(conn, "wfp", REWRITE, apply=True)

        assert stats == {"map_country_rows": 1, "raw_metadata_rows": 1}
        assert _sent(cursor, pg_render_conn) == [
            (SELECT_COLUMN, None),
            (UPDATE_COLUMN, (NEW, "d1", OLD)),
            (SELECT_JSONB, None),
            (UPDATE_JSONB, (json.dumps(NEW), "d1", OLD)),
        ]
        conn.commit.assert_called_once()

    def test_fix_postgres_when_source_has_capitals_then_table_is_lowercase(
        self, pg_render_conn
    ):
        conn, cursor = _conn([[], []])

        fdc.fix_postgres(conn, "WFP", REWRITE, apply=False)

        assert _sent(cursor, pg_render_conn) == [
            (SELECT_COLUMN, None),
            (SELECT_JSONB, None),
        ]
