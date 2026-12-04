"""How long one sign-in lasts, however often its session is refreshed.

The web app refreshes the session cookie while the person is active, so without
a limit a session could last for ever. Each session token carries the time the
person signed in (``auth_time``). A refresh keeps that time, and once it is
older than ``AUTH_SESSION_MAX_AGE`` seconds the token no longer counts and the
person signs in again.

A token without ``auth_time`` (issued before this limit existed) doesn't count
either, so a site that starts using the limit asks everyone to sign in once.
``AUTH_SESSION_MAX_AGE=0`` turns the limit off.

This module only reads the environment, so the light-weight checks that import
it (``request_checks``, the MCP server) stay light.
"""

import os
import time
from typing import Any, Mapping, Optional

AUTH_TIME_CLAIM = "auth_time"

# 12 hours: a working day, after which the person signs in again.
SESSION_MAX_AGE_SECONDS = int(os.environ.get("AUTH_SESSION_MAX_AGE", "43200"))


def signed_in_at(claims: Mapping[str, Any]) -> Optional[int]:
    """When the person behind a decoded session token signed in, as Unix
    seconds, or None when the token doesn't say."""
    value = claims.get(AUTH_TIME_CLAIM)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def session_too_old(claims: Mapping[str, Any], now: Optional[float] = None) -> bool:
    """True when a decoded session token's sign-in is older than the limit, or
    the token doesn't say when the sign-in was. Always False with the limit off."""
    if SESSION_MAX_AGE_SECONDS <= 0:
        return False
    started = signed_in_at(claims)
    if started is None:
        return True
    current = time.time() if now is None else now
    return current - started > SESSION_MAX_AGE_SECONDS
