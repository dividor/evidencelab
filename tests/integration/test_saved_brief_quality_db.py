"""The saved check grades its pinned version and preserves historical citation checks."""

import json
from io import BytesIO
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import pytest_asyncio
from openpyxl import load_workbook
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from ui.backend.auth.db import DATABASE_URL
from ui.backend.auth.models import Brief, User
from ui.backend.auth.testing_models import BriefCitationCheck, BriefCitationCheckPassage
from ui.backend.services import brief_fact_check, citation_check_runner, test_runner
from ui.backend.services.brief_citations_convert import convert_legacy
from ui.backend.services.brief_claim_records import check_rows
from ui.backend.services.brief_version_store import ensure_version
from ui.backend.services.saved_brief_check_runner import run_full_check

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def session():
    engine = create_async_engine(DATABASE_URL)
    try:
        async with engine.connect() as conn:
            outer = await conn.begin()
            async with AsyncSession(
                conn, expire_on_commit=False, join_transaction_mode="create_savepoint"
            ) as db:
                yield db
            await outer.rollback()
    finally:
        await engine.dispose()


def content(text):
    return convert_legacy(
        dict(
            title="Meter test",
            query="Meter test",
            sections=[
                dict(
                    id="s",
                    title="Readings",
                    level=1,
                    status="done",
                    content=text,
                    sources=[
                        dict(
                            index=1,
                            text="Output rose.",
                            title="Log",
                            docId="d",
                            chunkId="c",
                        )
                    ],
                )
            ],
        )
    )[0]


async def test_saved_and_historical_check_remain_distinct_after_an_edit(
    session, monkeypatch
):
    owner = User(id=uuid4(), email=f"{uuid4()}@example.org", hashed_password="unused")
    session.add(owner)
    await session.flush()
    brief = Brief(
        user_id=owner.id,
        title="Meter test",
        content=content("Output rose [1]. Losses tripled."),
    )
    session.add(brief)
    await session.flush()
    v = await ensure_version(session, brief)
    await session.flush()
    values = dict(
        brief_id=brief.id,
        brief_title=brief.title,
        brief_version_id=v.id,
        brief_version_number=v.number,
    )
    historical = BriefCitationCheck(
        **values,
        status="completed",
        summary_stats={"total": 1},
        passages=[
            BriefCitationCheckPassage(
                passage_id=1,
                brief_section="Readings",
                passage="Output rose.",
                citations="1",
                documents="Log",
                sources=[
                    dict(index=1, title="Original log", excerpt="Historical entry.")
                ],
                dangling_citations="",
                verdict="partially_supported",
                flagged=True,
                confidence=0.75,
                problems=["Older finding."],
                explanation="Original assessment.",
                supporting_quotes=[],
                quotes_verified="0/0",
                quote_not_in_source=False,
            )
        ],
    )
    check = BriefCitationCheck(**values, check_kind="full", status="pending")
    session.add_all([historical, check])
    await session.commit()
    brief.content = content("Edited after starting the check [1].")
    await session.commit()

    async def judge(prompt, model, system, **kwargs):
        if "Claims to grade" in prompt:
            return json.dumps(
                {
                    "claims": [
                        {
                            "claim": 1,
                            "factual": True,
                            "reason": "Recorded.",
                            "score": 1,
                            "unmet": [],
                            "supporting_quotes": [
                                {"citation": 1, "quote": "Output rose."}
                            ],
                        },
                        {
                            "claim": 2,
                            "factual": True,
                            "reason": "No citation.",
                            "score": 0,
                            "unmet": ["Losses tripled"],
                        },
                    ]
                }
            ), {"prompt_tokens": 12}
        if '"negatives"' in system and '"positives"' in system:
            return (
                '{"negatives":[],"positives":["Matches the assigned readings."],"score":1}',
                {"prompt_tokens": 3},
            )
        return '{"reason":"Clear.","unmet":[],"score":1}', {"prompt_tokens": 3}

    monkeypatch.setattr(test_runner, "_judge_call", judge)
    monkeypatch.setattr(citation_check_runner, "_record_check_usage", AsyncMock())
    await run_full_check(session, check)
    await session.refresh(
        check, ["section_results", "passages", "summary_stats", "status"]
    )
    assert check.status == "completed" and check.summary_stats["prompt_tokens"] == 18
    assert check.summary_stats["section_counts"] == {"pass": 0, "fail": 1, "error": 0}
    [result] = check.section_results
    assert result["actual_output"]["summary"] == "Output rose [1]. Losses tripled."
    assert [check["type"] for check in result["assertion_results"]] == [
        "brief_structure",
        "brief_length",
        "brief_overlap",
        "brief_factual",
        "brief_relevance",
        "brief_voice",
        "brief_writing",
    ]
    assert not check.passages
    claims = check_rows(check)
    assert [r["verdict"] for r in claims] == ["supported", "unsupported"]
    assert claims[0]["quotes_verified"] == "1/1"
    assert not (await brief_fact_check.fact_check(session, brief))["marks"]
    await session.refresh(
        historical, ["section_results", "summary_stats", "check_kind", "passages"]
    )
    assert historical.check_kind == "citation" and historical.section_results is None
    assert historical.summary_stats == {"total": 1}
    [old] = check_rows(historical)
    assert old["confidence"] == 0.75 and old["explanation"] == "Original assessment."
    original_book = load_workbook(
        BytesIO(citation_check_runner.build_review_workbook([old], []))
    )
    assert original_book.sheetnames == ["Flagged", "All judgements", "Summary"]
    assert "claim_id" not in next(original_book["All judgements"].values)
    evidence = await brief_fact_check.fact_check_evidence(
        session, brief, historical.id, 1
    )
    assert evidence["evidence"][0]["segments"][0]["text"] == "Historical entry."

    brief.content = content("Output rose [1]. Losses tripled.")
    marks = (await brief_fact_check.fact_check(session, brief))["marks"]
    book = load_workbook(
        BytesIO(
            citation_check_runner.build_review_workbook(
                claims, check.summary_stats["by_section"], check.section_results
            )
        )
    )
    columns, *rows = book["All judgements"].values
    for mark, claim, values in zip(marks, claims, rows, strict=True):
        row = dict(zip(columns, values))
        assert row["claim_id"] == claim["id"] == mark["claim_id"]
        assert row["verdict"] == claim["verdict"] == mark["verdict"]
        assert row["explanation"] == claim["explanation"] == mark["explanation"]
    assert len(marks) == 2
    assert len(list(book["Flagged"].values)) == 2


