"""A page that asks for a Brief check must not tie up the API or its database.

One open Testing page once took a deployment down. Every two seconds it asked
for a check's results; each request read every saved brief in full to check
access to one, rebuilt the results, and held a database connection while it
worked. Requests piled up until the API had no connections left and the
database ran out of memory. These tests run the routes against the real
database, with a deliberately small connection pool.
"""

import asyncio
import threading
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import delete, event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from tests.support.brief_checks import brief_content, claim_grades, graded_section
from ui.backend.auth import db as auth_db
from ui.backend.auth.models import Brief, User
from ui.backend.auth.testing_models import BriefCitationCheck
from ui.backend.auth.users import current_superuser
from ui.backend.routes import testing as routes
from ui.backend.services import brief_check_reads as reads
from ui.backend.services import brief_claim_records as records
from ui.backend.utils.app_limits import limiter

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# Far fewer connections than requests: a request that kept one while it
# waited would leave the others without.
POOL_SIZE = 5
REQUESTS = 20
SECTIONS = 3


@pytest_asyncio.fixture
async def db(monkeypatch):
    engine = create_async_engine(
        auth_db.DATABASE_URL, pool_size=POOL_SIZE, max_overflow=0, pool_timeout=10
    )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(auth_db, "engine", engine)
    monkeypatch.setattr(auth_db, "async_session_factory", factory)
    monkeypatch.setattr(reads, "async_session_factory", factory)
    monkeypatch.setattr(limiter, "enabled", False)
    yield SimpleNamespace(engine=engine, factory=factory)
    await engine.dispose()


async def _saved_check(db, *, quote_checks):
    """A user's brief with a completed check of it, committed."""
    owner = User(id=uuid4(), email=f"{uuid4()}@example.org", hashed_password="unused")
    content = brief_content(SECTIONS)
    sections = [graded_section(n, content) for n in range(SECTIONS)]
    if quote_checks:
        for section in sections:
            records.attach_quote_checks(section)
    async with db.factory() as session:
        session.add(owner)
        await session.flush()
        brief = Brief(user_id=owner.id, title="Readings", content=content)
        session.add(brief)
        await session.flush()
        check = BriefCitationCheck(
            brief_id=brief.id,
            brief_title=brief.title,
            check_kind="full",
            status="completed",
            summary_stats={"claim_record_version": 1},
            section_results=sections,
        )
        session.add(check)
        await session.commit()
    return SimpleNamespace(owner=owner, brief_id=brief.id, check_id=check.id)


async def _remove(db, saved):
    async with db.factory() as session:
        await session.execute(
            delete(BriefCitationCheck).where(BriefCitationCheck.id == saved.check_id)
        )
        await session.execute(delete(Brief).where(Brief.id == saved.brief_id))
        await session.execute(delete(User).where(User.__table__.c.id == saved.owner.id))
        await session.commit()


@pytest_asyncio.fixture
async def saved(db):
    saved = await _saved_check(db, quote_checks=True)
    yield saved
    await _remove(db, saved)


@pytest_asyncio.fixture
async def saved_before_quote_results(db):
    saved = await _saved_check(db, quote_checks=False)
    yield saved
    await _remove(db, saved)


def _client(owner):
    app = FastAPI()
    app.include_router(routes.router, prefix="/testing")
    app.dependency_overrides[current_superuser] = lambda: owner
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api", timeout=60
    )


async def _until(condition, what):
    for _ in range(400):
        if condition():
            return
        await asyncio.sleep(0.05)
    pytest.fail(f"Timed out waiting until {what}")


async def test_twenty_requests_for_a_check_build_it_once_and_hold_no_connection(
    db, saved, monkeypatch
):
    building, release = threading.Event(), threading.Event()
    builds, waiting = [], []
    build = reads._detail_json
    shared = reads.shared

    def slow_build(check, current_version):
        builds.append(check.id)
        building.set()
        assert release.wait(timeout=60)
        return build(check, current_version)

    async def counted(key, start):
        waiting.append(key)
        return await shared(key, start)

    monkeypatch.setattr(reads, "_detail_json", slow_build)
    monkeypatch.setattr(reads, "shared", counted)
    url = f"/testing/brief-checks/{saved.check_id}"
    async with _client(saved.owner) as client:
        requests = [asyncio.ensure_future(client.get(url)) for _ in range(REQUESTS)]
        try:
            await _until(
                lambda: len(waiting) == REQUESTS and building.is_set(),
                "every request waits for the one build",
            )
            # Twenty requests are waiting and not one holds a connection.
            assert db.engine.pool.checkedout() == 0
            # So the rest of the API still answers while the results are built.
            progress = await asyncio.wait_for(client.get(f"{url}/progress"), 20)
            assert progress.status_code == 200
            assert progress.json()["status"] == "completed"
            assert "section_results" not in progress.json()
        finally:
            release.set()
        responses = await asyncio.gather(*requests)

    assert [r.status_code for r in responses] == [200] * REQUESTS
    assert len({r.content for r in responses}) == 1
    assert builds == [saved.check_id]
    body = responses[0].json()
    assert len(body["section_results"]) == SECTIONS
    assert [p["quotes_verified"] for p in body["passages"]] == ["1/1", "0/1"] * SECTIONS
    assert db.engine.pool.checkedout() == 0


async def test_progress_and_the_list_of_briefs_read_no_brief_in_full(db, saved):
    statements = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(db.engine.sync_engine, "before_cursor_execute", record)
    url = f"/testing/brief-checks/{saved.check_id}"
    async with _client(saved.owner) as client:
        first = await client.get("/testing/briefs")
        counted = [s for s in statements if "briefs.content" in s]
        statements.clear()
        for _ in range(3):
            assert (await client.get(f"{url}/progress")).status_code == 200
            again = await client.get("/testing/briefs")
            assert (
                await client.get(
                    "/testing/brief-checks", params={"brief_id": str(saved.brief_id)}
                )
            ).status_code == 200

    assert first.status_code == 200 and again.json() == first.json()
    [listed] = first.json()
    assert (listed["researched_sections"], listed["cited_passages"]) == (
        SECTIONS,
        SECTIONS,
    )
    assert listed["last_check"]["id"] == str(saved.check_id)
    # The brief's content was read once, to count its sections and passages.
    assert len(counted) == 1
    # After that, asking again and again reads no brief and no results.
    assert statements
    assert not any("briefs.content" in s for s in statements)
    assert not any("section_results" in s for s in statements)


async def test_a_check_saved_without_quote_results_gets_them_once(
    db, saved_before_quote_results, monkeypatch
):
    saved = saved_before_quote_results
    url = f"/testing/brief-checks/{saved.check_id}"
    async with _client(saved.owner) as client:
        first = await client.get(url)
        async with db.factory() as session:
            sections = await session.scalar(
                select(BriefCitationCheck.section_results).where(
                    BriefCitationCheck.id == saved.check_id
                )
            )
        monkeypatch.setattr(
            records,
            "verify_quotes",
            lambda *a: pytest.fail("quotes located again on a later read"),
        )
        second = await client.get(url)

    # The same results either way (the database stores JSON keys in its own order).
    assert first.status_code == 200 and second.json() == first.json()
    stored = [
        [c["status"] for c in grade["quote_checks"]]
        for section in sections
        for grade in claim_grades(section)
    ]
    assert stored == [["verbatim"], ["missing"]] * SECTIONS
