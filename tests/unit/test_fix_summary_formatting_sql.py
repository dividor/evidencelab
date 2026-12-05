"""The summary formatting fix builds its SQL with psycopg2's sql module.

The SQL text is the same as before, apart from the quoted table name; values
go in as parameters.
"""

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.support.sql_render import render

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "scripts"
    / "fixes"
    / "fix_summary_formatting.py"
)

SELECT_SQL = (
    'SELECT doc_id, sys_full_summary FROM "docs_uneg" '
    "WHERE sys_full_summary IS NOT NULL "
    "AND sys_full_summary != '' "
    "AND sys_full_summary !~ '^## Summary'"
)
UPDATE_SQL = 'UPDATE "docs_uneg" SET sys_full_summary = %s WHERE doc_id = %s'


@pytest.fixture(scope="module")
def summary_fix():
    spec = importlib.util.spec_from_file_location("fix_summary_formatting", SCRIPT)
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
class TestFixSummaryFormattingSql:
    def test_broken_summaries_query_when_rendered_then_matches_old_sql(
        self, summary_fix, pg_render_conn
    ):
        query = summary_fix.broken_summaries_query("docs_uneg")

        assert render(query, pg_render_conn) == SELECT_SQL

    def test_update_summary_query_when_rendered_then_matches_old_sql(
        self, summary_fix, pg_render_conn
    ):
        query = summary_fix.update_summary_query("docs_uneg")

        assert render(query, pg_render_conn) == UPDATE_SQL

    def test_fix_when_applied_then_updates_with_parameters(
        self, summary_fix, pg_render_conn, monkeypatch
    ):
        db, cursor = _db_returning([("d1", "# Summary\nText")])
        monkeypatch.setattr(summary_fix, "get_db", lambda source: db)

        summary_fix.fix_summaries("uneg", dry_run=False)

        calls = cursor.execute.call_args_list
        assert render(calls[0].args[0], pg_render_conn) == SELECT_SQL
        assert render(calls[1].args[0], pg_render_conn) == UPDATE_SQL
        fixed, doc_id = calls[1].args[1]
        assert doc_id == "d1"
        assert fixed == summary_fix.classify_and_fix("# Summary\nText")[1]
