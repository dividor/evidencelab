"""Tests for the server-side LLM usage recorder
(``ui.backend.services.usage_recorder``)."""

import logging
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from ui.backend.services.usage_recorder import has_usage, record_llm_usage, usage_cost
from ui.backend.utils.llm_footprint import FOOTPRINT_ROW_COLUMNS, estimate_footprint

pytestmark = pytest.mark.unit


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


class _FakeSession:
    """Async-context-manager session stub for the recorder's upsert path."""

    def __init__(self, existing=None):
        self.existing = existing
        self.added = []
        self.executed = []
        self.committed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False

    async def execute(self, stmt):
        self.executed.append(stmt)
        result = MagicMock()
        result.scalars.return_value.first.return_value = self.existing
        return result

    def add(self, row):
        self.added.append(row)

    async def commit(self):
        self.committed = True


def _factory(session):
    return lambda: session


def _existing_row(**overrides):
    defaults = {
        "user_id": None,
        "session_id": "sess-1",
        "search_id": uuid.uuid4(),
        "filters": {"type": "brief"},
        "llm_model": "gpt-4.1-mini",
        "prompt_tokens": 1000,
        "completion_tokens": 200,
        "cost_usd": Decimal("0.000720"),
        **{column: None for column in FOOTPRINT_ROW_COLUMNS},
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


_USAGE = {"llm_model": "gpt-4.1-mini", "prompt_tokens": 1000, "completion_tokens": 500}
# 1000 * 0.0004/1k + 500 * 0.0016/1k
_USAGE_COST = Decimal("0.001200")


# ---------------------------------------------------------------------------
# has_usage / usage_cost
# ---------------------------------------------------------------------------


class TestUsagePayloadHelpers:
    def test_has_usage_when_tokens_present_then_true(self):
        assert has_usage({"prompt_tokens": 1}) is True
        assert has_usage({"completion_tokens": 2}) is True

    def test_has_usage_when_empty_or_model_only_then_false(self):
        assert has_usage(None) is False
        assert has_usage({}) is False
        assert has_usage({"llm_model": "gpt-4.1-mini"}) is False
        assert has_usage({"prompt_tokens": 0, "completion_tokens": 0}) is False

    def test_has_usage_when_malformed_counts_then_false(self):
        assert has_usage({"prompt_tokens": "abc"}) is False
        assert has_usage({"prompt_tokens": -5}) is False

    def test_usage_cost_matches_pricing_table(self):
        assert usage_cost(_USAGE) == _USAGE_COST

    def test_usage_cost_unknown_model_is_none(self):
        assert usage_cost({"llm_model": "mystery", "prompt_tokens": 10}) is None

    def test_usage_cost_prices_writer_and_checker_tokens_separately(self):
        writer = {"llm_model": "gpt-4.1-mini", "prompt_tokens": 1000}
        checker = {"llm_model": "nova-2-lite", "completion_tokens": 2000}
        root = {
            "llm_model": "gpt-4.1-mini",
            "prompt_tokens": 1000,
            "completion_tokens": 2000,
        }
        assert usage_cost({**root, "model_usage": [writer, checker]}) == (
            usage_cost(writer) + usage_cost(checker)
        )


# ---------------------------------------------------------------------------
# record_llm_usage
# ---------------------------------------------------------------------------


class TestRecordLlmUsage:
    @pytest.mark.asyncio
    async def test_record_when_limit_set_and_model_unpriced_then_logs_error_and_writes(
        self, monkeypatch, caplog
    ):
        from ui.backend.services.ai_daily_limit import LIMIT_ENV, UNPRICED_CALL_LOG

        monkeypatch.setenv(LIMIT_ENV, "25")
        session = _FakeSession(existing=None)
        with caplog.at_level(
            logging.ERROR, logger="ui.backend.services.ai_daily_limit"
        ):
            recorded = await record_llm_usage(
                usage={"llm_model": "qwen2.5-7b-instruct", "prompt_tokens": 50},
                activity_type="search",
                query="q",
                session_factory=_factory(session),
            )
        assert recorded is True
        assert len(session.added) == 1
        assert session.added[0].cost_usd is None
        assert f"{UNPRICED_CALL_LOG}: the call to qwen2.5-7b-instruct" in caplog.text

    @pytest.mark.asyncio
    async def test_record_when_limit_unset_and_model_unpriced_then_no_error(
        self, monkeypatch, caplog
    ):
        from ui.backend.services.ai_daily_limit import LIMIT_ENV

        monkeypatch.delenv(LIMIT_ENV, raising=False)
        with caplog.at_level(
            logging.ERROR, logger="ui.backend.services.ai_daily_limit"
        ):
            await record_llm_usage(
                usage={"llm_model": "qwen2.5-7b-instruct", "prompt_tokens": 50},
                activity_type="search",
                query="q",
                session_factory=_factory(_FakeSession(existing=None)),
            )
        assert caplog.records == []

    @pytest.mark.asyncio
    async def test_record_when_no_tokens_then_skips(self):
        session = _FakeSession()
        recorded = await record_llm_usage(
            usage={"llm_model": "gpt-4.1-mini"},
            activity_type="evaluation",
            query="q",
            session_factory=_factory(session),
        )
        assert recorded is False
        assert session.added == []
        assert session.committed is False

    @pytest.mark.asyncio
    async def test_record_when_no_existing_row_then_inserts_typed_row(self):
        session = _FakeSession(existing=None)
        run_id = uuid.uuid4()
        user_id = uuid.uuid4()
        recorded = await record_llm_usage(
            usage=_USAGE,
            activity_type="evaluation",
            query="Evaluation: exp (run 3)",
            user_id=user_id,
            search_id=run_id,
            filters_extra={"run_number": 3},
            session_factory=_factory(session),
        )
        assert recorded is True
        assert session.committed is True
        (row,) = session.added
        assert row.search_id == run_id
        assert row.user_id == user_id
        assert row.query == "Evaluation: exp (run 3)"
        assert row.filters == {"run_number": 3, "type": "evaluation"}
        assert row.llm_model == "gpt-4.1-mini"
        assert row.prompt_tokens == 1000
        assert row.completion_tokens == 500
        assert row.cost_usd == _USAGE_COST

    @pytest.mark.asyncio
    async def test_record_when_trace_url_given_then_stored_on_new_row(self):
        session = _FakeSession(existing=None)
        recorded = await record_llm_usage(
            usage=_USAGE,
            activity_type="assistant-basic",
            query="q",
            session_id="sess-1",
            search_id=uuid.uuid4(),
            trace_url="https://tracing.example.org/r/abc",
            session_factory=_factory(session),
        )
        assert recorded is True
        (row,) = session.added
        assert row.trace_url == "https://tracing.example.org/r/abc"

    @pytest.mark.asyncio
    async def test_record_when_trace_url_given_then_existing_row_updated(self):
        existing = _existing_row(trace_url="https://tracing.example.org/r/old")
        session = _FakeSession(existing=existing)
        await record_llm_usage(
            usage=_USAGE,
            activity_type=None,
            query="q",
            session_id="sess-1",
            search_id=existing.search_id,
            trace_url="https://tracing.example.org/r/new",
            session_factory=_factory(session),
        )
        assert existing.trace_url == "https://tracing.example.org/r/new"

    @pytest.mark.asyncio
    async def test_record_when_no_trace_url_then_existing_link_kept(self):
        existing = _existing_row(trace_url="https://tracing.example.org/r/old")
        session = _FakeSession(existing=existing)
        await record_llm_usage(
            usage=_USAGE,
            activity_type=None,
            query="q",
            session_id="sess-1",
            search_id=existing.search_id,
            session_factory=_factory(session),
        )
        assert existing.trace_url == "https://tracing.example.org/r/old"

    @pytest.mark.asyncio
    async def test_record_when_row_exists_then_accumulates(self):
        existing = _existing_row()
        session = _FakeSession(existing=existing)
        recorded = await record_llm_usage(
            usage=_USAGE,
            activity_type="brief",
            query="ignored for existing rows",
            session_id="sess-1",
            search_id=existing.search_id,
            session_factory=_factory(session),
        )
        assert recorded is True
        assert session.added == []  # accumulated in place, no new row
        assert existing.prompt_tokens == 2000
        assert existing.completion_tokens == 700
        assert existing.cost_usd == Decimal("0.000720") + _USAGE_COST
        # Existing filters are never touched on accumulation.
        assert existing.filters == {"type": "brief"}

    @pytest.mark.asyncio
    async def test_record_adds_each_calls_footprint_from_its_own_model(self):
        # gpt-4.1-mini is covered by EcoLogits; gemini-2.0-flash has no basis,
        # so its output tokens are counted as unestimated instead.
        existing = _existing_row()
        session = _FakeSession(existing=existing)
        for usage in (
            _USAGE,
            {
                "llm_model": "gemini-2.0-flash",
                "prompt_tokens": 10,
                "completion_tokens": 300,
            },
            _USAGE,
        ):
            await record_llm_usage(
                usage=usage,
                activity_type="brief",
                query="q",
                session_id="sess-1",
                search_id=existing.search_id,
                session_factory=_factory(session),
            )
        one_call = estimate_footprint("gpt-4.1-mini", 500)
        assert existing.energy_kwh_min == pytest.approx(2 * one_call.energy_kwh[0])
        assert existing.gwp_kgco2eq_max == pytest.approx(2 * one_call.gwp_kgco2eq[1])
        assert existing.water_l_max == pytest.approx(2 * one_call.water_l[1])
        assert existing.footprint_unestimated_tokens == 300
        # The row records what its figures rest on.
        assert existing.footprint_basis == {"gpt-4.1-mini": 1000}

    @pytest.mark.asyncio
    async def test_record_when_model_unknown_then_tokens_without_cost(self):
        session = _FakeSession(existing=None)
        recorded = await record_llm_usage(
            usage={"llm_model": "qwen2.5-7b-instruct", "prompt_tokens": 50},
            activity_type="mcp-assistant",
            query="q",
            session_factory=_factory(session),
        )
        assert recorded is True
        (row,) = session.added
        assert row.prompt_tokens == 50
        assert row.cost_usd is None

    @pytest.mark.asyncio
    async def test_record_when_cost_precomputed_then_not_recomputed(self):
        session = _FakeSession(existing=None)
        await record_llm_usage(
            usage=_USAGE,
            activity_type="evaluation",
            query="q",
            cost_usd=Decimal("9.999999"),
            session_factory=_factory(session),
        )
        (row,) = session.added
        assert row.cost_usd == Decimal("9.999999")

    @pytest.mark.asyncio
    async def test_record_when_search_id_invalid_then_new_row_still_written(self):
        session = _FakeSession(existing=None)
        recorded = await record_llm_usage(
            usage=_USAGE,
            activity_type="highlight",
            query="q",
            search_id="not-a-uuid",
            session_factory=_factory(session),
        )
        assert recorded is True
        (row,) = session.added
        assert isinstance(row.search_id, uuid.UUID)

    @pytest.mark.asyncio
    async def test_record_when_session_factory_raises_then_swallows(self):
        def _boom():
            raise RuntimeError("db down")

        recorded = await record_llm_usage(
            usage=_USAGE,
            activity_type="evaluation",
            query="q",
            session_factory=_boom,
        )
        assert recorded is False

    @pytest.mark.asyncio
    async def test_record_anonymous_row_keeps_session_id(self):
        session = _FakeSession(existing=None)
        await record_llm_usage(
            usage=_USAGE,
            activity_type=None,
            query="plain search summary",
            session_id="sess-9",
            search_id=uuid.uuid4(),
            session_factory=_factory(session),
        )
        (row,) = session.added
        assert row.user_id is None
        assert row.session_id == "sess-9"
        # No type → the row defaults to 'search' semantics (no filters).
        assert row.filters is None


# ---------------------------------------------------------------------------
# Owner scoping — a client-supplied id never matches another owner's row
# ---------------------------------------------------------------------------


def _row_lookup(session):
    """The statement that looked for the row to add the usage to."""
    (lookup,) = [str(s) for s in session.executed if "FROM user_activity" in str(s)]
    return lookup


class TestOwnerScoping:
    @pytest.mark.asyncio
    async def test_lookup_is_owner_scoped(self):
        """The SELECT must constrain on user_id (or session_id) when given."""
        session = _FakeSession(existing=None)
        await record_llm_usage(
            usage=_USAGE,
            activity_type=None,
            query="q",
            user_id=uuid.uuid4(),
            search_id=uuid.uuid4(),
            session_factory=_factory(session),
        )
        assert "user_activity.user_id = " in _row_lookup(session)

    @pytest.mark.asyncio
    async def test_lookup_scopes_by_session_when_anonymous(self):
        session = _FakeSession(existing=None)
        await record_llm_usage(
            usage=_USAGE,
            activity_type=None,
            query="q",
            session_id="sess-1",
            search_id=uuid.uuid4(),
            session_factory=_factory(session),
        )
        assert "user_activity.session_id = " in _row_lookup(session)


# ---------------------------------------------------------------------------
# server_owned matching + background scheduling
# ---------------------------------------------------------------------------


class TestServerOwnedMatching:
    @pytest.mark.asyncio
    async def test_client_id_without_owner_never_matches_existing_row(self):
        """A client-supplied id with no owner context must not accumulate onto
        an existing row (cross-owner pollution guard) — it gets a fresh row."""
        existing = _existing_row(user_id=uuid.uuid4(), session_id=None)
        session = _FakeSession(existing=existing)
        await record_llm_usage(
            usage=_USAGE,
            activity_type=None,
            query="q",
            search_id=existing.search_id,  # attacker-guessed id, no owner
            session_factory=_factory(session),
        )
        # Existing row untouched; the usage landed on a new row instead.
        assert existing.prompt_tokens == 1000
        (row,) = session.added
        assert row.prompt_tokens == 1000

    @pytest.mark.asyncio
    async def test_server_owned_id_matches_existing_row_without_owner(self):
        existing = _existing_row(user_id=None, session_id=None)
        session = _FakeSession(existing=existing)
        await record_llm_usage(
            usage=_USAGE,
            activity_type="evaluation",
            query="q",
            search_id=existing.search_id,
            server_owned=True,
            session_factory=_factory(session),
        )
        assert session.added == []
        assert existing.prompt_tokens == 2000


class TestBackgroundScheduling:
    @pytest.mark.asyncio
    async def test_schedule_records_in_background(self):
        import asyncio

        from ui.backend.services.usage_recorder import schedule_llm_usage_recording

        session = _FakeSession(existing=None)
        schedule_llm_usage_recording(
            usage=_USAGE,
            activity_type="brief",
            query="q",
            session_id="sess-1",
            session_factory=_factory(session),
        )
        # The write happens off the caller's path; let the task run.
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert session.committed is True
        (row,) = session.added
        assert row.prompt_tokens == 1000

    def test_schedule_without_running_loop_never_raises(self):
        from ui.backend.services.usage_recorder import schedule_llm_usage_recording

        # No running event loop here — scheduling must swallow, not raise.
        schedule_llm_usage_recording(usage=_USAGE, activity_type="brief", query="q")


# ---------------------------------------------------------------------------
# One row for one id
# ---------------------------------------------------------------------------


class TestOneRowForOneId:
    """Calls that arrive together for an id with no row yet once each added a
    row. They now take a lock on the id first, so they are recorded one at a
    time: the first adds the row and the others find it."""

    @pytest.mark.asyncio
    async def test_record_when_id_given_then_locks_it_before_looking_for_the_row(
        self,
    ):
        session = _FakeSession(existing=None)
        search_id = uuid.uuid4()
        await record_llm_usage(
            usage=_USAGE,
            activity_type="highlight",
            query="q",
            user_id=uuid.uuid4(),
            search_id=search_id,
            session_factory=_factory(session),
        )
        lock, lookup = session.executed[0], session.executed[1]
        assert "pg_advisory_xact_lock" in str(lock)
        assert lock.compile().params == {"row_id": str(search_id)}
        assert "FROM user_activity" in str(lookup)

    @pytest.mark.asyncio
    async def test_record_when_no_id_given_then_no_lock_is_taken(self):
        session = _FakeSession(existing=None)
        await record_llm_usage(
            usage=_USAGE,
            activity_type="evaluation",
            query="q",
            session_factory=_factory(session),
        )
        assert not [s for s in session.executed if "advisory" in str(s)]
        assert len(session.added) == 1


# ---------------------------------------------------------------------------
# The day's AI total (AI_DAILY_COST_LIMIT_USD)
# ---------------------------------------------------------------------------


def _daily_spend_writes(session):
    from sqlalchemy.dialects import postgresql

    compiled = [s.compile(dialect=postgresql.dialect()) for s in session.executed]
    return [c.params for c in compiled if "INSERT INTO ai_daily_spend" in str(c)]


class TestDailySpendTotal:
    @pytest.mark.asyncio
    async def test_record_when_cost_known_then_added_to_the_days_total(self):
        session = _FakeSession(existing=None)
        await record_llm_usage(
            usage=_USAGE,
            activity_type="brief",
            query="q",
            session_factory=_factory(session),
        )
        (write,) = _daily_spend_writes(session)
        assert write["cost_usd"] == _USAGE_COST
        assert session.committed is True

    @pytest.mark.asyncio
    async def test_record_when_accumulating_onto_an_old_row_then_still_added_today(
        self,
    ):
        session = _FakeSession(existing=_existing_row())
        await record_llm_usage(
            usage=_USAGE,
            activity_type="brief",
            query="q",
            search_id=uuid.uuid4(),
            server_owned=True,
            session_factory=_factory(session),
        )
        (write,) = _daily_spend_writes(session)
        assert write["cost_usd"] == _USAGE_COST

    @pytest.mark.asyncio
    async def test_record_when_model_unpriced_then_nothing_added(self):
        session = _FakeSession(existing=None)
        await record_llm_usage(
            usage={"llm_model": "qwen2.5-7b-instruct", "prompt_tokens": 50},
            activity_type="mcp-assistant",
            query="q",
            session_factory=_factory(session),
        )
        assert _daily_spend_writes(session) == []
