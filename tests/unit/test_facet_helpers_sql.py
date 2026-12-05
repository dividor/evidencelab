"""The PostgreSQL facet queries send the same SQL as before they used psycopg2.sql.

Each expected string is the SQL the old f-string code produced, with the table
and column names now quoted by the driver. The names are lowercase, so the
quoted and unquoted forms name the same table and column.
"""

from unittest.mock import MagicMock

import pytest

from tests.support.sql_render import render
from ui.backend.utils import facet_helpers


def _pg(rows=()):
    """A PostgresClient stand-in whose cursor records what it was asked to run."""
    pg = MagicMock()
    pg.docs_table = "docs_uneg"
    cur = MagicMock()
    cur.fetchall.return_value = list(rows)
    conn = pg._get_conn.return_value.__enter__.return_value
    conn.cursor.return_value.__enter__.return_value = cur
    return pg, cur


def _sent(cur, conn):
    """The rendered SQL and the parameters of the last execute() call."""
    args = cur.execute.call_args.args
    params = args[1] if len(args) > 1 else None
    return render(args[0], conn), params


@pytest.mark.unit
class TestFacetHelperSql:
    def test_build_facets_from_pg_when_called_then_sql_unchanged(self, pg_render_conn):
        pg, cur = _pg([("en", 3)])

        result = facet_helpers.build_facets_from_pg(pg, "sys_language")

        assert result == {"en": 3}
        assert _sent(cur, pg_render_conn) == (
            'SELECT "sys_language", COUNT(*) AS count FROM "docs_uneg" '
            'WHERE "sys_language" IS NOT NULL AND "sys_language" != \'\' '
            "AND (sys_data ->> 'sys_hidden')::boolean IS NOT TRUE "
            'GROUP BY "sys_language" ORDER BY count DESC',
            None,
        )

    def test_doc_ids_from_pg_field_when_called_then_sql_unchanged(self, pg_render_conn):
        pg, cur = _pg([("d1",)])

        result = facet_helpers.doc_ids_from_pg_field(pg, "sys_language", ["en", ""], 10)

        assert result == ["d1"]
        assert _sent(cur, pg_render_conn) == (
            'SELECT doc_id FROM "docs_uneg" WHERE "sys_language" = ANY(%s) LIMIT %s',
            (["en"], 10),
        )

    def test_doc_ids_from_pg_field_when_name_unsafe_then_no_query(self):
        pg, cur = _pg()

        assert facet_helpers.doc_ids_from_pg_field(pg, "Bad Name", ["en"]) == []
        cur.execute.assert_not_called()

    def test_doc_ids_from_pg_jsonb_when_called_then_sql_unchanged(self, pg_render_conn):
        pg, cur = _pg([("d2",)])

        result = facet_helpers.doc_ids_from_pg_jsonb(
            pg, "Evaluation category", ["CE"], 5
        )

        assert result == ["d2"]
        assert _sent(cur, pg_render_conn) == (
            'SELECT doc_id FROM "docs_uneg" '
            "WHERE src_doc_raw_metadata->>%s = ANY(%s) LIMIT %s",
            ("Evaluation category", ["CE"], 5),
        )

    def test_count_src_jsonb_field_when_called_then_sql_unchanged(self, pg_render_conn):
        pg, cur = _pg([("CE",), ("CE",), ("",)])

        result = facet_helpers.count_src_jsonb_field_for_doc_ids(
            pg, "Topic", ["d1", "d2"]
        )

        assert result == {"CE": 2}
        assert _sent(cur, pg_render_conn) == (
            'SELECT src_doc_raw_metadata->>%s FROM "docs_uneg" WHERE doc_id IN (%s, %s)',
            ["Topic", "d1", "d2"],
        )

    def test_count_sys_field_when_called_then_sql_unchanged(self, pg_render_conn):
        pg, cur = _pg([("en",), (None,)])

        result = facet_helpers.count_sys_field_for_doc_ids(
            pg, "sys_language", ["d1", "d2", "d3"]
        )

        assert result == {"en": 1}
        assert _sent(cur, pg_render_conn) == (
            'SELECT "sys_language" FROM "docs_uneg" WHERE doc_id IN (%s, %s, %s)',
            ["d1", "d2", "d3"],
        )

    def test_count_sys_field_when_not_sys_column_then_refused(self):
        pg, cur = _pg()

        with pytest.raises(ValueError):
            facet_helpers.count_sys_field_for_doc_ids(pg, "map_title", ["d1"])
        cur.execute.assert_not_called()

    def test_build_facets_from_pg_jsonb_when_called_then_sql_unchanged(
        self, pg_render_conn
    ):
        pg, cur = _pg([("CE", 4)])

        result = facet_helpers.build_facets_from_pg_jsonb(pg, "Evaluation category")

        assert result == {"CE": 4}
        assert _sent(cur, pg_render_conn) == (
            "SELECT src_doc_raw_metadata->>%s AS value, COUNT(*) AS count "
            'FROM "docs_uneg" WHERE src_doc_raw_metadata->>%s IS NOT NULL '
            "AND src_doc_raw_metadata->>%s != '' "
            "AND (sys_data ->> 'sys_hidden')::boolean IS NOT TRUE "
            "GROUP BY value ORDER BY count DESC",
            ("Evaluation category",) * 3,
        )
