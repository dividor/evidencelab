"""Keep connecting to Postgres after the database password changes.

On AWS, RDS changes the database password on a schedule and keeps it in
Secrets Manager. A container is given ``POSTGRES_PASSWORD`` once, when it
starts, so after a change the database refuses every new connection it opens.

When ``POSTGRES_PASSWORD_SECRET_ARN`` names that secret, a refused password is
read again from Secrets Manager and the connection is tried once more with it.
Two versions of the secret are tried, because RDS gives the database the new
password before it marks it as current. In two changes measured on 2 January
2027, connections were refused for about a minute in which the new password was
only in the ``AWSPENDING`` version.

Without the setting, a refused password is an error straight away.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Awaitable, Callable, List, Optional, TypeVar

import asyncpg
import boto3
import psycopg2
from botocore.config import Config

logger = logging.getLogger(__name__)

Connection = TypeVar("Connection")

ARN_SETTING = "POSTGRES_PASSWORD_SECRET_ARN"

# A request is waiting for the connection, so don't wait long for the secret.
_SECRETS_CONFIG = Config(
    connect_timeout=2, read_timeout=2, retries={"total_max_attempts": 2}
)


class _KnownPassword:
    """The password this process last connected with, once it has changed."""

    value: Optional[str] = None


def database_password() -> str:
    """The password to try first."""
    if _KnownPassword.value is not None:
        return _KnownPassword.value
    return os.getenv("POSTGRES_PASSWORD", "evidencelab")


def _is_refused_password(error: psycopg2.OperationalError) -> bool:
    # psycopg2 gives a failed connection no error code, only the server's text.
    return "password authentication failed" in str(error)


def _read_secret(secret_arn: str) -> List[str]:
    """The secret's current password, then the one being changed to, if any."""
    region = secret_arn.split(":")[3]
    client = boto3.client("secretsmanager", region_name=region, config=_SECRETS_CONFIG)
    passwords = [_read_version(client, secret_arn, "AWSCURRENT")]
    try:
        passwords.append(_read_version(client, secret_arn, "AWSPENDING"))
    except client.exceptions.ResourceNotFoundException:
        # Normal: a secret has this version only once a change has begun.
        logger.debug("No database password change is in progress")
    return passwords


def _read_version(client: Any, secret_arn: str, stage: str) -> str:
    answer = client.get_secret_value(SecretId=secret_arn, VersionStage=stage)
    return json.loads(answer["SecretString"])["password"]


def _other_passwords(refused: str) -> List[str]:
    """Passwords from Secrets Manager worth trying after REFUSED."""
    secret_arn = os.getenv(ARN_SETTING)
    if not secret_arn:
        return []
    return [p for p in dict.fromkeys(_read_secret(secret_arn)) if p != refused]


def _remember(password: str) -> None:
    _KnownPassword.value = password
    logger.info("The database password changed; connected with the new one")


def connect_with_password(connect: Callable[[str], Connection]) -> Connection:
    """Call CONNECT, a psycopg2 connect, with the password the database accepts."""
    password = database_password()
    try:
        return connect(password)
    except psycopg2.OperationalError as error:
        if not _is_refused_password(error):
            raise
        for other in _other_passwords(password):
            try:
                connection = connect(other)
            except psycopg2.OperationalError as other_error:
                if not _is_refused_password(other_error):
                    raise
                continue
            _remember(other)
            return connection
        raise


async def connect_with_password_async(
    connect: Callable[[str], Awaitable[Connection]],
) -> Connection:
    """As ``connect_with_password``, for an asyncpg connect."""
    password = database_password()
    try:
        return await connect(password)
    except asyncpg.InvalidPasswordError:
        # boto3 blocks, so it runs on a thread and other requests carry on.
        for other in await asyncio.to_thread(_other_passwords, password):
            try:
                connection = await connect(other)
            except asyncpg.InvalidPasswordError:
                continue
            _remember(other)
            return connection
        raise


async def connect_asyncpg(*args: Any, **kwargs: Any) -> asyncpg.Connection:
    """``asyncpg.connect`` with the password the database accepts."""

    async def connect(password: str) -> asyncpg.Connection:
        return await asyncpg.connect(*args, **{**kwargs, "password": password})

    return await connect_with_password_async(connect)
