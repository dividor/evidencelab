"""Reading saved Brief checks must stay cheap and bounded.

One open Testing page once took a deployment down: every request located every
claim's quotes again, read every brief in full, and held a database connection
while it worked.
"""

import asyncio
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from tests.support.brief_checks import claim_grades, graded_section
from ui.backend.services import brief_check_reads as reads
from ui.backend.services import brief_claim_records as records

pytestmark = pytest.mark.unit


def _section():
    return graded_section()


def _grades(section):
    return claim_grades(section)


class TestStoredQuoteChecks:
    def test_attach_when_graded_then_each_grade_carries_its_quote_results(self):
        section = _section()

        assert records.attach_quote_checks(section) is True

        statuses = [[c["status"] for c in g["quote_checks"]] for g in _grades(section)]
        assert statuses == [["verbatim"], ["missing"]]

    def test_attach_when_already_stored_then_nothing_is_located_again(
        self, monkeypatch
    ):
        section = _section()
        records.attach_quote_checks(section)
        monkeypatch.setattr(
            records, "verify_quotes", lambda *a: pytest.fail("quotes located again")
        )

        assert records.attach_quote_checks(section) is False
        assert records.ensure_quote_checks([section]) is False

    def test_reading_a_check_when_stored_then_never_locates_quotes(self, monkeypatch):
        from ui.backend.services import citation_check_runner, citation_fidelity

        section = _section()
        records.attach_quote_checks(section)
        for module in (records, citation_check_runner):
            monkeypatch.setattr(
                module, "verify_quotes", lambda *a: pytest.fail("located on a read")
            )
        monkeypatch.setattr(
            citation_fidelity,
            "locate_quote",
            lambda *a: pytest.fail("located on a read"),
        )

        rows = [row for _, _, row in records.claim_passages([section])]

        assert [r["quotes_verified"] for r in rows] == ["1/1", "0/1"]
        assert [r["quote_not_in_source"] for r in rows] == [False, True]
        assert [q["status"] for q in rows[0]["supporting_quotes"]] == ["verbatim"]

    def test_reading_a_check_when_stored_then_same_rows_as_locating_afresh(self):
        from ui.backend.services.citation_check_runner import passage_record

        section = _section()
        records.attach_quote_checks(section)
        claims = {c["claim_id"]: c for c in records._claims(section)}

        for _, passage, row in records.claim_passages([section]):
            grade = next(g for g in _grades(section) if g["claim_id"] == row["id"])
            fresh = passage_record(
                row["passage_id"],
                records._passage(section, claims[row["id"]]),
                dict(
                    verdict=row["verdict"],
                    explanation=grade["reason"],
                    problems=grade.get("unmet", []),
                    confidence=None,
                    supporting_quotes=grade["supporting_quotes"],
                ),
            )
            for key in ("supporting_quotes", "quotes_verified", "quote_not_in_source"):
                assert row[key] == fresh[key]

    def test_reading_a_check_when_not_stored_then_fails_loudly(self):
        section = _section()

        with pytest.raises(ValueError, match="no stored quote checks"):
            list(records.claim_passages([section]))

    def test_reading_a_check_when_stored_results_do_not_match_then_fails(self):
        section = _section()
        records.attach_quote_checks(section)
        _grades(section)[0]["quote_checks"] = []

        with pytest.raises(ValueError, match="do not match its quotes"):
            list(records.claim_passages([section]))

    def test_rows_when_read_then_the_grade_is_sent_without_stored_results(self):
        section = _section()
        records.attach_quote_checks(section)

        rows = [row for _, _, row in records.claim_passages([section])]

        assert all("quote_checks" not in row["grade"] for row in rows)

    def test_attach_when_an_older_grade_is_resolved_then_checks_the_shown_quotes(self):
        section = _section()
        grade = _grades(section)[1]
        grade.update(outcome="missing_source")

        records.attach_quote_checks(section)
        rows = [row for _, _, row in records.claim_passages([section])]

        # The resolved grade shows no quotes, so none were checked for it.
        assert grade["quote_checks"] == []
        assert rows[1]["supporting_quotes"] == []