async def test_sections_and_progress_become_visible_together_before_the_next_grade(
    session, monkeypatch
):
    from sqlalchemy import select

    from ui.backend.services import saved_brief_check_runner as runner

    owner = User(id=uuid4(), email=f"{uuid4()}@example.org", hashed_password="unused")
    material = content("Output rose.")
    material["sections"].append(
        {**material["sections"][0], "id": "second", "title": "Methods"}
    )
    brief = Brief(user_id=owner.id, title="Two sections", content=material)
    session.add(owner)
    await session.flush()
    session.add(brief)
    await session.flush()
    v = await ensure_version(session, brief)
    await session.flush()
    check = BriefCitationCheck(
        brief_id=brief.id,
        brief_title=brief.title,
        brief_version_id=v.id,
        brief_version_number=v.number,
        check_kind="full",
        status="pending",
    )
    session.add(check)
    await session.commit()

    async def grade(output, position, missing_voice, model):
        row = (
            await session.execute(
                select(
                    BriefCitationCheck.section_results, BriefCitationCheck.summary_stats
                ).where(BriefCitationCheck.id == check.id)
            )
        ).one()
        progress = row.summary_stats["progress"]
        assert progress["completed"] == len(row.section_results) == position
        assert [s["heading"] for s in progress["remaining_sections"]] == [
            "Readings",
            "Methods",
        ][position:]
        if position:
            assert row.section_results[0]["assertion_results"][0]["claim_grades"][0][
                "passed"
            ]
        return [
            dict(
                type="brief_factual",
                passed=True,
                score=1,
                claim_grades=[dict(claim=1, passed=True, score=1, reason="Confirmed.")],
            )
        ]

    monkeypatch.setattr(runner, "grade_saved_section", grade)
    monkeypatch.setattr(citation_check_runner, "_record_check_usage", AsyncMock())
    await runner.run_full_check(session, check)
    await session.refresh(check, ["section_results", "summary_stats"])
    assert [s["section_id"] for s in check.section_results] == ["s", "second"]
    assert (
        "progress" not in check.summary_stats and check.summary_stats["pass_rate"] == 1
    )


