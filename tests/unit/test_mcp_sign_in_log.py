"""The MCP server's log says how a caller signed in, not who they are."""

import logging
from unittest.mock import AsyncMock, patch

import pytest

from mcp_server import http_server

pytestmark = pytest.mark.unit

SCOPE = {"type": "http", "method": "POST", "path": "/mcp", "headers": []}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "principal, kind",
    [
        (
            {"type": "api_key", "user_id": "managed:0123abcd", "key_hash": "0123abcd"},
            "API key",
        ),
        (
            {"type": "jwt", "user_id": "5f0c7a52-person", "key_hash": None},
            "signed-in user",
        ),
    ],
)
async def test_mcp_request_when_accepted_then_log_names_only_the_kind(
    caplog, principal, kind
):
    with (
        patch.object(http_server, "REQUIRE_AUTH", True),
        patch.object(http_server, "verify_mcp_auth", AsyncMock(return_value=principal)),
        patch.object(http_server, "limit_to_principal", AsyncMock()),
        patch.object(
            http_server.session_manager, "handle_request", AsyncMock()
        ) as handled,
        caplog.at_level(logging.INFO),
    ):
        await http_server.app(dict(SCOPE), AsyncMock(), AsyncMock())

    handled.assert_awaited_once()
    assert f"MCP auth OK ({kind})" in caplog.text
    assert principal["user_id"] not in caplog.text
    assert "0123abcd" not in caplog.text
