"""A signed-in user may use only the data sources their groups were given, on
every route: services/data_source_grants.py and app_state.validate_data_source."""

import logging
import secrets
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import jwt
import pytest
from fastapi import Depends, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from pipeline.db import config as db_config
from ui.backend.auth import optional_user
from ui.backend.auth import users as auth_users
from ui.backend.services import data_source_grants as grants
from ui.backend.utils import app_state
from ui.backend.utils.errors import server_error

ONE = {"datasources": {"WFP Evaluation Reports": {"data_subdir": "wfp"}}}
TWO = {
    "datasources": {
        "UN Reports": {"data_subdir": "uneg"},
        "World Bank": {"data_subdir": "worldbank"},
    }
}
VALID = {"UN Reports", "uneg", "World Bank", "worldbank"}
UN_ONLY = frozenset({"UN Reports", "uneg"})
SECRET = secrets.token_urlsafe(32)
USER_ID = uuid.uuid4()
OTHER_ID = uuid.uuid4()
_LOG = logging.getLogger(__name__)


def _token(sub=str(USER_ID), secret=SECRET) -> str:
    return jwt.encode(
        {
            "sub": sub,
            "aud": ["fastapi-users:auth"],
            "exp": int(time.time()) + 3600,
            "auth_time": int(time.time()),
        },
        secret,
        algorithm="HS256",
    )


def _request(headers=None, cookie=None) -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
    if cookie is not None:
        raw.append((b"cookie", f"{grants.SESSION_COOKIE}={cookie}".encode()))
    return Request({"type": "http", "method": "GET", "path": "/", "headers": raw})


@pytest.fixture(autouse=True)
def _not_limited():
    token = grants._PERMITTED.set(None)
    yield
    grants._PERMITTED.reset(token)


@pytest.fixture
def two_sources():
    with patch.object(
        db_config, "load_datasources_config", return_value=TWO
    ), patch.object(app_state, "_get_valid_data_sources", return_value=VALID):
        yield


@pytest.mark.unit
class TestCheckRequestGrant:
    def test_check_when_not_limited_then_any_source_allowed(self):
        grants.check_request_grant("worldbank")

    def test_check_when_granted_then_allowed(self):
        grants.limit_request(UN_ONLY)
        grants.check_request_grant("uneg")
        grants.check_request_grant("UN Reports")

    def test_check_when_not_granted_then_403_in_plain_words(self):
        grants.limit_request(UN_ONLY)
        with pytest.raises(grants.DataSourceDenied) as err:
            grants.check_request_grant("worldbank")
        assert err.value.status_code == 403
        assert err.value.detail == grants.NO_DATA_SOURCE_ACCESS
        assert str(err.value) == grants.NO_DATA_SOURCE_ACCESS

    def test_server_error_when_denied_then_kept_as_403(self):
        denied = grants.DataSourceDenied()
        assert server_error(denied, "Search error", _LOG) is denied

    def test_server_error_when_unexpected_then_500(self):
        assert server_error(RuntimeError("x"), "Search error", _LOG).status_code == 500


@pytest.mark.unit
class TestValidateDataSource:
    def test_validate_when_granted_then_returns_source(self, two_sources):
        grants.limit_request(UN_ONLY)
        assert app_state.validate_data_source("uneg") == "uneg"

    def test_validate_when_not_granted_then_403(self, two_sources):
        grants.limit_request(UN_ONLY)
        with pytest.raises(grants.DataSourceDenied):
            app_state.validate_data_source("worldbank")

    def test_validate_when_unknown_source_then_403_without_listing_sources(
        self, two_sources
    ):
        grants.limit_request(UN_ONLY)
        with pytest.raises(grants.DataSourceDenied) as err:
            app_state.validate_data_source("no-such-source")
        assert "worldbank" not in str(err.value.detail)

    def test_validate_when_none_named_then_fallback_source_checked(self):
        grants.limit_request(frozenset())
        with patch.object(
            db_config, "load_datasources_config", return_value=ONE
        ), patch.object(app_state, "_get_valid_data_sources", return_value={"wfp"}):
            with pytest.raises(grants.DataSourceDenied):
                app_state.validate_data_source(None)

    def test_validate_when_not_limited_then_unknown_source_still_rejected(
        self, two_sources
    ):
        with pytest.raises(ValueError, match="Invalid data_source"):
            app_state.validate_data_source("no-such-source")

    def test_get_db_when_not_granted_then_refused_before_connecting(self, two_sources):
        grants.limit_request(UN_ONLY)
        with patch.object(app_state, "get_db", side_effect=AssertionError):
            with pytest.raises(grants.DataSourceDenied):
                app_state.get_db_for_source("worldbank")
        with patch.object(app_state, "PostgresClient", side_effect=AssertionError):
            with pytest.raises(grants.DataSourceDenied):
                app_state.get_pg_for_source("worldbank")


