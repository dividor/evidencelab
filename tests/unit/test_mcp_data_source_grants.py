"""The MCP and A2A servers hold a signed-in user to the data sources their
groups were given, as the API does (services/data_source_grants.py)."""

import sys
import uuid
from types import ModuleType
from unittest.mock import AsyncMock, patch

import pytest

from mcp_server import data_source_access
from pipeline.db import config as db_config
from ui.backend.auth import optional_user
from ui.backend.services import data_source_grants as grants
from ui.backend.utils import app_state

ONE = {"datasources": {"WFP Evaluation Reports": {"data_subdir": "wfp"}}}
USER_ID = uuid.uuid4()


@pytest.fixture(autouse=True)
def _not_limited():
    token = grants._PERMITTED.set(None)
    yield
    grants._PERMITTED.reset(token)


@pytest.fixture
def user_module():
    with patch.object(optional_user, "USER_MODULE_ENABLED", True):
        yield


@pytest.fixture
def one_source():
    with patch.object(
        db_config, "load_datasources_config", return_value=ONE
    ), patch.object(app_state, "_get_valid_data_sources", return_value={"wfp"}):
        yield


@pytest.mark.unit
class TestLimitToPrincipal:
    @pytest.mark.asyncio
    async def test_limit_when_signed_in_user_then_their_sources(self, user_module):
        limit = AsyncMock()
        with patch.object(grants, "limit_to_user", limit):
            await data_source_access.limit_to_principal(
                {"type": "jwt", "user_id": str(USER_ID)}
            )
        limit.assert_awaited_once_with(USER_ID)

    @pytest.mark.asyncio
    async def test_limit_when_account_switched_off_then_permission_error(
        self, user_module
    ):
        """The MCP and A2A endpoints answer a PermissionError with a 401."""
        limit = AsyncMock(side_effect=grants.SessionEnded())
        with patch.object(grants, "limit_to_user", limit):
            with pytest.raises(PermissionError, match="switched off"):
                await data_source_access.limit_to_principal(
                    {"type": "jwt", "user_id": str(USER_ID)}
                )

    @pytest.mark.asyncio
    async def test_limit_when_api_key_then_not_limited(self, user_module):
        limit = AsyncMock()
        with patch.object(grants, "limit_to_user", limit):
            await data_source_access.limit_to_principal(
                {"type": "api_key", "user_id": "key"}
            )
        limit.assert_not_awaited()
        grants.check_request_grant("wfp")

    @pytest.mark.asyncio
    async def test_limit_when_token_names_no_user_then_no_source(self, user_module):
        await data_source_access.limit_to_principal(
            {"type": "jwt", "user_id": "unknown"}
        )
        with pytest.raises(grants.DataSourceDenied):
            grants.check_request_grant("wfp")

    @pytest.mark.asyncio
    async def test_limit_when_user_module_off_then_not_limited(self):
        limit = AsyncMock()
        with patch.object(optional_user, "USER_MODULE_ENABLED", False), patch.object(
            grants, "limit_to_user", limit
        ):
            await data_source_access.limit_to_principal(
                {"type": "jwt", "user_id": str(USER_ID)}
            )
        limit.assert_not_awaited()


@pytest.mark.unit
class TestMcpToolsHeldToGrants:
    @pytest.mark.asyncio
    async def test_get_document_when_user_lacks_source_then_refused_in_plain_words(
        self, one_source
    ):
        from mcp_server.tools.document import mcp_get_document

        grants.limit_request(frozenset())
        with patch.object(app_state, "PostgresClient", side_effect=AssertionError):
            with pytest.raises(grants.DataSourceDenied) as err:
                await mcp_get_document(doc_id="doc-1", data_source="wfp")
        assert str(err.value) == grants.NO_DATA_SOURCE_ACCESS

    @pytest.mark.asyncio
    async def test_ask_assistant_when_user_lacks_source_then_refused_before_research(
        self, monkeypatch
    ):
        started = []

        async def fake_stream(**kwargs):
            started.append(kwargs)
            yield {"type": "token", "token": "never"}

        module = ModuleType("ui.backend.services.assistant_service")
        module.stream_research_response = fake_stream
        monkeypatch.setitem(
            sys.modules, "ui.backend.services.assistant_service", module
        )
        denied = data_source_access.MCPSourceDenied("no access")
        monkeypatch.setattr(
            data_source_access, "resolve_mcp_source", AsyncMock(side_effect=denied)
        )

        from mcp_server.tools.assistant import mcp_ask_assistant

        with pytest.raises(data_source_access.MCPSourceDenied):
            await mcp_ask_assistant(query="q", data_source="wfp")
        assert started == []

    @pytest.mark.asyncio
    async def test_ask_assistant_when_allowed_then_researches_the_checked_source(
        self, monkeypatch
    ):
        seen = {}

        async def fake_stream(**kwargs):
            seen.update(kwargs)
            yield {"type": "token", "token": "ok"}

        module = ModuleType("ui.backend.services.assistant_service")
        module.stream_research_response = fake_stream
        monkeypatch.setitem(
            sys.modules, "ui.backend.services.assistant_service", module
        )
        monkeypatch.setattr(
            data_source_access, "resolve_mcp_source", AsyncMock(return_value="wfp")
        )

        from mcp_server.tools.assistant import mcp_ask_assistant

        await mcp_ask_assistant(query="q", data_source="WFP Evaluation Reports")
        assert seen["data_source"] == "wfp"
