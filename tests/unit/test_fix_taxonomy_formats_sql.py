"""The taxonomy format fix builds its SQL with psycopg2's sql module.

Before, the taxonomy key (e.g. ``sdg``) was pasted into the SQL as a quoted
string. It is now a ``%s`` parameter, which psycopg2 fills in as the same
quoted string, so the statement Postgres runs is unchanged. The table name is
quoted; it comes from the data source and is lowercase.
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
    / "fix_taxonomy_formats.py"
)

CASE_SQL = (
    "WHEN elem->>'code' = %s THEN jsonb_set(elem, '{name}', to_jsonb(%s::text)) "
    "WHEN elem->>'code' = %s THEN jsonb_set(elem, '{name}', to_jsonb(%s::text))"
)
EXISTS_SQL = (
    "(elem->>'code' = %s AND elem->>'name' != %s) OR "
    "(elem->>'code' = %s AND elem->>'name' != %s)"
)
ROWS_SQL = (
    'SELECT COUNT(*) FROM "docs_uneg" '
    "WHERE sys_taxonomies->%s IS NOT NULL "
    "AND jsonb_array_length(sys_taxonomies->%s) > 0"
)
TO_FIX_SQL = (
    'SELECT COUNT(*) FROM "docs_uneg" '
    "WHERE sys_taxonomies->%s IS NOT NULL "
    "AND EXISTS ( SELECT 1 FROM jsonb_array_elements(sys_taxonomies->%s) AS elem "
    " WHERE (elem->>'code' = %s AND elem->>'name' != %s) OR "
    "(elem->>'code' = %s AND elem->>'name' != %s))"
)
SAMPLE_SQL = (
    "SELECT elem->>'code', elem->>'name' "
    'FROM "docs_uneg", jsonb_array_elements(sys_taxonomies->%s) AS elem '
    "WHERE (elem->>'code' = %s AND elem->>'name' != %s) OR "
    "(elem->>'code' = %s AND elem->>'name' != %s) LIMIT 3"
)
UPDATE_SQL = (
    'UPDATE "docs_uneg" SET sys_taxonomies = jsonb_set( sys_taxonomies, '
    "ARRAY[%s]::text[], (SELECT jsonb_agg( "
    "CASE WHEN elem->>'code' = %s THEN jsonb_set(elem, '{name}', to_jsonb(%s::text)) "
    "WHEN elem->>'code' = %s THEN jsonb_set(elem, '{name}', to_jsonb(%s::text)) "
    "ELSE elem END ) "
    "FROM jsonb_array_elements(sys_taxonomies->%s) AS elem)) "
    "WHERE sys_taxonomies->%s IS NOT NULL "
    "AND EXISTS ( SELECT 1 FROM jsonb_array_elements(sys_taxonomies->%s) AS elem "
    " WHERE (elem->>'code' = %s AND elem->>'name' != %s) OR "
    "(elem->>'code' = %s AND elem->>'name' != %s))"
)
CODE_TO_NAME = {"sdg1": "SDG1 - No Poverty", "sdg2": "SDG2 - Zero Hunger"}
NAME_PARAMS = ["sdg1", "SDG1 - No Poverty", "sdg2", "SDG2 - Zero Hunger"]


@pytest.fixture(scope="module")
def tax():
    spec = importlib.util.spec_from_file_location("fix_taxonomy_formats", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _squash_spaces(text):
    return " ".join(text.split())


def _db(counts, samples):
    cursor = MagicMock()
    cursor.fetchone.side_effect = [(n,) for n in counts]
    cursor.fetchall.return_value = samples
    cursor.rowcount = 7
    cursor.__enter__ = lambda self: self
    cursor.__exit__ = lambda self, *a: False
    conn = MagicMock()
    conn.cursor.return_value = cursor
    conn.__enter__ = lambda self: self
    conn.__exit__ = lambda self, *a: False
    db = MagicMock()
    db.pg._get_conn.return_value = conn
    return db, cursor


@pytest.mark.unit
class TestTaxonomyQueries:
    def test_code_to_name_when_tag_has_code_prefix_then_name_part_kept(self, tax):
        names = tax.taxonomy_code_to_name(
            {"sdg1": "sdg1 - SDG1 - No Poverty", "x": "no separator"}
        )

        assert names == {"sdg1": "SDG1 - No Poverty", "x": "no separator"}

    def test_fix_clauses_when_rendered_then_codes_and_names_are_parameters(
        self, tax, pg_render_conn
    ):
        case_sql, case_params, exists_sql, exists_params = tax.taxonomy_fix_clauses(
            CODE_TO_NAME
        )

        assert render(case_sql, pg_render_conn) == CASE_SQL
        assert render(exists_sql, pg_render_conn) == EXISTS_SQL
        assert case_params == NAME_PARAMS
        assert exists_params == NAME_PARAMS

    def test_rows_query_when_rendered_then_key_is_a_parameter(
        self, tax, pg_render_conn
    ):
        query, params = tax.taxonomy_rows_query("docs_uneg", "sdg")

        assert render(query, pg_render_conn) == ROWS_SQL
        assert params == ["sdg", "sdg"]

    def test_rows_to_fix_query_when_rendered_then_matches_old_sql(
        self, tax, pg_render_conn
    ):
        _, _, exists_sql, exists_params = tax.taxonomy_fix_clauses(CODE_TO_NAME)

        query, params = tax.taxonomy_rows_to_fix_query(
            "docs_uneg", "sdg", exists_sql, exists_params
        )

        assert render(query, pg_render_conn) == _squash_spaces(TO_FIX_SQL)
        assert params == ["sdg", "sdg", *NAME_PARAMS]

    def test_sample_query_when_rendered_then_matches_old_sql(self, tax, pg_render_conn):
        _, _, exists_sql, exists_params = tax.taxonomy_fix_clauses(CODE_TO_NAME)

        query, params = tax.taxonomy_sample_query(
            "docs_uneg", "sdg", exists_sql, exists_params
        )

        assert render(query, pg_render_conn) == SAMPLE_SQL
        assert params == ["sdg", *NAME_PARAMS]

    def test_update_query_when_rendered_then_parameters_follow_placeholders(
        self, tax, pg_render_conn
    ):
        clauses = tax.taxonomy_fix_clauses(CODE_TO_NAME)

        query, params = tax.taxonomy_update_query("docs_uneg", "sdg", clauses)

        assert render(query, pg_render_conn) == _squash_spaces(UPDATE_SQL)
        assert params == ["sdg", *NAME_PARAMS, "sdg", "sdg", "sdg", *NAME_PARAMS]
        assert render(query, pg_render_conn).count("%s") == len(params)


@pytest.mark.unit
class TestFixPostgresTable:
    MAPPINGS = {
        "tag_sdg": {
            "sdg1": "sdg1 - SDG1 - No Poverty",
            "sdg2": "sdg2 - SDG2 - Zero Hunger",
        }
    }

    def test_fix_when_rows_need_fixing_then_runs_all_four_statements(
        self, tax, pg_render_conn
    ):
        db, cursor = _db(counts=[10, 3], samples=[("sdg1", "No Poverty")])

        scanned, fixed = tax.fix_postgres_table(db, "docs_uneg", self.MAPPINGS)

        calls = cursor.execute.call_args_list
        assert [render(c.args[0], pg_render_conn) for c in calls] == [
            ROWS_SQL,
            _squash_spaces(TO_FIX_SQL),
            SAMPLE_SQL,
            _squash_spaces(UPDATE_SQL),
        ]
        assert calls[3].args[1] == [
            "sdg",
            *NAME_PARAMS,
            "sdg",
            "sdg",
            "sdg",
            *NAME_PARAMS,
        ]
        assert (scanned, fixed) == (10, 7)

    def test_fix_when_dry_run_then_no_update(self, tax, pg_render_conn):
        db, cursor = _db(counts=[10, 3], samples=[])

        scanned, fixed = tax.fix_postgres_table(
            db, "docs_uneg", self.MAPPINGS, dry_run=True
        )

        assert cursor.execute.call_count == 3
        assert (scanned, fixed) == (10, 3)

    def test_fix_when_nothing_to_fix_then_stops_after_counting(self, tax):
        db, cursor = _db(counts=[10, 0], samples=[])

        tax.fix_postgres_table(db, "docs_uneg", self.MAPPINGS)

        assert cursor.execute.call_count == 2
