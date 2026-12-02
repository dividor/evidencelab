"""Store each graded claim's quote results with saved Brief checks.

Locating a judge's quotes in the cited excerpts is slow (about 17 s of CPU
for a 213-claim check). It was done every time a check was opened. It is now
done once, when a claim is graded, and stored with the grade as
``quote_checks``. This adds them to the checks saved before that.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0050_stored_quote_checks"
down_revision = "0049_saved_brief_grades"
branch_labels = None
depends_on = None


def upgrade():
    from ui.backend.services.brief_claim_records import ensure_quote_checks

    conn = op.get_bind()
    ids = conn.scalars(
        sa.text(
            """
        SELECT id FROM brief_citation_checks
        WHERE summary_stats->>'claim_record_version' = '1'
        ORDER BY created_at
    """
        )
    ).all()
    # One check at a time: a long brief's results are megabytes.
    for check_id in ids:
        sections = conn.scalar(
            sa.text(
                """
            SELECT section_results FROM brief_citation_checks
            WHERE id = :id FOR UPDATE
        """
            ),
            {"id": check_id},
        )
        if not sections or not ensure_quote_checks(sections):
            continue
        conn.execute(
            sa.text(
                """
            UPDATE brief_citation_checks SET section_results = :sections
            WHERE id = :id
        """
            ).bindparams(sa.bindparam("sections", type_=JSONB)),
            {"id": check_id, "sections": sections},
        )


def downgrade():
    """Keep the stored quote results: older code ignores them."""
