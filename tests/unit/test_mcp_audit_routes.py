"""The MCP/A2A audit list sends the same SQL as before SQLAlchemy assembled it.

The expected strings are the SQL the old f-string code produced, with spacing
evened out. Values (filters, page size, offset) always travel as bound
parameters.
"""

import asyncio
import re
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from ui.backend.routes import mcp_audit

_COUNT = "SELECT COUNT(*) FROM mcp_audit_log"
_PAGE = (
    "SELECT a.id, a.created_at, a.protocol, a.tool_name, a.auth_type, a.user_id, "
    "a.client_ip, a.duration_ms, a.status, a.error_message, a.output_summary, "
    "a.input_params, u.email AS user_email, NULLIF(TRIM(COALESCE(u.first_name, '') "
    "|| ' ' || COALESCE(u.last_name, '')), '') AS user_display_name "
    "FROM mcp_audit_log a LEFT JOIN users u ON u.id::text = a.user_id "
    "AND a.user_id NOT IN ('', 'unknown', 'env_key')"
)
_PAGE_END = "ORDER BY a.created_at DESC LIMIT :limit OFFSET :offset"


def _text(query) -> str:
    """The compiled SQL with whitespace evened out, so layout doesn't count."""
    compiled = str(query.compile(dialect=postgresql.dialect(paramstyle="named")))
    squashed = " ".join(compiled.split())
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", squashed))


def _session(rows=()):
    """An async session whose two queries return a total and one page of rows."""
    count = MagicMock()
    count.scalar.return_value = len(rows)
    page = MagicMock()
    page.mappings.return_value = list(rows)
    session = MagicMock()
    session.execute = AsyncMock(side_effect=[count, page])
    return session


def _run(session, protocol=None, status=None):
    return asyncio.run(
        mcp_audit.list_mcp_audit(
            page=3,
            page_size=20,
            protocol=protocol,
            status=status,
            _user=None,
            db=session,
        )
    )


@pytest.mark.unit
class TestListMcpAuditSql:
    @pytest.mark.parametrize(
        ("protocol", "status", "where", "filter_params"),
        [
            (None, None, "", {}),
            ("mcp", None, " WHERE protocol = :protocol", {"protocol": "mcp"}),
            (None, "error", " WHERE status = :status", {"status": "error"}),
            (
                "a2a",
                "ok",
                " WHERE protocol = :protocol AND status = :status",
                {"protocol": "a2a", "status": "ok"},
            ),
        ],
    )
    def test_list_mcp_audit_when_filtered_then_sql_unchanged(
        self, protocol, status, where, filter_params
    ):
        session = _session()

        response = _run(session, protocol, status)

        assert response.total == 0 and response.items == []
        (count_query, count_params), (page_query, page_params) = [
            call.args for call in session.execute.call_args_list
        ]
        assert _text(count_query) == _COUNT + where
        assert _text(page_query) == _PAGE + where + " " + _PAGE_END
        # Both queries get the same dict; paging values are added after the count.
        assert count_params is page_params
        assert page_params == {**filter_params, "limit": 20, "offset": 40}

    def test_list_mcp_audit_when_rows_then_entries_built(self):
        row = SimpleNamespace(
            id=7,
            created_at=datetime(2026, 3, 1, tzinfo=timezone.utc),
            protocol="mcp",
            tool_name="search",
            auth_type="api_key",
            user_id="",
            user_email=None,
            user_display_name=None,
            client_ip="10.0.0.1",
            duration_ms=12.5,
            status="ok",
            error_message=None,
            output_summary="3 results",
            input_params={"q": "water"},
        )

        response = _run(_session([row]))

        assert response.total == 1
        entry = response.items[0]
        assert entry.id == 7
        assert entry.created_at == "2026-03-01T00:00:00+00:00"
        assert entry.user_id is None
        assert entry.input_params == '{"q": "water"}'