def _user(active=True, superuser=False):
    return SimpleNamespace(id=USER_ID, is_active=active, is_superuser=superuser)


@pytest.mark.unit
class TestSourcesForUser:
    async def _sources(self, user, allowed=frozenset()):
        from ui.backend.services import permissions

        session = SimpleNamespace(get=AsyncMock(return_value=user))
        with patch.object(
            permissions, "get_user_datasource_keys", AsyncMock(return_value=allowed)
        ), patch.object(permissions, "load_datasources_config", return_value=ONE):
            return await grants.sources_for_user(session, USER_ID)

    @pytest.mark.asyncio
    async def test_sources_when_group_grants_library_then_key_and_storage_name(self):
        assert await self._sources(_user(), {"WFP Evaluation Reports"}) == {
            "WFP Evaluation Reports",
            "wfp",
        }

    @pytest.mark.asyncio
    async def test_sources_when_no_grants_then_none(self):
        assert await self._sources(_user()) == frozenset()

    @pytest.mark.asyncio
    async def test_sources_when_administrator_then_not_limited(self):
        assert await self._sources(_user(superuser=True)) is None

    @pytest.mark.asyncio
    async def test_sources_when_deactivated_then_session_ended(self):
        with pytest.raises(grants.SessionEnded) as ended:
            await self._sources(_user(active=False), {"WFP Evaluation Reports"})
        assert ended.value.status_code == 401
        assert str(ended.value) == grants.SESSION_ENDED

    @pytest.mark.asyncio
    async def test_sources_when_user_missing_then_session_ended(self):
        with pytest.raises(grants.SessionEnded):
            await self._sources(None)


@pytest.mark.unit
class TestSessionUser:
    @pytest.fixture(autouse=True)
    def _secret(self):
        with patch.object(auth_users, "AUTH_SECRET", SECRET):
            yield

    def test_session_user_when_cookie_then_its_user(self):
        assert grants.session_user(_request(cookie=_token())) == USER_ID

    def test_session_user_when_bearer_then_its_user(self):
        headers = {"Authorization": f"Bearer {_token()}"}
        assert grants.session_user(_request(headers)) == USER_ID

    def test_session_user_when_bearer_and_cookie_then_bearer_first(self):
        headers = {"Authorization": f"Bearer {_token(str(OTHER_ID))}"}
        assert grants.session_user(_request(headers, cookie=_token())) == OTHER_ID

    def test_session_user_when_bearer_invalid_then_cookie_user(self):
        headers = {"Authorization": "Bearer not-a-token"}
        assert grants.session_user(_request(headers, cookie=_token())) == USER_ID

    def test_session_user_when_signed_by_another_secret_then_none(self):
        forged = _token(secret=secrets.token_urlsafe(32))
        assert grants.session_user(_request(cookie=forged)) is None

    def test_session_user_when_subject_not_a_user_id_then_none(self):
        assert grants.session_user(_request(cookie=_token("someone"))) is None

    def test_session_user_when_api_key_only_then_none(self):
        assert grants.session_user(_request({"X-API-Key": "k"})) is None


class _Sessions:
    """Stands in for async_session_factory and records when each opens and
    closes."""

    def __init__(self, events):
        self.events = events

    def __call__(self):
        return self

    async def __aenter__(self):
        self.events.append("opened")
        return SimpleNamespace()

    async def __aexit__(self, *exc):
        self.events.append("closed")
        return False


def _app(events):
    app = FastAPI(dependencies=[Depends(grants.load_request_grants)])

    @app.get("/threadpool")
    async def threadpool(data_source: str):
        events.append("route")
        return {
            "source": await run_in_threadpool(
                app_state.validate_data_source, data_source
            )
        }

    @app.get("/sync")
    def sync(data_source: str):
        return {"source": app_state.validate_data_source(data_source)}

    @app.get("/stream")
    async def stream(data_source: str):
        async def body():
            yield app_state.validate_data_source(data_source)

        return StreamingResponse(body())

    return app


