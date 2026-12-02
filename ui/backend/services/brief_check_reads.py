"""Read saved Brief checks without tying up the API or its database.

One open Testing page once took a deployment down. Every two seconds it asked
for a check's results, and each request loaded every saved brief in full to
check access to one, located every claim's quotes again (about 17 s of CPU for
213 claims) and held a database connection while it worked. Requests piled up
until the API had no connections left and the database ran out of memory.

These helpers keep such reads cheap and bounded:

- a brief's content is loaded only to count its sections and passages, once
  for each saved state of the brief (``brief_counts``);
- a check's results are built once at a time, however many requests ask for
  them (``shared``);
- no database connection is held while results are built (``check_detail``);
- quotes are located when a claim is graded and stored with its grade;
  ``stored_quote_checks`` adds them to a check saved before that.
"""

import asyncio
import logging
import uuid
from datetime import datetime
from typing import Any, Awaitable, Callable, Dict, Hashable, List, Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload, undefer
from starlette.concurrency import run_in_threadpool

from ui.backend.auth.db import async_session_factory
from ui.backend.auth.models import Brief
from ui.backend.auth.testing_models import BriefCitationCheck
from ui.backend.schemas.testing import (
    BriefCitationCheckDetail,
    BriefCitationCheckPassageRead,
)
from ui.backend.services.brief_claim_records import (
    check_rows,
    ensure_quote_checks,
    uses_claim_records,
)
from ui.backend.services.brief_fact_check import brief_changed
from ui.backend.services.citation_check_runner import count_cited_passages
from ui.backend.services.citation_fidelity import researched_sections

logger = logging.getLogger(__name__)

# How many briefs' content is loaded at a time to count them.
_COUNT_BATCH = 8

Counts = Tuple[int, int]

# (researched sections, cited passages) of each brief, with the time the brief
# was last saved when they were counted. A brief saved since is counted again.
_counts: Dict[uuid.UUID, Tuple[Optional[datetime], Counts]] = {}
_counting = asyncio.Lock()


def _count(content: Optional[Dict[str, Any]]) -> Counts:
    content = content or {}
    return len(researched_sections(content)), count_cited_passages(content)


def _saved_at(brief: Brief) -> Optional[datetime]:
    return brief.updated_at or brief.created_at


async def brief_counts(
    session: AsyncSession, briefs: List[Brief]
) -> Dict[uuid.UUID, Counts]:
    """Each brief's (researched sections, cited passages).

    ``briefs`` are loaded without their content. Content is read, a few briefs
    at a time, only for briefs not counted since they were last saved, so a
    page that lists briefs every few seconds reads no content at all.
    """
    saved = {brief.id: _saved_at(brief) for brief in briefs}
    async with _counting:
        stale = [
            brief_id
            for brief_id, at in saved.items()
            if brief_id not in _counts or _counts[brief_id][0] != at
        ]
        for start in range(0, len(stale), _COUNT_BATCH):
            rows = (
                await session.execute(
                    select(Brief.id, Brief.content).where(
                        Brief.id.in_(stale[start : start + _COUNT_BATCH])
                    )
                )
            ).all()
            counted = await run_in_threadpool(
                lambda rows=rows: {brief_id: _count(c) for brief_id, c in rows}
            )
            for brief_id, counts in counted.items():
                _counts[brief_id] = (saved[brief_id], counts)
    return {brief_id: _counts[brief_id][1] for brief_id in saved}


_builds: Dict[Hashable, "asyncio.Future[Any]"] = {}


def _finished(key: Hashable, build: "asyncio.Future[Any]") -> None:
    _builds.pop(key, None)
    if not build.cancelled():
        # Read the outcome, so a build nobody waited for is not reported as
        # an unretrieved error; every waiter gets it from its own await.
        build.exception()


async def shared(key: Hashable, build: Callable[[], Awaitable[Any]]) -> Any:
    """BUILD's result, running it once at a time for KEY.

    Requests for the same KEY that arrive while it runs wait for that run and
    get its result (or its error), so many open pages cost one build. A
    request that goes away does not stop the build for the others.
    """
    running = _builds.get(key)
    if running is None:
        running = asyncio.ensure_future(build())
        _builds[key] = running
        running.add_done_callback(lambda done: _finished(key, done))
    return await asyncio.shield(running)


async def stored_quote_checks(session: AsyncSession, check: BriefCitationCheck) -> None:
    """Make sure every claim grade of CHECK carries its quote results.

    A check graded before they were stored gets them here, once, and they are
    saved. ``check.section_results`` must be loaded.
    """
    sections = check.section_results or []
    if not await run_in_threadpool(ensure_quote_checks, sections):
        return
    logger.warning(
        "Brief check %s had no stored quote checks; located its quotes and saved them",
        check.id,
    )
    await session.execute(
        update(BriefCitationCheck)
        .where(BriefCitationCheck.id == check.id)
        .values(section_results=sections)
    )
    await session.commit()


def detail_read(
    check: BriefCitationCheck, current_version: Optional[int]
) -> BriefCitationCheckDetail:
    """CHECK as the Testing page shows it. Pure CPU work on loaded data."""
    from ui.backend.services.brief_score_metrics import factual_claim_metrics
    from ui.backend.services.saved_brief_evaluation import section_metrics

    detail = BriefCitationCheckDetail.model_validate(check)
    detail.brief_changed = brief_changed(check, current_version)
    if detail.section_results:
        detail.section_results = [
            {**s, **section_metrics(s), **factual_claim_metrics([s])}
            for s in detail.section_results
        ]
    if uses_claim_records(check):
        detail.passages = [
            BriefCitationCheckPassageRead.model_validate(row)
            for row in check_rows(check)
        ]
    return detail


def _detail_json(check: BriefCitationCheck, current_version: Optional[int]) -> bytes:
    return detail_read(check, current_version).model_dump_json().encode()


async def check_detail(
    check_id: uuid.UUID, current_version: Optional[int]
) -> Optional[bytes]:
    """One check with its results, as the JSON the Testing page receives, or
    None when the check is gone.

    The check is read in a session of its own, which is closed before the
    results are built: building them is CPU work that needs no connection.
    """
    async with async_session_factory() as session:
        check = await session.get(
            BriefCitationCheck,
            check_id,
            options=[
                undefer(BriefCitationCheck.section_results),
                selectinload(BriefCitationCheck.passages),
            ],
        )
        if check is None:
            return None
        if uses_claim_records(check):
            await stored_quote_checks(session, check)
    return await run_in_threadpool(_detail_json, check, current_version)
