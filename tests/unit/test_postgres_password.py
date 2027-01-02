"""New database connections keep working after the database password changes."""

import asyncio
import json
import logging
from unittest.mock import AsyncMock, MagicMock

import asyncpg
import psycopg2
import pytest
from psycopg2.extensions import parse_dsn

import mcp_server.audit as audit
from pipeline.db import postgres_client_base as base
from pipeline.db import postgres_password
from pipeline.utilities import usage_recorder
from ui.backend.auth import db as auth_db
from ui.backend.services import readiness

pytestmark = pytest.mark.unit

ARN = "arn:aws:secretsmanager:eu-west-1:123456789012:secret:rds!db-test"
REFUSED = 'FATAL:  password authentication failed for user "evidencelab"'


class NoSuchVersion(Exception):
    """Stands in for Secrets Manager's ResourceNotFoundException."""


class FakeAws:
    """A database and the secret that holds its password."""

    def __init__(self):
        self.accepted = "old"
        self.stages = {"AWSCURRENT": "old"}
        self.regions = []
        self.reads = 0
        self.tried = []
        self.exceptions = MagicMock(ResourceNotFoundException=NoSuchVersion)

    def client(self, service, region_name, config):
        assert service == "secretsmanager"
        self.regions.append(region_name)
        return self

    def get_secret_value(self, SecretId, VersionStage):
        assert SecretId == ARN
        self.reads += 1
        if VersionStage not in self.stages:
            raise NoSuchVersion(VersionStage)
        return {"SecretString": json.dumps({"password": self.stages[VersionStage]})}

    def psycopg2_connect(self, dsn=None, **kwargs):
        self._check({**parse_dsn(dsn), **kwargs}["password"], psycopg2.OperationalError)
        return MagicMock(closed=0)

    async def asyncpg_connect(self, *args, **kwargs):
        self._check(kwargs["password"], asyncpg.InvalidPasswordError)
        return AsyncMock()

    def _check(self, password, error):
        self.tried.append(password)
        if password != self.accepted:
            raise error(REFUSED)


@pytest.fixture
def aws(monkeypatch):
    fake = FakeAws()
    monkeypatch.setenv("POSTGRES_PASSWORD", "old")
    monkeypatch.setenv("POSTGRES_PASSWORD_SECRET_ARN", ARN)
    monkeypatch.setattr(postgres_password._KnownPassword, "value", None)
    monkeypatch.setattr(postgres_password.boto3, "client", fake.client)
    monkeypatch.setattr(psycopg2, "connect", fake.psycopg2_connect)
    monkeypatch.setattr(asyncpg, "connect", fake.asyncpg_connect)
    return fake


def _pool():
    return base.QueueingConnectionPool(0, 2, dsn=base.build_postgres_dsn(), timeout=1)


def _connect_async():
    return asyncio.run(auth_db._connect())


WAYS_TO_CONNECT = {
    "pool": lambda: _pool().getconn(),
    "readiness": readiness.check_database,
    "usage recorder": usage_recorder._connect,
    "sign-in": _connect_async,
}


@pytest.fixture(params=WAYS_TO_CONNECT.values(), ids=WAYS_TO_CONNECT.keys())
def connect(request):
    return request.param


class TestEveryWayOfConnecting:
    def test_connect_when_password_unchanged_then_secret_is_not_read(
        self, aws, connect
    ):
        connect()

        assert aws.tried == ["old"]
        assert aws.reads == 0

    def test_connect_when_password_changed_then_uses_the_current_one(
        self, aws, connect
    ):
        aws.accepted = aws.stages["AWSCURRENT"] = "new"

        connect()

        assert aws.tried == ["old", "new"]
        assert aws.regions == ["eu-west-1"]

    def test_connect_when_new_password_is_not_yet_current_then_uses_the_pending_one(
        self, aws, connect
    ):
        aws.accepted = aws.stages["AWSPENDING"] = "new"

        connect()

        assert aws.tried == ["old", "new"]

    def test_connect_when_changed_twice_then_uses_the_newest(self, aws, connect):
        for password in ("new", "newer"):
            aws.accepted = aws.stages["AWSCURRENT"] = password
            connect()

        assert aws.tried == ["old", "new", "new", "newer"]

    def test_connect_when_every_password_refused_then_raises(self, aws, connect):
        aws.accepted = "unknown"
        aws.stages["AWSPENDING"] = "other"

        with pytest.raises(
            (psycopg2.OperationalError, asyncpg.InvalidPasswordError),
            match="password authentication failed",
        ):
            connect()

        assert aws.tried == ["old", "other"]

    def test_connect_when_no_secret_is_set_then_raises_without_retrying(
        self, aws, connect, monkeypatch
    ):
        monkeypatch.delenv("POSTGRES_PASSWORD_SECRET_ARN")
        aws.accepted = aws.stages["AWSCURRENT"] = "new"

        with pytest.raises((psycopg2.OperationalError, asyncpg.InvalidPasswordError)):
            connect()

        assert aws.tried == ["old"]
        assert aws.reads == 0


def test_connect_after_a_change_then_secret_is_read_only_once(aws):
    aws.accepted = aws.stages["AWSCURRENT"] = "new"
    base.connect_postgres()
    reads = aws.reads

    base.connect_postgres()
    _connect_async()

    assert aws.reads == reads
    assert aws.tried == ["old", "new", "new", "new"]


def test_connect_when_database_is_down_then_secret_is_not_read(aws, monkeypatch):
    def refuse(*args, **kwargs):
        raise psycopg2.OperationalError("connection refused")

    monkeypatch.setattr(psycopg2, "connect", refuse)

    with pytest.raises(psycopg2.OperationalError, match="connection refused"):
        base.connect_postgres()

    assert aws.reads == 0


def test_connect_when_new_password_hits_another_error_then_raises_it(aws, monkeypatch):
    aws.stages["AWSPENDING"] = "new"

    def connect(dsn, password):
        errors = {"old": REFUSED, "new": "too many connections"}
        raise psycopg2.OperationalError(errors[password])

    monkeypatch.setattr(psycopg2, "connect", connect)

    with pytest.raises(psycopg2.OperationalError, match="too many connections"):
        base.connect_postgres()


def test_connect_when_password_changes_then_it_is_never_logged(aws, caplog):
    aws.accepted = aws.stages["AWSCURRENT"] = "s3cret-new-value"

    with caplog.at_level(logging.DEBUG):
        base.connect_postgres()

    assert "connected with the new one" in caplog.text
    assert "s3cret-new-value" not in caplog.text


def test_audit_pool_when_password_changed_then_connects_with_the_new_one(
    aws, monkeypatch
):
    aws.accepted = aws.stages["AWSCURRENT"] = "new"

    async def create_pool(connect, min_size, max_size, **kwargs):
        return await connect(**kwargs)

    monkeypatch.setattr(asyncpg, "create_pool", create_pool)
    monkeypatch.setattr(audit, "_pool", None)

    assert asyncio.run(audit._get_pool()) is not None
    assert aws.tried == ["old", "new"]


@pytest.mark.parametrize(
    "value", ["plain", "with space", "quo'te", r"back\slash", "a=b"]
)
def test_dsn_when_password_has_special_characters_then_it_survives(monkeypatch, value):
    monkeypatch.setenv("POSTGRES_PASSWORD", value)

    assert parse_dsn(base.build_postgres_dsn())["password"] == value