@pytest.mark.unit
class TestLoadRequestGrants:
    """The whole-API dependency, through a real FastAPI app: the limit reaches
    the route on the event loop, in worker threads and while streaming."""

    @pytest.fixture
    def env(self, two_sources):
        events = []
        sources = AsyncMock(return_value=UN_ONLY)
        with patch.object(optional_user, "USER_MODULE_ENABLED", True), patch.object(
            auth_users, "AUTH_SECRET", SECRET
        ), patch.object(grants, "sources_for_user", sources), patch(
            "ui.backend.auth.db.async_session_factory", _Sessions(events)
        ):
            yield SimpleNamespace(
                client=TestClient(_app(events)), events=events, sources=sources
            )

    def _get(self, env, path, signed_in=True):
        cookies = {grants.SESSION_COOKIE: _token()} if signed_in else {}
        env.client.cookies.clear()
        return env.client.get(path, cookies=cookies)

    @pytest.mark.parametrize("route", ["threadpool", "sync", "stream"])
    def test_route_when_user_granted_source_then_allowed(self, env, route):
        response = self._get(env, f"/{route}?data_source=uneg")
        assert response.status_code == 200
        assert "uneg" in response.text

    @pytest.mark.parametrize("route", ["threadpool", "sync"])
    def test_route_when_user_not_granted_source_then_403(self, env, route):
        response = self._get(env, f"/{route}?data_source=worldbank")
        assert response.status_code == 403
        assert response.json()["detail"] == grants.NO_DATA_SOURCE_ACCESS

    def test_stream_when_user_not_granted_source_then_refused(self, env):
        # The stream has started, so the refusal ends it rather than becoming
        # a 403; what matters is that the limit reaches the streaming code.
        with pytest.raises(RuntimeError, match="response already started") as err:
            self._get(env, "/stream?data_source=worldbank")
        assert isinstance(err.value.__cause__, grants.DataSourceDenied)

    def test_route_when_signed_out_then_not_limited(self, env):
        response = self._get(env, "/threadpool?data_source=worldbank", signed_in=False)
        assert response.status_code == 200
        env.sources.assert_not_awaited()

    def test_route_when_previous_request_limited_then_next_one_is_not(self, env):
        assert self._get(env, "/sync?data_source=worldbank").status_code == 403
        response = self._get(env, "/sync?data_source=worldbank", signed_in=False)
        assert response.status_code == 200

    def test_route_when_signed_in_then_session_closed_before_route_runs(self, env):
        self._get(env, "/threadpool?data_source=uneg")
        assert env.events == ["opened", "closed", "route"]
        env.sources.assert_awaited_once()
        assert env.sources.await_args.args[1] == USER_ID

    def test_route_when_account_switched_off_then_401_even_without_source(self, env):
        env.sources.side_effect = grants.SessionEnded()
        response = self._get(env, "/sync?data_source=uneg")
        assert response.status_code == 401
        assert response.json()["detail"] == grants.SESSION_ENDED

    def test_route_when_user_module_off_then_not_limited(self, env):
        with patch.object(optional_user, "USER_MODULE_ENABLED", False):
            response = self._get(env, "/threadpool?data_source=worldbank")
        assert response.status_code == 200
        env.sources.assert_not_awaited()


@pytest.mark.unit
class TestServeFile:
    """Document images are served by path; the first folder under data/ is the
    data source's storage name."""

    @pytest.fixture
    def images(self, monkeypatch, tmp_path):
        monkeypatch.setenv("APP_ROOT", str(tmp_path))
        for source in ("uneg", "worldbank"):
            folder = tmp_path / "data" / source / "parsed"
            folder.mkdir(parents=True)
            (folder / "figure.png").write_bytes(b"png")

    @pytest.mark.asyncio
    async def test_serve_file_when_user_granted_source_then_served(self, images):
        from ui.backend.routes.documents import serve_file

        grants.limit_request(UN_ONLY)
        response = await serve_file("data/uneg/parsed/figure.png")
        assert response.media_type == "image/png"

    @pytest.mark.asyncio
    async def test_serve_file_when_user_not_granted_source_then_403(self, images):
        from ui.backend.routes.documents import serve_file

        grants.limit_request(UN_ONLY)
        with pytest.raises(grants.DataSourceDenied):
            await serve_file("data/worldbank/parsed/figure.png")

    @pytest.mark.asyncio
    async def test_serve_file_when_path_disguised_then_still_checked(self, images):
        from ui.backend.routes.documents import serve_file

        grants.limit_request(UN_ONLY)
        with pytest.raises(grants.DataSourceDenied):
            await serve_file("data/./worldbank/parsed/figure.png")

    @pytest.mark.asyncio
    async def test_serve_file_when_not_limited_then_any_source(self, images):
        from ui.backend.routes.documents import serve_file

        response = await serve_file("data/worldbank/parsed/figure.png")
        assert response.media_type == "image/png"


@pytest.mark.unit
def test_api_when_built_then_every_route_loads_request_grants():
    from ui.backend import main

    names = [d.dependency for d in main.app.router.dependencies]
    assert grants.load_request_grants in names
