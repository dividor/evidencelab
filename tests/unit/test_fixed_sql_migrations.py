"""Two early migrations run the same SQL now that it is written out as fixed text.

Migrations 0002 and 2a4d7830d56f used to fill table and column names into
their SQL with f-strings. The names are fixed parts of each migration, so the
SQL is now written out in full. These tests run upgrade() and downgrade() with
Alembic's ``op`` replaced, and compare each statement with what the old code
produced (spacing evened out).
"""

import importlib.util
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.support.sql_render import squash

_VERSIONS = Path(__file__).resolve().parents[2] / "alembic" / "versions"


def _executed(filename: str, step: str) -> list:
    """The SQL strings ``step`` passes to op.execute, in order."""
    spec = importlib.util.spec_from_file_location(filename, _VERSIONS / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = MagicMock()
    getattr(module, step)()
    return [squash(call.args[0]) for call in module.op.execute.call_args_list]


_ADD_SYS_STATUS = (
    "DO $$ BEGIN IF NOT EXISTS ( SELECT 1 FROM information_schema.columns "
    "WHERE table_schema = 'public' AND table_name = 'docs_uneg' "
    "AND column_name = 'sys_status' ) THEN ALTER TABLE docs_uneg "
    "ADD COLUMN sys_status TEXT; END IF; END $$;"
)

_ADD_SYS_STATUS_TIMESTAMP = (
    "DO $$ BEGIN IF NOT EXISTS ( SELECT 1 FROM information_schema.columns "
    "WHERE table_schema = 'public' AND table_name = 'docs_uneg' "
    "AND column_name = 'sys_status_timestamp' ) THEN ALTER TABLE docs_uneg "
    "ADD COLUMN sys_status_timestamp TIMESTAMPTZ; END IF; END $$;"
)

_CREATE_UNEG = (
    "DO $$ BEGIN IF EXISTS ( SELECT FROM pg_tables WHERE schemaname = 'public' "
    "AND tablename = 'docs_uneg' ) THEN "
    "CREATE INDEX IF NOT EXISTS ix_docs_uneg_title_trgm ON docs_uneg "
    "USING gin (map_title gin_trgm_ops); "
    "CREATE INDEX IF NOT EXISTS ix_docs_uneg_summary_trgm ON docs_uneg "
    "USING gin (sys_summary gin_trgm_ops); "
    "CREATE INDEX IF NOT EXISTS ix_docs_uneg_file_format "
    "ON docs_uneg((sys_data->>'sys_file_format')); "
    "CREATE INDEX IF NOT EXISTS ix_docs_uneg_toc_approved "
    "ON docs_uneg(((sys_data->>'sys_toc_approved')::boolean)); "
    "-- sys_taxonomies is added dynamically by the pipeline; "
    "-- only create index if column exists "
    "IF EXISTS ( SELECT 1 FROM information_schema.columns "
    "WHERE table_schema = 'public' AND table_name = 'docs_uneg' "
    "AND column_name = 'sys_taxonomies' ) THEN "
    "CREATE INDEX IF NOT EXISTS ix_docs_uneg_taxonomies ON docs_uneg "
    "USING gin (sys_taxonomies); END IF; END IF; END $$;"
)

_DROP_UNEG = (
    "DO $$ BEGIN IF EXISTS ( SELECT FROM pg_tables WHERE schemaname = 'public' "
    "AND tablename = 'docs_uneg' ) THEN "
    "DROP INDEX IF EXISTS ix_docs_uneg_title_trgm; "
    "DROP INDEX IF EXISTS ix_docs_uneg_summary_trgm; "
    "DROP INDEX IF EXISTS ix_docs_uneg_taxonomies; "
    "DROP INDEX IF EXISTS ix_docs_uneg_file_format; "
    "DROP INDEX IF EXISTS ix_docs_uneg_toc_approved; END IF; END $$;"
)


@pytest.mark.unit
class TestFixedSqlMigrations:
    def test_0002_upgrade_when_run_then_adds_both_columns_as_before(self):
        assert _executed("0002_add_sys_status_columns.py", "upgrade") == [
            _ADD_SYS_STATUS,
            _ADD_SYS_STATUS_TIMESTAMP,
        ]

    def test_2a4d_upgrade_when_run_then_indexes_each_table_as_before(self):
        statements = _executed("2a4d7830d56f_add_performance_indexes.py", "upgrade")

        assert statements[0] == "CREATE EXTENSION IF NOT EXISTS pg_trgm"
        assert statements[1] == _CREATE_UNEG
        # The other two tables get the same statement with their own name.
        assert statements[2:] == [
            _CREATE_UNEG.replace("docs_uneg", table)
            for table in ("docs_wb", "docs_gcf")
        ]

    def test_2a4d_downgrade_when_run_then_drops_each_tables_indexes_as_before(self):
        statements = _executed("2a4d7830d56f_add_performance_indexes.py", "downgrade")

        assert statements == [
            _DROP_UNEG.replace("docs_uneg", table)
            for table in ("docs_uneg", "docs_wb", "docs_gcf")
        ]
