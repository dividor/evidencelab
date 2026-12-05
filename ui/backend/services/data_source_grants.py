"""Which data sources the signed-in user may use, enforced for every request.

An administrator gives each group access to some data sources (Admin > Groups >
Dataset Access). A signed-in user may use only the data sources their groups
were given. Every route reaches a data source through
``ui.backend.utils.app_state.validate_data_source`` (directly, or through
``get_db_for_source`` and ``get_pg_for_source``), so the check is made there:

* :func:`load_request_grants`, a dependency on the whole API, finds the user
  the request is signed in as and records the data sources they may use.
* :func:`check_request_grant`, called by ``validate_data_source``, refuses any
  other data source with a 403. A request that names no data source is checked
  against the one it falls back to.

The MCP server records the same limit for a signed-in MCP user
(:func:`limit_to_user`), so its tools are held to it too.

Not limited, as on /config/datasources: signed-out visitors, requests made with
an API key and no user session, administrators, and code that runs outside a
request (the pipeline and scripts).

A session for a user who no longer exists or whose account an administrator
switched off ends at once: every request it makes is refused with a 401
(:class:`SessionEnded`), not only those that name a data source.
"""

import uuid
from contextvars import ContextVar
from typing import FrozenSet, List, Optional

from fastapi import HTTPException, Request

NO_DATA_SOURCE_ACCESS = (
    "You don't have access to this data source. Ask an administrator "
    "to add you to a group that has it."
)
SESSION_ENDED = (
    "This account has been switched off or removed. Ask an administrator "
    "if you need access."
)
SESSION_COOKIE = "evidencelab_auth"

# The data sources this request may use, by key and storage name. None: not
# limited.
_PERMITTED: ContextVar[Optional[FrozenSet[str]]] = ContextVar(
    "permitted_data_sources", default=None
)


class DataSourceDenied(HTTPException):
    """A data source the request's user may not use: a 403 for the API, and a
    plain sentence where the message is shown as text (an MCP tool error)."""

    def __init__(self) -> None:
        super().__init__(status_code=403, detail=NO_DATA_SOURCE_ACCESS)

    def __str__(self) -> str:
        return NO_DATA_SOURCE_ACCESS


class SessionEnded(HTTPException):
    """A session whose account no longer exists or has been switched off: a 401
    for the API, and a plain sentence where it is shown as text (MCP)."""

    def __init__(self) -> None:
        super().__init__(status_code=401, detail=SESSION_ENDED)

    def __str__(self) -> str:
        return SESSION_ENDED


def check_request_grant(source: str) -> None:
    """Refuse a data source the request's user may not use (403)."""
    permitted = _PERMITTED.get()
    if permitted is not None and source not in permitted:
        raise DataSourceDenied()


def limit_request(permitted: Optional[FrozenSet[str]]) -> None:
    """Hold the rest of this request to *permitted* (None: no limit)."""
    _PERMITTED.set(permitted)


async def sources_for_user(session, user_id: uuid.UUID) -> Optional[FrozenSet[str]]:
    """The data sources a user may use: None (every one) for an administrator.

    Raises:
        SessionEnded: The user no longer exists or has been switched off.
    """
    from starlette.concurrency import run_in_threadpool

    from ui.backend.auth.models import User
    from ui.backend.services.permissions import (
        get_user_datasource_keys,
        granted_source_names,
    )

    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise SessionEnded()
    if user.is_superuser:
        return None
    allowed = await get_user_datasource_keys(session, user.id)
    return await run_in_threadpool(granted_source_names, allowed)


async def limit_to_user(user_id: uuid.UUID) -> None:
    """Hold the rest of this request to *user_id*'s data sources. Reads them in
    a short session of its own, so no database connection is kept while the
    request does its work."""
    from ui.backend.auth.db import async_session_factory

    async with async_session_factory() as session:
        permitted = await sources_for_user(session, user_id)
    limit_request(permitted)


def _session_tokens(request: Request) -> List[str]:
    """Session tokens in the order sign-in reads them: a bearer token, then
    the session cookie."""
    scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
    tokens = [bearer] if scheme.lower() == "bearer" else []
    tokens.append(request.cookies.get(SESSION_COOKIE, ""))
    return tokens


def session_user(request: Request) -> Optional[uuid.UUID]:
    """The user the request is signed in as, or None when it carries no
    session signed by this server."""
    from ui.backend.auth.request_checks import session_user_id
    from ui.backend.auth.users import AUTH_SECRET

    for token in _session_tokens(request):
        subject = session_user_id(token, AUTH_SECRET)
        if subject is None:
            continue
        try:
            return uuid.UUID(subject)
        except ValueError:
            continue
    return None


async def load_request_grants(request: Request) -> None:
    """Dependency on the whole API: limit a signed-in user's request to the data
    sources their groups were given."""
    from ui.backend.auth.optional_user import USER_MODULE_ENABLED

    if not USER_MODULE_ENABLED:
        return
    user_id = session_user(request)
    if user_id is not None:
        await limit_to_user(user_id)