async def test_missing_source_migration_updates_claims_sections_and_summary_together(
    session,
):
    from sqlalchemy import text

    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from ui.backend.services.brief_experiment_claims import brief_claim_evidence

    conn = await session.connection()
    await conn.execute(
        text(
            "CREATE TEMP TABLE brief_citation_checks "
            "(id int, status text, section_results jsonb, summary_stats jsonb) ON COMMIT DROP"
        )
    )
    output = dict(
        capability="brief", written=True, sources=[], summary="Costs fell [?99]."
    )
    evidence = brief_claim_evidence(output)
    claim_id = str(uuid4())
    evidence["paragraphs"][0][0]["claim_id"] = claim_id
    grade = dict(
        claim=1,
        claim_id=claim_id,
        passage_id=1,
        error=True,
        outcome="missing_source",
        verdict="cannot_assess",
        reason="Missing excerpt.",
    )
    factual = dict(
        type="brief_factual",
        error=True,
        claim_grades=[grade],
        message="Missing excerpt.",
    )
    section = dict(
        section_id="s",
        heading="Costs",
        status="error",
        actual_output=output,
        brief_evidence=evidence,
        assertion_results=[factual],
    )
    stats = dict(claim_record_version=1, section_counts=dict(error=1), total_tokens=10)
    await conn.execute(
        text(
            "INSERT INTO brief_citation_checks VALUES "
            "(1, 'completed', CAST(:sections AS jsonb), CAST(:stats AS jsonb))"
        ),
        {"sections": json.dumps([section]), "stats": json.dumps(stats)},
    )

    migration = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "0049_saved_brief_grades"
    )

    def upgrade(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration.module.upgrade()

    await conn.run_sync(upgrade)
    query = text("SELECT section_results, summary_stats FROM brief_citation_checks")
    sections, summary = (await conn.execute(query)).one()
    [fixed] = sections[0]["assertion_results"]
    assert (
        sections[0]["status"] == "fail" and not fixed["error"] and not fixed["passed"]
    )
    assert fixed["claim_grades"][0]["claim_id"] == claim_id
    assert summary["section_counts"] == {"pass": 0, "fail": 1, "error": 0}
    assert summary["verdicts"]["unsupported"] == 1 and summary["not_judged"] == 0
    assert summary["total_tokens"] == 10
    await conn.run_sync(upgrade)
    assert (await conn.execute(query)).one() == (sections, summary)


async def test_quote_check_migration_stores_results_once_for_saved_checks(session):
    from sqlalchemy import text

    from alembic.config import Config
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from alembic.script import ScriptDirectory
    from ui.backend.services.brief_claim_records import claim_passages
    from ui.backend.services.brief_experiment_claims import brief_claim_evidence

    conn = await session.connection()
    await conn.execute(
        text(
            "CREATE TEMP TABLE brief_citation_checks "
            "(id int, created_at int, section_results jsonb, summary_stats jsonb) "
            "ON COMMIT DROP"
        )
    )
    output = dict(
        capability="brief",
        written=True,
        summary="Output rose [1].",
        sources=[dict(index=1, text="Output rose by a third.", docId="d1")],
    )
    evidence = brief_claim_evidence(output)
    claim_id = str(uuid4())
    evidence["paragraphs"][0][0]["claim_id"] = claim_id
    grade = dict(
        claim=1,
        claim_id=claim_id,
        passage_id=1,
        score=1,
        passed=True,
        verdict="supported",
        reason="In the log.",
        supporting_quotes=[dict(citation=1, quote="Output rose by a third")],
    )
    section = dict(
        section_id="s",
        heading="Output",
        status="pass",
        actual_output=output,
        brief_evidence=evidence,
        assertion_results=[dict(type="brief_factual", claim_grades=[grade])],
    )
    insert = text(
        "INSERT INTO brief_citation_checks VALUES "
        "(:id, :id, CAST(:sections AS jsonb), CAST(:stats AS jsonb))"
    )
    # A check with claim records, and an older citation check without them.
    await conn.execute(
        insert,
        {
            "id": 1,
            "sections": json.dumps([section]),
            "stats": json.dumps(dict(claim_record_version=1)),
        },
    )
    await conn.execute(
        insert, {"id": 2, "sections": "null", "stats": json.dumps(dict(total=1))}
    )

    migration = ScriptDirectory.from_config(Config("alembic.ini")).get_revision(
        "0050_stored_quote_checks"
    )

    def upgrade(connection):
        with Operations.context(MigrationContext.configure(connection)):
            migration.module.upgrade()

    await conn.run_sync(upgrade)
    query = text("SELECT section_results FROM brief_citation_checks ORDER BY id")
    stored, untouched = (await conn.execute(query)).scalars().all()
    [saved_grade] = stored[0]["assertion_results"][0]["claim_grades"]
    assert [c["status"] for c in saved_grade["quote_checks"]] == ["verbatim"]
    assert untouched is None
    # Reading the migrated check needs no further work on its quotes.
    [(_, _, row)] = list(claim_passages(stored))
    assert row["quotes_verified"] == "1/1"
    await conn.run_sync(upgrade)
    assert (await conn.execute(query)).scalars().all() == [stored, untouched]