class TestShared:
    @pytest.mark.asyncio
    async def test_shared_when_many_ask_at_once_then_builds_once(self):
        started = 0
        release = asyncio.Event()

        async def build():
            nonlocal started
            started += 1
            await release.wait()
            return b"results"

        waiting = [asyncio.ensure_future(reads.shared("k", build)) for _ in range(20)]
        await asyncio.sleep(0)
        release.set()

        assert await asyncio.gather(*waiting) == [b"results"] * 20
        assert started == 1

    @pytest.mark.asyncio
    async def test_shared_when_finished_then_the_next_request_builds_again(self):
        calls = []

        async def build():
            calls.append(1)
            return len(calls)

        assert await reads.shared("k", build) == 1
        assert await reads.shared("k", build) == 2

    @pytest.mark.asyncio
    async def test_shared_when_keys_differ_then_each_builds(self):
        async def build(value):
            await asyncio.sleep(0)
            return value

        results = await asyncio.gather(
            reads.shared("a", lambda: build(1)), reads.shared("b", lambda: build(2))
        )

        assert results == [1, 2]

    @pytest.mark.asyncio
    async def test_shared_when_build_fails_then_every_waiter_gets_the_error(self):
        async def build():
            await asyncio.sleep(0)
            raise RuntimeError("could not build")

        results = await asyncio.gather(
            *[reads.shared("k", build) for _ in range(3)], return_exceptions=True
        )

        assert [str(r) for r in results] == ["could not build"] * 3
        assert "k" not in reads._builds

    @pytest.mark.asyncio
    async def test_shared_when_one_request_goes_away_then_the_others_still_get_it(
        self,
    ):
        release = asyncio.Event()

        async def build():
            await release.wait()
            return "built"

        gone = asyncio.ensure_future(reads.shared("k", build))
        stays = asyncio.ensure_future(reads.shared("k", build))
        await asyncio.sleep(0)
        gone.cancel()
        release.set()

        assert await stays == "built"


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _ContentSession:
    """Stands in for a session: hands out brief content by id, and counts."""

    def __init__(self, content):
        self.content = content
        self.loaded = []

    async def execute(self, statement):
        ids = list(statement.compile().params.values())[0]
        self.loaded.append(list(ids))
        return _Rows([(i, self.content[i]) for i in ids])


def _brief(saved_at):
    return SimpleNamespace(id=uuid.uuid4(), updated_at=saved_at, created_at=saved_at)


class TestBriefCounts:
    @pytest.fixture(autouse=True)
    def _fresh(self, monkeypatch):
        monkeypatch.setattr(reads, "_counts", {})
        monkeypatch.setattr(reads, "_count", lambda content: (content["n"], 7))

    @pytest.mark.asyncio
    async def test_counts_when_listed_again_then_reads_no_content(self):
        at = datetime(2026, 11, 30, tzinfo=timezone.utc)
        briefs = [_brief(at) for _ in range(3)]
        session = _ContentSession({b.id: {"n": i} for i, b in enumerate(briefs)})

        first = await reads.brief_counts(session, briefs)
        second = await reads.brief_counts(session, briefs)

        assert first == second == {b.id: (i, 7) for i, b in enumerate(briefs)}
        assert sum(len(ids) for ids in session.loaded) == 3

    @pytest.mark.asyncio
    async def test_counts_when_a_brief_is_saved_again_then_counts_only_that_one(self):
        at = datetime(2026, 11, 30, tzinfo=timezone.utc)
        briefs = [_brief(at) for _ in range(2)]
        session = _ContentSession({b.id: {"n": 1} for b in briefs})
        await reads.brief_counts(session, briefs)
        session.loaded.clear()
        briefs[0].updated_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        session.content[briefs[0].id] = {"n": 5}

        counts = await reads.brief_counts(session, briefs)

        assert session.loaded == [[briefs[0].id]]
        assert counts[briefs[0].id] == (5, 7)

    @pytest.mark.asyncio
    async def test_counts_when_many_briefs_then_reads_a_few_at_a_time(self):
        at = datetime(2026, 11, 30, tzinfo=timezone.utc)
        briefs = [_brief(at) for _ in range(reads._COUNT_BATCH * 2 + 1)]
        session = _ContentSession({b.id: {"n": 0} for b in briefs})

        await reads.brief_counts(session, briefs)

        assert [len(ids) for ids in session.loaded] == [
            reads._COUNT_BATCH,
            reads._COUNT_BATCH,
            1,
        ]


class TestDetailRead:
    def test_detail_when_claims_recorded_then_rows_come_from_stored_results(
        self, monkeypatch
    ):
        from ui.backend.services import citation_fidelity

        section = _section()
        records.attach_quote_checks(section)
        now = datetime(2026, 11, 30, tzinfo=timezone.utc)
        check = SimpleNamespace(
            id=uuid.uuid4(),
            brief_id=uuid.uuid4(),
            brief_title="A brief",
            data_source="demo",
            created_by_user_id=None,
            judge_model="model",
            model_combo=None,
            brief_version_number=3,
            check_kind="full",
            status="completed",
            summary_stats={"claim_record_version": 1},
            started_at=now,
            finished_at=now,
            created_at=now,
            section_results=[deepcopy(section)],
            passages=[],
        )
        monkeypatch.setattr(
            citation_fidelity,
            "locate_quote",
            lambda *a: pytest.fail("located on a read"),
        )

        detail = reads.detail_read(check, 3)

        assert detail.brief_changed is False
        assert [p.quotes_verified for p in detail.passages] == ["1/1", "0/1"]
        assert len(detail.section_results) == 1
