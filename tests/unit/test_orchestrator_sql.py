"""The two statements the pipeline orchestrator sends to Postgres itself.

They are built with psycopg2's ``sql`` module; each expected text is the
statement sent before that change, with the table name now quoted.
"""

from unittest.mock import MagicMock, patch

import pytest

from pipeline.orchestrator import core_docs, core_processing
from tests.support.pg_client_stub import executed

pytestmark = pytest.mark.unit


def _db_with_cursor():
    db = MagicMock()
    db.pg.docs_table = "docs_uneg"
    cursor = MagicMock()
    cursor.fetchone.return_value = None
    conn = db.pg._get_conn.return_value.__enter__.return_value
    conn.cursor.return_value.__enter__.return_value = cursor
    return db, cursor


class TestOrchestratorSql:
    def test_ocr_fallback_when_failed_doc_then_status_reset_to_downloaded(
        self, pg_render_conn
    ):
        db, cursor = _db_with_cursor()
        failed = {"summarize_failed": [{"id": "d1"}], "parse_failed": []}
        with patch.object(
            core_docs, "get_docs_by_status", side_effect=lambda _db, s, _r: failed[s]
        ):
            docs = core_docs._collect_ocr_fallback_docs(db, recent_first=False)

        assert docs == [{"id": "d1", "sys_status": "downloaded"}]
        assert executed(cursor, pg_render_conn) == [
            (
                'UPDATE "docs_uneg" SET sys_status = %s WHERE doc_id = %s',
                ("downloaded", "d1"),
            )
        ]

    def test_resolve_metadata_id_when_no_match_then_none_after_one_lookup(
        self, pg_render_conn
    ):
        db, cursor = _db_with_cursor()

        assert core_processing._resolve_metadata_id(db, "34364658") is None
        assert executed(cursor, pg_render_conn) == [
            (
                'SELECT doc_id FROM "docs_uneg" '
                "WHERE src_doc_raw_metadata->>'id' = %s "
                "OR src_doc_raw_metadata->>'node_id' = %s "
                "OR src_doc_raw_metadata->>'doc_id' = %s LIMIT 1",
                ("34364658", "34364658", "34364658"),
            )
        ]
