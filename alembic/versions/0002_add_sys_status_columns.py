"""Add sys_status columns to docs tables.

Revision ID: 0002_add_sys_status_columns
Revises: 0001_create_sidecar_tables
Create Date: 2026-01-28 00:00:00
"""

from alembic import op  # type: ignore[attr-defined]

revision = "0002_add_sys_status_columns"
down_revision = "0001_create_sidecar_tables"
branch_labels = None
depends_on = None


# Each statement adds one column to docs_uneg unless it is already there.
# The SQL is fixed text: the table and column names are part of this
# migration, not values passed in.
_ADD_SYS_STATUS = """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'docs_uneg'
                  AND column_name = 'sys_status'
            ) THEN
                ALTER TABLE docs_uneg ADD COLUMN sys_status TEXT;
            END IF;
        END
        $$;
        """

_ADD_SYS_STATUS_TIMESTAMP = """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'docs_uneg'
                  AND column_name = 'sys_status_timestamp'
            ) THEN
                ALTER TABLE docs_uneg ADD COLUMN sys_status_timestamp TIMESTAMPTZ;
            END IF;
        END
        $$;
        """


def upgrade() -> None:
    op.execute(_ADD_SYS_STATUS)
    op.execute(_ADD_SYS_STATUS_TIMESTAMP)


def downgrade() -> None:
    op.drop_column("docs_uneg", "sys_status_timestamp")
    op.drop_column("docs_uneg", "sys_status")
