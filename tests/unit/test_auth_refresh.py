"""Unit tests for the sliding-session refresh endpoint (POST /auth/refresh)."""

import time
import uuid
from types import SimpleNamespace

import jwt
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

COOKIE_NAME = "evidencelab_auth"
USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000042")


def _build_app(*, authenticated: bool) -> FastAPI:
    """Build a FastAPI app mounting the real auth router and session strategy.

    Args:
        authenticated: When True, override the user dependency so the request
            is treated as an authenticated user.

    Returns:
        FastAPI: The configured application.
    """
    from ui.backend.auth.users import current_active_user
    from ui.backend.routes import auth as auth_routes

    app = FastAPI()
    app.include_router(auth_routes.router, prefix="/auth")

    if authenticated:
        app.dependency_overrides[current_active_user] = lambda: SimpleNamespace(
            id=USER_ID
        )
    return app


def _session(signed_in_at: int) -> str:
    """A session token from a sign-in at SIGNED_IN_AT, as the app issues it."""
    from ui.backend.auth.users import AUTH_SECRET

    return jwt.encode(
        {
            "sub": str(USER_ID),
            "aud": ["fastapi-users:auth"],
            "exp": int(time.time()) + 600,
            "auth_time": signed_in_at,
        },
        AUTH_SECRET,
        algorithm="HS256",
    )


def _claims(token: str) -> dict:
    from ui.backend.auth.users import AUTH_SECRET

    return jwt.decode(
        token, AUTH_SECRET, algorithms=["HS256"], audience=["fastapi-users:auth"]
    )


@pytest.mark.unit
def test_refresh_when_authenticated_reissues_cookie_with_same_sign_in_time():
    """A refresh returns 204 and a new cookie for the same user that keeps the
    time of the original sign-in, so AUTH_SESSION_MAX_AGE still counts from it."""
    signed_in_at = int(time.time()) - 3000
    client = TestClient(_build_app(authenticated=True))
    client.cookies.set(COOKIE_NAME, _session(signed_in_at))

    resp = client.post("/auth/refresh")

    assert resp.status_code == 204
    fresh = resp.cookies.get(COOKIE_NAME)
    claims = _claims(fresh)
    assert claims["sub"] == str(USER_ID)
    assert claims["auth_time"] == signed_in_at
    assert claims["exp"] > time.time() + 60


@pytest.mark.unit
def test_refresh_when_bearer_token_then_its_sign_in_time_kept():
    signed_in_at = int(time.time()) - 100
    client = TestClient(_build_app(authenticated=True))

    resp = client.post(
        "/auth/refresh", headers={"Authorization": f"Bearer {_session(signed_in_at)}"}
    )

    assert resp.status_code == 204
    assert _claims(resp.cookies.get(COOKIE_NAME))["auth_time"] == signed_in_at


@pytest.mark.unit
def test_refresh_when_session_past_max_age_then_401(monkeypatch):
    from ui.backend.auth import session_age

    monkeypatch.setattr(session_age, "SESSION_MAX_AGE_SECONDS", 3600)
    client = TestClient(_build_app(authenticated=True))
    client.cookies.set(COOKIE_NAME, _session(int(time.time()) - 3601))

    resp = client.post("/auth/refresh")

    assert resp.status_code == 401
    assert COOKIE_NAME not in resp.cookies


@pytest.mark.unit
def test_refresh_when_unauthenticated_returns_401():
    """Refresh without a valid session is rejected (cannot bootstrap)."""
    client = TestClient(_build_app(authenticated=False))

    resp = client.post("/auth/refresh")

    assert resp.status_code == 401
