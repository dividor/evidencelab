"""The SDG separator fix builds its SQL with psycopg2's sql module.

The SQL text is the same as before, apart from layout and the quoted table
name; values go in as parameters.
"""

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.support.sql_render import render

SCRIPT = (
    Path(__file__).resolve().parents[2] / "scripts" / "fixes" / "fix_sdg_separators.py"
)

SELECT_SQL = (
    "SELECT doc_id, src_doc_raw_metadata->>'sdgs' as sdgs "
    'FROM "docs_uneg" '
    "WHERE src_doc_raw_metadata->>'sdgs' IS NOT NULL "
    "AND src_doc_raw_metadata->>'sdgs' != '' "
    "AND src_doc_raw_metadata->>'sdgs' NOT LIKE '%; %'"
)
UPDATE_SQL = (
    'UPDATE "docs_uneg" '
    "SET src_doc_raw_metadata = jsonb_set( src_doc_raw_metadata, '{sdgs}', "
    "to_jsonb(%s::text) ) WHERE doc_id = %s"
)


@pytest.fixture(scope="module")
def sdg():
    spec = importlib.util.spec_from_file_location("fix_sdg_separators", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _db_returning(rows):
    cursor = MagicMock()
    cursor.fetchall.return_value = rows
    cursor.__enter__ = lambda self: self
    cursor.__exit__ = lambda self, *a: False
    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__ = lambda self: self
    conn.__exit__ = lambda self, *a: False
    db = MagicMock()
    db.pg.docs_table = "docs_uneg"
    db.pg._get_conn.return_value = conn
    return db, cursor


@pytest.mark.unit
class TestFixSdgSeparatorsSql:
    def test_unseparated_sdgs_query_when_rendered_then_matches_old_sql(
        self, sdg, pg_render_conn
    ):
        query = sdg.unseparated_sdgs_query("docs_uneg")

        assert render(query, pg_render_conn) == SELECT_SQL

    def test_update_sdgs_query_when_rendered_then_matches_old_sql(
        self, sdg, pg_render_conn
    ):
        query = sdg.update_sdgs_query("docs_uneg")

        assert render(query, pg_render_conn) == UPDATE_SQL

    def test_fix_when_run_then_selects_and_updates_with_parameters(
        self, sdg, pg_render_conn, monkeypatch
    ):
        db, cursor = _db_returning([("d1", "SDG1 - No PovertySDG2 - Zero Hunger")])
        monkeypatch.setattr(sdg, "get_db", lambda source: db)

        sdg.fix_sdg_separators("uneg")

        calls = cursor.execute.call_args_list
        assert render(calls[0].args[0], pg_render_conn) == SELECT_SQL
        assert len(calls[0].args) == 1
        assert render(calls[1].args[0], pg_render_conn) == UPDATE_SQL
        assert calls[1].args[1] == ("SDG1 - No Poverty; SDG2 - Zero Hunger", "d1")

    def test_fix_when_dry_run_then_nothing_is_updated(
        self, sdg, pg_render_conn, monkeypatch
    ):
        db, cursor = _db_returning([("d1", "SDG1 - No PovertySDG2 - Zero Hunger")])
        monkeypatch.setattr(sdg, "get_db", lambda source: db)

        sdg.fix_sdg_separators("uneg", dry_run=True)

        assert cursor.execute.call_count == 1
