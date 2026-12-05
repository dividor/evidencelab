"""The SQL-rendering test helper uses psycopg2's own quoting, with no database."""

import pytest
from psycopg2 import sql

from tests.support.sql_render import render, squash


@pytest.mark.unit
class TestSqlRenderSupport:
    def test_render_when_identifiers_then_driver_quotes_them(self, pg_render_conn):
        query = sql.SQL("SELECT {} FROM {} WHERE doc_id = %s").format(
            sql.Identifier("map_title"), sql.Identifier("docs_uneg")
        )

        assert render(query, pg_render_conn) == (
            'SELECT "map_title" FROM "docs_uneg" WHERE doc_id = %s'
        )

    def test_render_when_name_has_a_quote_then_it_is_doubled(self, pg_render_conn):
        query = sql.SQL("SELECT 1 FROM {}").format(sql.Identifier('odd"name'))

        assert render(query, pg_render_conn) == 'SELECT 1 FROM "odd""name"'

    def test_render_when_schema_qualified_then_each_part_quoted(self, pg_render_conn):
        query = sql.SQL("TRUNCATE {}").format(sql.Identifier("public", "docs_uneg"))

        assert render(query, pg_render_conn) == 'TRUNCATE "public"."docs_uneg"'

    def test_squash_when_layout_differs_then_text_matches(self):
        assert squash("SELECT  a\n   FROM t\n") == "SELECT a FROM t"
