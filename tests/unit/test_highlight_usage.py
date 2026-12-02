"""Highlighting's LLM usage goes onto one total per person per day.

Each highlight call once wrote its own activity row: a brief with many cited
sentences wrote dozens a second, and the Activity tab filled with thousands
of rows that were nothing a person did.
"""

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

from ui.backend.auth.models import UserActivity
from ui.backend.schemas import UnifiedHighlightRequest
from ui.backend.services import highlight_usage
from ui.backend.services.highlight_usage import (
    HIGHLIGHT_TYPE,
    daily_total_id,
    not_usage_only,
    record_highlight_usage,
)

pytestmark = pytest.mark.unit

_USAGE = {"llm_model": "gpt-4.1-mini", "prompt_tokens": 900, "completion_tokens": 80}
_NOON = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
_DAY = date(2026, 11, 30)


def _recorded(**kwargs):
    """What ``record_highlight_usage`` hands to the usage recorder."""
    with patch.object(highlight_usage, "schedule_llm_usage_recording") as schedule:
        record_highlight_usage(_USAGE, now=_NOON, **kwargs)
    schedule.assert_called_once()
    return schedule.call_args.kwargs


class TestDailyTotalId:
    def test_id_when_same_owner_and_day_then_the_same(self):
        assert daily_total_id("owner", _DAY) == daily_total_id("owner", _DAY)

    def test_id_when_another_owner_then_different(self):
        assert daily_total_id("owner", _DAY) != daily_total_id("other", _DAY)

    def test_id_when_another_day_then_different(self):
        assert daily_total_id("owner", _DAY) != daily_total_id(
            "owner", date(2026, 12, 1)
        )


class TestRecordHighlightUsage:
    def test_record_when_signed_in_then_added_to_that_users_total_for_the_day(self):
        user_id = uuid.uuid4()
        sent = _recorded(user_id=user_id, session_id="sess-1")
        assert sent["search_id"] == daily_total_id(str(user_id), _DAY)
        assert sent["user_id"] == user_id
        assert sent["activity_type"] == HIGHLIGHT_TYPE
        assert sent["usage"] == _USAGE

    def test_record_when_called_twice_then_both_go_to_the_same_row(self):
        user_id = uuid.uuid4()
        first = _recorded(user_id=user_id, session_id="sess-1")
        second = _recorded(user_id=user_id, session_id="sess-2")
        assert first["search_id"] == second["search_id"]

    def test_record_when_not_signed_in_then_added_to_the_sessions_total(self):
        sent = _recorded(user_id=None, session_id="sess-1")
        assert sent["search_id"] == daily_total_id("sess-1", _DAY)
        assert sent["session_id"] == "sess-1"
        assert (
            sent["search_id"]
            != _recorded(user_id=None, session_id="sess-2")["search_id"]
        )

    def test_record_when_no_owner_then_one_shared_total_found_by_its_id(self):
        sent = _recorded(user_id=None, session_id=None)
        assert sent["search_id"] == daily_total_id("anonymous", _DAY)
        # Without an owner the recorder finds a row by its id only when the
        # id was made by the server.
        assert sent["server_owned"] is True

    def test_record_then_the_row_is_not_labelled_with_what_was_highlighted(self):
        sent = _recorded(user_id=uuid.uuid4(), session_id=None)
        assert sent["query"] == "Semantic highlighting (total for the day)"

    def test_record_when_the_day_changes_then_a_new_total(self):
        user_id = uuid.uuid4()
        with patch.object(highlight_usage, "schedule_llm_usage_recording") as schedule:
            record_highlight_usage(_USAGE, user_id, None, now=_NOON)
            record_highlight_usage(
                _USAGE, user_id, None, now=datetime(2026, 12, 1, tzinfo=timezone.utc)
            )
        first, second = (call.kwargs["search_id"] for call in schedule.call_args_list)
        assert first != second


class TestNotUsageOnly:
    def test_filter_then_leaves_out_highlight_rows_and_keeps_rows_with_no_type(self):
        statement = select(UserActivity.id).where(not_usage_only())
        sql = str(
            statement.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )
        assert (
            "coalesce((user_activity.filters ->> 'type'), '') NOT IN ('highlight')"
            in sql
        )


class TestHighlightRoute:
    """The route hands a call's usage to the daily total and nothing else."""

    def _request(self, **overrides):
        return UnifiedHighlightRequest(
            query="school meals", text="Some passage.", **overrides
        )

    def test_route_when_usage_reported_then_recorded_for_the_user_and_session(self):
        from ui.backend.routes.highlight import _record_highlight_usage

        user = SimpleNamespace(id=uuid.uuid4())
        with patch.object(highlight_usage, "record_highlight_usage") as record:
            _record_highlight_usage(_USAGE, self._request(session_id="sess-1"), user)
        record.assert_called_once_with(_USAGE, user.id, "sess-1")

    def test_route_when_recording_fails_then_the_highlight_still_answers(self):
        from ui.backend.routes.highlight import _record_highlight_usage

        with patch.object(
            highlight_usage, "record_highlight_usage", side_effect=RuntimeError("down")
        ):
            _record_highlight_usage(_USAGE, self._request(), user=None)

    def test_request_when_an_older_page_sends_a_search_id_then_it_is_ignored(self):
        request = UnifiedHighlightRequest(
            query="q", text="t", search_id=str(uuid.uuid4()), session_id="sess-1"
        )
        assert not hasattr(request, "search_id")
        assert request.session_id == "sess-1"
