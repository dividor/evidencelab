"""AUTH_SESSION_MAX_AGE: a session ends a fixed time after its sign-in, however
often it is refreshed. Checked by every place that reads a session token."""

import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import jwt
import pytest
from starlette.requests import Request

from mcp_server import auth as mcp_auth
from ui.backend.auth import request_checks, session_age
from ui.backend.auth.users import SessionJWTStrategy

pytestmark = pytest.mark.unit

SECRET = "x" * 40
SESSION_AUDIENCE = ["fastapi-users:auth"]
USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000007")


@pytest.fixture(autouse=True)
def eight_hours(monkeypatch):
    monkeypatch.setattr(session_age, "SESSION_MAX_AGE_SECONDS", 8 * 3600)


def _token(audience=SESSION_AUDIENCE, **claims) -> str:
    payload = {"sub": str(USER_ID), "aud": audience, "exp": int(time.time()) + 600}
    payload.update(claims)
    return jwt.encode(payload, SECRET, algorithm="HS256")


class TestSessionTooOld:
    def test_too_old_when_within_limit_then_false(self):
        assert not session_age.session_too_old({"auth_time": 1000}, now=1000 + 8 * 3600)

    def test_too_old_when_past_limit_then_true(self):
        assert session_age.session_too_old({"auth_time": 1000}, now=1001 + 8 * 3600)

    @pytest.mark.parametrize("value", [None, "1000", 10.5, True])
    def test_too_old_when_sign_in_time_missing_or_not_whole_seconds_then_true(
        self, value
    ):
        claims = {} if value is None else {"auth_time": value}
        assert session_age.session_too_old(claims, now=1000)

    def test_too_old_when_limit_off_then_false(self, monkeypatch):
        monkeypatch.setattr(session_age, "SESSION_MAX_AGE_SECONDS", 0)
        assert not session_age.session_too_old({}, now=10**10)


class TestStrategy:
    def _strategy(self) -> SessionJWTStrategy:
        return SessionJWTStrategy(secret=SECRET, lifetime_seconds=3600)

    @pytest.mark.asyncio
    async def test_write_when_new_sign_in_then_starts_now(self):
        before = int(time.time())
        token = await self._strategy().write_token(SimpleNamespace(id=USER_ID))
        claims = self._strategy().decode(token)
        assert before <= claims["auth_time"] <= int(time.time())

    @pytest.mark.asyncio
    async def test_write_when_refresh_then_keeps_sign_in_time(self):
        started = int(time.time()) - 600
        token = await self._strategy().write_token(
            SimpleNamespace(id=USER_ID), signed_in_at=started
        )
        assert self._strategy().decode(token)["auth_time"] == started

    @pytest.mark.asyncio
    async def test_read_when_recent_sign_in_then_user(self):
        manager = MagicMock()
        manager.parse_id.side_effect = uuid.UUID
        manager.get = AsyncMock(return_value="the user")
        token = _token(auth_time=int(time.time()) - 60)
        assert await self._strategy().read_token(token, manager) == "the user"
        manager.get.assert_awaited_once_with(USER_ID)

    @pytest.mark.asyncio
    async def test_read_when_sign_in_past_limit_then_none(self):
        manager = MagicMock(get=AsyncMock())
        token = _token(auth_time=int(time.time()) - 8 * 3600 - 5)
        assert await self._strategy().read_token(token, manager) is None
        manager.get.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_read_when_token_has_no_sign_in_time_then_none(self):
        manager = MagicMock(get=AsyncMock())
        assert await self._strategy().read_token(_token(), manager) is None


class TestSharedSessionCheck:
    """The sign-in middleware, the API-key gate and the data-source limit all
    read sessions through request_checks.session_user_id."""

    def test_session_user_when_recent_then_user(self):
        token = _token(auth_time=int(time.time()))
        assert request_checks.session_user_id(token, SECRET) == str(USER_ID)

    def test_session_user_when_past_limit_then_none(self):
        token = _token(auth_time=int(time.time()) - 9 * 3600)
        assert request_checks.session_user_id(token, SECRET) is None


def _mcp_request(token: str) -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(b"authorization", f"Bearer {token}".encode())],
        }
    )


class TestMcpServer:
    @pytest.fixture(autouse=True)
    def secret(self, monkeypatch):
        monkeypatch.setenv("AUTH_SECRET_KEY", SECRET)
        monkeypatch.delenv("API_SECRET_KEY", raising=False)

    @pytest.mark.asyncio
    async def test_mcp_when_web_session_past_limit_then_refused(self):
        token = _token(auth_time=int(time.time()) - 9 * 3600)
        with pytest.raises(PermissionError):
            await mcp_auth.verify_mcp_auth(_mcp_request(token))

    @pytest.mark.asyncio
    async def test_mcp_when_web_session_recent_then_accepted(self):
        token = _token(auth_time=int(time.time()))
        info = await mcp_auth.verify_mcp_auth(_mcp_request(token))
        assert info["user_id"] == str(USER_ID)

    @pytest.mark.asyncio
    async def test_mcp_when_mcp_token_then_no_sign_in_time_needed(self):
        token = _token(audience="evidencelab:mcp")
        info = await mcp_auth.verify_mcp_auth(_mcp_request(token))
        assert info["user_id"] == str(USER_ID)
