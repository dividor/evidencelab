"""Highlighting is not logged as activity. Run against the real database.

Each highlight call once wrote its own activity row. A brief with many cited
sentences asks for dozens of highlights a second, so the Activity tab filled
with thousands of rows that were nothing a person did. A call's tokens and
cost now go onto one total per person per day, which the LLM Usage tab counts
and the Activity tab leaves out.
"""

import asyncio
import io
from types import SimpleNamespace
from uuid import uuid4

import httpx
import openpyxl
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from ui.backend.auth import db as auth_db
from ui.backend.auth.models import User, UserActivity
from ui.backend.auth.users import current_superuser
from ui.backend.routes import activity as routes
from ui.backend.services import usage_recorder
from ui.backend.services.highlight_usage import record_highlight_usage
from ui.backend.services.usage_recorder import usage_cost
from ui.backend.utils.app_limits import limiter

pytestmark = [pytest.mark.integration, pytest.mark.asyncio]

# As many highlight calls as one brief sends at once, each with a connection
# of its own so they really do reach the database together.
CALLS = 20
USAGE = {"llm_model": "gpt-4.1-mini", "prompt_tokens": 900, "completion_tokens": 80}
TOTAL_LABEL = "Semantic highlighting (total for the day)"


@pytest_asyncio.fixture
async def db(monkeypatch):
    engine = create_async_engine(auth_db.DATABASE_URL, pool_size=CALLS, max_overflow=0)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(auth_db, "engine", engine)
    monkeypatch.setattr(auth_db, "async_session_factory", factory)
    monkeypatch.setattr(usage_recorder, "async_session_factory", factory)
    monkeypatch.setattr(limiter, "enabled", False)
    yield SimpleNamespace(engine=engine, factory=factory)
    await engine.dispose()


@pytest_asyncio.fixture
async def people(db):
    """Two signed-in people and a visitor's browser session, removed afterwards."""
    users = [
        User(id=uuid4(), email=f"{uuid4()}@example.org", hashed_password="unused")
        for _ in range(2)
    ]
    visitor = f"visitor-{uuid4()}"
    async with db.factory() as session:
        session.add_all(users)
        await session.commit()
    yield SimpleNamespace(first=users[0], second=users[1], visitor=visitor)
    async with db.factory() as session:
        await session.execute(
            delete(UserActivity).where(UserActivity.session_id == visitor)
        )
        # A user's activity rows go with the user.
        await session.execute(
            delete(User).where(User.__table__.c.id.in_([u.id for u in users]))
        )
        await session.commit()


async def _recorded():
    """Wait for the usage scheduled so far to be written."""
    await asyncio.gather(*list(usage_recorder._background_tasks))


async def _rows(db, *where):
    async with db.factory() as session:
        return (await session.scalars(select(UserActivity).where(*where))).all()


def _client(admin):
    app = FastAPI()
    app.include_router(routes.router, prefix="/activity")
    app.dependency_overrides[current_superuser] = lambda: admin
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://api", timeout=60
    )


async def test_twenty_highlight_calls_at_once_add_up_on_one_row(db, people):
    for _ in range(CALLS):
        record_highlight_usage(USAGE, people.first.id, "any-session")
    await _recorded()

    (total,) = await _rows(db, UserActivity.user_id == people.first.id)
    assert total.filters == {"type": "highlight"}
    assert total.query == TOTAL_LABEL
    assert total.prompt_tokens == CALLS * USAGE["prompt_tokens"]
    assert total.completion_tokens == CALLS * USAGE["completion_tokens"]
    assert total.cost_usd == CALLS * usage_cost(USAGE)


async def test_each_person_and_each_visitor_has_a_total_of_their_own(db, people):
    for _ in range(3):
        record_highlight_usage(USAGE, people.first.id, people.visitor)
        record_highlight_usage(USAGE, people.second.id, None)
        record_highlight_usage(USAGE, None, people.visitor)
    await _recorded()

    for owner in (
        UserActivity.user_id == people.first.id,
        UserActivity.user_id == people.second.id,
        UserActivity.session_id == people.visitor,
    ):
        (total,) = await _rows(db, owner)
        assert total.prompt_tokens == 3 * USAGE["prompt_tokens"]


async def test_the_activity_tab_lists_and_exports_no_highlight_total(db, people):
    searched = f"school meals {uuid4()}"
    async with db.factory() as session:
        session.add(
            UserActivity(user_id=people.first.id, search_id=uuid4(), query=searched)
        )
        await session.commit()
    record_highlight_usage(USAGE, people.first.id, None)
    await _recorded()
    # The total is stored, for the LLM Usage tab to count.
    assert len(await _rows(db, UserActivity.user_id == people.first.id)) == 2

    async with _client(people.first) as client:
        listed = await client.get(
            "/activity/all", params={"user_email": people.first.email}
        )
        exported = await client.get("/activity/export")

    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert [item["query"] for item in listed.json()["items"]] == [searched]

    assert exported.status_code == 200
    sheet = openpyxl.load_workbook(io.BytesIO(exported.content)).active
    header, *rows = sheet.iter_rows(values_only=True)
    email, query = header.index("User Email"), header.index("Query")
    assert [r[query] for r in rows if r[email] == people.first.email] == [searched]
    assert TOTAL_LABEL not in [r[query] for r in rows]
