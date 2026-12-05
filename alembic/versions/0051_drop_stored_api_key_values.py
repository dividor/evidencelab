"""Stop keeping a readable copy of each admin-made API key.

Until now the full key was stored encrypted so an administrator could copy
it from the admin screen later. Anyone holding the database and the
encryption key, or any administrator's session, could therefore read every
live key. Keys are now shown once, when they are made, and only their
SHA-256 hash is kept. Existing keys keep working because sign-in checks the
hash, not the stored copy.

The downgrade adds the column back empty: the deleted copies cannot be
recovered.
"""

import sqlalchemy as sa

from alembic import op

revision = "0051_drop_stored_api_key_values"
down_revision = "0050_stored_quote_checks"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_column("api_keys", "key_value")


def downgrade():
    op.add_column(
        "api_keys",
        sa.Column("key_value", sa.String(512), nullable=True),
    )
