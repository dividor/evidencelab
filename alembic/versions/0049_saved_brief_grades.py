"""Reconcile saved section results and counts with their recorded claim evidence."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0049_saved_brief_grades"
down_revision = "0048_brief_score_summaries"
branch_labels = None
depends_on = None


def _repair(section, check):
    from ui.backend.services.brief_experiment_claims import with_claim_verdicts
    from ui.backend.services.saved_brief_evaluation import unwritten_check
    from ui.backend.services.test_evaluators import factual_outcome

    if not section["actual_output"]["written"]:
        return unwritten_check(check)
    if not any(
        g.get("outcome") == "missing_source" for g in check.get("claim_grades", [])
    ):
        return check
    updated = with_claim_verdicts(check, section["brief_evidence"])
    grades = updated["claim_grades"]
    return {**updated, "error": False, **factual_outcome(grades)}


def upgrade():
    conn = op.get_bind()
    ids = conn.scalars(
        sa.text(
            """
        SELECT id FROM brief_citation_checks WHERE status = 'completed'
        AND summary_stats->>'claim_record_version' = '1'
        AND (summary_stats->'section_counts'->>'error')::integer > 0
    """
        )
    ).all()
    for check_id in ids:
        _repair_check(conn, check_id)


def _repair_check(conn, check_id):
    from ui.backend.services.brief_claim_records import (
        claim_passages,
        ensure_quote_checks,
    )
    from ui.backend.services.citation_check_runner import summarise
    from ui.backend.services.saved_brief_check_runner import section_summary
    from ui.backend.services.saved_brief_evaluation import section_status

    sections, stats = conn.execute(
        sa.text(
            """
        SELECT section_results, summary_stats FROM brief_citation_checks
        WHERE id = :id FOR UPDATE
    """
        ),
        {"id": check_id},
    ).one()
    changed = False
    for section in sections:
        if section["status"] != "error":
            continue
        checks = [_repair(section, check) for check in section["assertion_results"]]
        status = section_status(checks)
        changed |= status != section["status"] or checks != section["assertion_results"]
        section.update(assertion_results=checks, status=status)
    if not changed:
        return
    # Reading claim rows needs each grade's stored quote results.
    ensure_quote_checks(sections)
    rows = [row for _, _, row in claim_passages(sections)]
    counts = summarise(rows, 0, None)
    for key in ("verdicts", "not_judged", "by_section", "flagged", "flagged_share"):
        stats[key] = counts[key]
    stats.update(section_summary(sections))
    conn.execute(
        sa.text(
            """
        UPDATE brief_citation_checks SET section_results = :sections, summary_stats = :stats
        WHERE id = :id
    """
        ).bindparams(
            sa.bindparam("sections", type_=JSONB),
            sa.bindparam("stats", type_=JSONB),
        ),
        {"id": check_id, "sections": sections, "stats": stats},
    )


def downgrade():
    """Keep corrected grades when rolling back application code."""
