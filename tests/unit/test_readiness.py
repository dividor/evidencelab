"""/health/ready says whether a server can reach the database and search."""

import asyncio
import logging
import os
from unittest.mock import MagicMock

import psycopg2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import TestClient as AsgiClient

from mcp_server.http_server import MCPApp
from pipeline.db import database
from ui.backend.routes import config as config_routes
from ui.backend.services import readiness
from ui.backend.services.readiness import Readiness

pytestmark = pytest.mark.unit

REFUSED = 'FATAL:  password authentication failed for user "evidencelab"'


def _refuse(*args, **kwargs):
    raise psycopg2.OperationalError(REFUSED)


@pytest.fixture
def postgres(monkeypatch):
    """Stands in for psycopg2.connect; succeeds unless a test says otherwise."""
    connect = MagicMock()
    monkeypatch.setattr(readiness.psycopg2, "connect", connect)
    return connect


@pytest.fixture
def qdrant(monkeypatch):
    client = MagicMock()
    connect = MagicMock(return_value=client)
    monkeypatch.setattr(readiness, "connect_to_qdrant", connect)
    client.connect = connect
    return client


@pytest.fixture(autouse=True)
def fresh_checks(monkeypatch):
    """No answer is left over from another test."""
    monkeypatch.setattr(
        readiness,
        "_readiness",
        Readiness(
            {
                "database": readiness.check_database,
                "search": readiness.check_search,
            }
        ),
    )


@pytest.fixture
def api():
    app = FastAPI()
    app.state.limiter = config_routes.limiter
    app.include_router(config_routes.router)
    return TestClient(app)


@pytest.fixture
def mcp():
    return AsgiClient(MCPApp())


@pytest.mark.parametrize(
    "server, path",
    [("api", "/health/ready"), ("mcp", "/health/ready"), ("mcp", "/mcp/health/ready")],
)
class TestReadyPage:
    def test_ready_when_database_and_search_answer_then_200(
        self, server, path, request, postgres, qdrant
    ):
        response = request.getfixturevalue(server).get(path)

        assert response.status_code == 200
        assert response.json() == {
            "status": "ready",
            "checks": {"database": "ok", "search": "ok"},
        }
        assert response.headers["cache-control"] == "no-store"

    def test_ready_when_database_refuses_password_then_503_without_the_reason(
        self, server, path, request, postgres, qdrant, caplog
    ):
        postgres.side_effect = _refuse

        with caplog.at_level(logging.ERROR):
            response = request.getfixturevalue(server).get(path)

        assert response.status_code == 503
        assert response.json() == {
            "status": "not ready",
            "checks": {"database": "failed", "search": "ok"},
        }
        assert "password" not in response.text
        # The AWS template's alarm looks for this text in the log.
        assert "password authentication failed" in caplog.text

    def test_ready_when_search_does_not_answer_then_503(
        self, server, path, request, postgres, qdrant
    ):
        qdrant.get_collections.side_effect = TimeoutError("timed out")

        response = request.getfixturevalue(server).get(path)

        assert response.status_code == 503
        assert response.json()["checks"] == {"database": "ok", "search": "failed"}


def test_check_database_when_called_then_opens_and_closes_a_new_connection(postgres):
    readiness.check_database()
    readiness.check_database()

    assert postgres.call_count == 2
    assert postgres.call_args.kwargs == {
        "connect_timeout": readiness.CONNECT_TIMEOUT_SECONDS
    }
    assert postgres.return_value.close.call_count == 2


def test_check_search_when_qdrant_fails_then_still_closes_the_client(qdrant):
    qdrant.get_collections.side_effect = TimeoutError("timed out")

    with pytest.raises(TimeoutError):
        readiness.check_search()

    qdrant.connect.assert_called_once_with(timeout=readiness.CONNECT_TIMEOUT_SECONDS)
    qdrant.close.assert_called_once_with()


class TestReuse:
    def test_results_when_many_ask_at_once_then_checked_once(self):
        check = MagicMock()
        checks = Readiness({"database": check})

        async def ask():
            return await asyncio.gather(*(checks.results() for _ in range(50)))

        assert asyncio.run(ask()) == [{"database": True}] * 50
        check.assert_called_once_with()

    def test_results_when_the_answer_is_old_then_checked_again(self, monkeypatch):
        clock = MagicMock(return_value=1000.0)
        monkeypatch.setattr(readiness.time, "monotonic", clock)
        check = MagicMock()
        checks = Readiness({"database": check})

        async def ask():
            first = await checks.results()
            check.side_effect = RuntimeError("down")
            clock.return_value += readiness.REUSE_SECONDS - 1
            reused = await checks.results()
            clock.return_value += 1
            return first, reused, await checks.results()

        assert asyncio.run(ask()) == (
            {"database": True},
            {"database": True},
            {"database": False},
        )


class TestConnectToQdrant:
    @pytest.fixture
    def client_class(self, monkeypatch):
        client_class = MagicMock()
        monkeypatch.setattr("pipeline.db.QdrantClient", client_class)
        monkeypatch.setenv("QDRANT_HOST", "http://search.internal:6333")
        monkeypatch.setenv("QDRANT_API_KEY", "key-for-tests")
        monkeypatch.delenv("QDRANT_CLIENT_TIMEOUT", raising=False)
        return client_class

    def test_connect_when_timeout_given_then_used(self, client_class):
        database.connect_to_qdrant(timeout=2)

        client_class.assert_called_once_with(
            url="http://search.internal:6333",
            api_key=os.environ["QDRANT_API_KEY"],
            prefix=None,
            timeout=2,
        )

    def test_connect_when_no_timeout_then_240_seconds(self, client_class):
        database.connect_to_qdrant()

        assert client_class.call_args.kwargs["timeout"] == 240

    def test_connect_when_timeout_set_in_environment_then_used(
        self, client_class, monkeypatch
    ):
        monkeypatch.setenv("QDRANT_CLIENT_TIMEOUT", "30")

        database.connect_to_qdrant()

        assert client_class.call_args.kwargs["timeout"] == 30
