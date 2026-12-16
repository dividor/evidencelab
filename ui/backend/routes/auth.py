"""Authentication routes — login, register, verify, OAuth callbacks."""

import base64
import hashlib
import logging
import os
import secrets
from typing import Literal, Optional, TypeGuard
from urllib.parse import urlparse, urlsplit, urlunsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from fastapi_users.exceptions import UserAlreadyExists
from fastapi_users.jwt import JWT_ALGORITHM, decode_jwt
from fastapi_users.router.oauth import STATE_TOKEN_AUDIENCE, generate_state_token

from ui.backend.auth.models import User
from ui.backend.auth.oauth import google_oauth_client, microsoft_oauth_client
from ui.backend.auth.schemas import UserCreate, UserRead
from ui.backend.auth.session_age import signed_in_at
from ui.backend.auth.users import (
    AUTH_SECRET,
    SessionJWTStrategy,
    bearer_backend,
    cookie_backend,
    cookie_transport,
    current_active_user,
    email_domain,
    email_domain_allowed,
    fastapi_users,
    get_user_manager,
)

logger = logging.getLogger(__name__)


def _provider_error(exc: Exception) -> str:
    """What the provider said when a token exchange failed, for the server log.

    The error code and the first line of its description; never the request,
    which carries the client secret.
    """
    response = getattr(exc, "response", None)
    if response is None:
        return f"{type(exc).__name__}: {exc}"
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}, body not JSON"
    description = (body.get("error_description") or "").splitlines()
    return (
        f"HTTP {response.status_code} error={body.get('error')} "
        f"codes={body.get('error_codes')} {description[0] if description else ''}"
    )


# Base URL for OAuth callbacks (must be reachable by the browser, not the
# internal Docker hostname).  Falls back to localhost:8000 for local dev.
_OAUTH_CALLBACK_BASE = os.environ.get(
    "OAUTH_CALLBACK_BASE_URL", "http://localhost:8000"
)

# Where to redirect the browser after a successful OAuth login.
_APP_BASE_URL = os.environ.get("APP_BASE_URL", "http://localhost:3000")

# Cap on the post-login return path; long enough for typical search-state URLs.
_MAX_RETURN_TO_LEN = 2048


def _is_safe_return_to(return_to: Optional[str]) -> TypeGuard[str]:
    """True iff return_to is a same-origin path safe to redirect to.

    Rejects protocol-relative URLs (`//evil.com`, `/\\evil.com`) and absolute
    URLs that would redirect off-domain. Length-capped to guard against abuse.
    """
    if not return_to:
        return False
    if len(return_to) > _MAX_RETURN_TO_LEN:
        return False
    if not return_to.startswith("/"):
        return False
    if return_to.startswith("//") or return_to.startswith("/\\"):
        return False
    return True


def _resolve_post_login_redirect(state: Optional[str]) -> str:
    """Decode the OAuth state JWT and return a safe absolute redirect URL.

    Falls back to _APP_BASE_URL when state is missing, invalid, or carries
    an unsafe return_to — defense in depth, even though state is signed.
    """
    if not state:
        return _APP_BASE_URL
    try:
        state_data = decode_jwt(state, AUTH_SECRET, [STATE_TOKEN_AUDIENCE])
    except Exception:
        return _APP_BASE_URL
    return_to = state_data.get("return_to")
    if not _is_safe_return_to(return_to):
        return _APP_BASE_URL
    return _APP_BASE_URL.rstrip("/") + return_to


# A sign-in with Google or Microsoft is tied to the browser that started it.
# /authorize puts a random PKCE code verifier in this cookie and the verifier's
# S256 challenge in the signed state; /callback goes on only when the cookie it
# receives matches the state, then sends the verifier with the code, so the
# provider checks it as well. The cookie is httpOnly and is sent only to the
# callback path. A callback it does not match starts a new sign-in instead (see
# _RETRY_CLAIM).
_OAUTH_FLOW_COOKIE = "evidencelab_oauth_flow"
# How long a sign-in may take, from /authorize to /callback.
_OAUTH_FLOW_SECONDS = 600
_AUTH_COOKIE_SECURE = os.environ.get("AUTH_COOKIE_SECURE", "true").lower() != "false"


def _pkce_challenge(verifier: str) -> str:
    """The S256 code challenge for VERIFIER (RFC 7636, section 4.2)."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


# A sign-in the callback refuses starts again by itself, once (see
# _SignInFlow.after_refusal), with the account picker, instead of showing an
# error page. It is refused when the person picks their account more than
# _OAUTH_FLOW_SECONDS after the trip started, or when another tab started a
# newer sign-in, since the browser holds one flow cookie. The web app makes both
# rare: after a timeout it goes to the provider only once the person is back.
# The new sign-in's state carries this claim, so a second refusal stops instead
# of going round.
_RETRY_CLAIM = "retry"
# Added to the app's address when the second try is refused too. The sign-in
# screen then says the sign-in could not be finished and shows its button.
_SIGN_IN_FAILED = "sign_in=failed"
# The account's email domain isn't in AUTH_ALLOWED_EMAIL_DOMAINS.
_SIGN_IN_NOT_ALLOWED = "sign_in=not_allowed"
# The provider sends the browser straight to the callback, so the person reads
# this text as it is.
_SIGN_IN_SITE_FAILURE = (
    "Sign-in failed because of a problem on this site, not with your account. "
    "Please try again in a few minutes."
)


class _RefusedSignIn(Exception):
    """The callback cannot finish this sign-in; REASON says why, for the log."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _checked_sign_in(state: Optional[str], verifier: Optional[str]) -> str:
    """VERIFIER, once STATE is ours, unexpired, and was issued with it.

    Raises _RefusedSignIn unless the state token decodes with the OAuth state
    audience and carries the challenge of the verifier this browser holds, so a
    sign-in started elsewhere cannot be finished here.
    """
    if not state:
        raise _RefusedSignIn("no state")
    try:
        state_data = decode_jwt(state, AUTH_SECRET, [STATE_TOKEN_AUDIENCE])
    except jwt.ExpiredSignatureError:
        raise _RefusedSignIn("state expired")
    except jwt.PyJWTError:
        raise _RefusedSignIn("state not issued by this site")
    if not verifier:
        raise _RefusedSignIn("no sign-in cookie")
    challenge = state_data.get("challenge")
    if not isinstance(challenge, str) or not secrets.compare_digest(
        challenge, _pkce_challenge(verifier)
    ):
        raise _RefusedSignIn("state belongs to another sign-in")
    return verifier


def _signed_state(state: Optional[str]) -> Optional[dict]:
    """STATE's claims if this site signed it for a sign-in, expired or not."""
    if not state:
        return None
    try:
        return jwt.decode(
            state,
            AUTH_SECRET,
            audience=[STATE_TOKEN_AUDIENCE],
            algorithms=[JWT_ALGORITHM],
            options={"verify_exp": False},
        )
    except jwt.PyJWTError:
        return None


def _signed_return_to(claims: Optional[dict]) -> Optional[str]:
    """The safe return path in signed state CLAIMS, if there is one."""
    return_to = claims.get("return_to") if claims else None
    if isinstance(return_to, str) and _is_safe_return_to(return_to):
        return return_to
    return None


def _sign_in_failed_url(return_to: Optional[str], mark: str = _SIGN_IN_FAILED) -> str:
    """The app's address for RETURN_TO, with MARK saying why the sign-in failed."""
    target = _APP_BASE_URL.rstrip("/") + (return_to or "/")
    parts = urlsplit(target)
    query = f"{parts.query}&{mark}" if parts.query else mark
    return urlunsplit(parts._replace(query=query))


# When DISABLE_EMAIL_LOGIN is true, email/password login and registration
# routes are not mounted at all — forcing users to sign in via OAuth only.
DISABLE_EMAIL_LOGIN = os.environ.get("DISABLE_EMAIL_LOGIN", "false").lower() in (
    "1",
    "true",
    "yes",
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Logout — registered BEFORE the built-in auth routers so it takes precedence
# over fastapi-users' logout (first-registered route wins), which returns 401
# when the session cookie is missing, expired, or invalid.
#
# Signing out must never depend on being signed in: a user whose cookie is
# stale (expired mid-session, network/VPN transition, clock skew) still needs
# the cookie cleared, otherwise they are stuck with a broken session they can
# neither use nor discard. The stateless JWT needs no server-side revocation,
# so unconditionally returning the cookie-clearing response is sufficient —
# and harmless when no cookie was present.
# ---------------------------------------------------------------------------


@router.post("/cookie-login/logout", tags=["auth"])
async def cookie_logout():
    """Clear the auth cookie for the current browser, session or not.

    Deliberately requires no authentication (see block comment above).

    Returns:
        Response: A 204 response carrying a cookie-clearing ``Set-Cookie``.
    """
    return await cookie_backend.transport.get_logout_response()


# ---------------------------------------------------------------------------
# Email/password auth — mounted only when DISABLE_EMAIL_LOGIN is not set:
# password sign-in, registration and password recovery (forgot-password,
# reset-password). Without password sign-in a new password could never be
# used, so a site that signs in only with Microsoft or Google offers no reset.
# The verify router remains available.
# ---------------------------------------------------------------------------

if not DISABLE_EMAIL_LOGIN:
    router.include_router(
        fastapi_users.get_auth_router(bearer_backend),
        prefix="/login",
        tags=["auth"],
    )
    router.include_router(
        fastapi_users.get_auth_router(cookie_backend),
        prefix="/cookie-login",
        tags=["auth"],
    )
    router.include_router(
        fastapi_users.get_register_router(UserRead, UserCreate),
        tags=["auth"],
    )
    router.include_router(
        fastapi_users.get_reset_password_router(),
        tags=["auth"],
    )

router.include_router(
    fastapi_users.get_verify_router(UserRead),
    tags=["auth"],
)


# ---------------------------------------------------------------------------
# Sliding-session refresh
#
# Re-issues the httpOnly auth cookie (and a fresh JWT) for the currently
# authenticated user. The frontend calls this on an interval while the user is
# active, so the access token's expiry always stays ahead of "now" and an
# active user is never logged out mid-session. An idle user makes no refresh
# call, so their cookie lapses at the configured lifetime — an intentional
# idle logout. Mounted unconditionally so both email and OAuth sessions slide.
#
# A valid session cookie is required (current_active_user returns 401
# otherwise), so this cannot bootstrap a session — only extend an existing one.
# The new token keeps the time of the original sign-in, so the session still
# ends AUTH_SESSION_MAX_AGE after it (ui/backend/auth/session_age.py).
# ---------------------------------------------------------------------------


def _session_signed_in_at(request: Request, strategy: SessionJWTStrategy) -> int:
    """When the sign-in behind this request's session token happened.

    Reads the tokens in the order sign-in does (a bearer token, then the
    cookie). current_active_user has already accepted one of them.
    """
    scheme, _, bearer = request.headers.get("authorization", "").partition(" ")
    tokens = [bearer] if scheme.lower() == "bearer" else []
    tokens.append(request.cookies.get(cookie_transport.cookie_name, ""))
    for token in tokens:
        claims = strategy.decode(token) if token else None
        started = signed_in_at(claims) if claims else None
        if started is not None:
            return started
    raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)


@router.post("/refresh", tags=["auth"])
async def refresh_session(
    request: Request,
    user: User = Depends(current_active_user),
    strategy: SessionJWTStrategy = Depends(cookie_backend.get_strategy),
):
    """Re-issue the auth cookie for the current user (sliding session).

    Args:
        request: The request, whose session token says when the person signed in.
        user: The authenticated user, resolved from the existing auth cookie.
        strategy: The cookie backend's JWT strategy.

    Returns:
        Response: A 204 response carrying a refreshed ``Set-Cookie`` header.
    """
    token = await strategy.write_token(
        user, signed_in_at=_session_signed_in_at(request, strategy)
    )
    return await cookie_transport.get_login_response(token)


# ---------------------------------------------------------------------------
# OAuth providers (only registered when credentials are configured)
#
# We use cookie_backend so the auth cookie is set on the callback response.
# The callback response is converted to a redirect back to the app so the
# browser doesn't just display JSON.
# ---------------------------------------------------------------------------


class _SignInFlow:
    """One provider's sign-ins: the flow cookie, new sign-ins, and refusals."""

    def __init__(self, oauth_client, provider_name: str):
        self.oauth_client = oauth_client
        self.provider_name = provider_name
        self.callback_url = f"{_OAUTH_CALLBACK_BASE}/auth/{provider_name}/callback"
        # The browser-facing path of the callback (behind /api in production).
        self.callback_path = urlparse(self.callback_url).path

    def set_cookie(self, response: Response, verifier: str) -> None:
        response.set_cookie(
            _OAUTH_FLOW_COOKIE,
            verifier,
            max_age=_OAUTH_FLOW_SECONDS,
            path=self.callback_path,
            secure=_AUTH_COOKIE_SECURE,
            httponly=True,
            samesite="lax",
        )

    def clear_cookie(self, response: Response) -> None:
        response.delete_cookie(
            _OAUTH_FLOW_COOKIE,
            path=self.callback_path,
            secure=_AUTH_COOKIE_SECURE,
            httponly=True,
            samesite="lax",
        )

    async def start(
        self,
        return_to: Optional[str],
        prompt: Optional[str] = None,
        retry: bool = False,
    ) -> tuple[str, str]:
        """A new sign-in: the provider's address and the verifier to keep."""
        verifier = secrets.token_urlsafe(64)
        challenge = _pkce_challenge(verifier)
        state_data: dict = {"challenge": challenge}
        if _is_safe_return_to(return_to):
            state_data["return_to"] = return_to
        if retry:
            state_data[_RETRY_CLAIM] = True
        state = generate_state_token(
            state_data, AUTH_SECRET, lifetime_seconds=_OAUTH_FLOW_SECONDS
        )
        # httpx-oauth's Microsoft client drops code_challenge arguments, so the
        # challenge goes in as extra parameters, which both clients pass on.
        extras_params = {"code_challenge": challenge, "code_challenge_method": "S256"}
        if prompt:
            extras_params["prompt"] = prompt
        authorization_url = await self.oauth_client.get_authorization_url(
            self.callback_url, state, extras_params=extras_params
        )
        return authorization_url, verifier

    async def after_refusal(
        self, reason: str, state: Optional[str]
    ) -> RedirectResponse:
        """Start the sign-in again, or after a second refusal, give up.

        Either way the browser goes on: to the provider, or back to the app
        with the _SIGN_IN_FAILED mark. The return path is kept when this site
        signed the refused state, even if it has expired.
        """
        claims = _signed_state(state)
        return_to = _signed_return_to(claims)
        if claims and claims.get(_RETRY_CLAIM):
            logger.warning(
                "OAuth %s sign-in refused again (%s); asking the person to sign in",
                self.provider_name,
                reason,
            )
            redirect = RedirectResponse(
                url=_sign_in_failed_url(return_to), status_code=302
            )
            self.clear_cookie(redirect)
            return redirect
        logger.info(
            "OAuth %s sign-in refused (%s); starting a new one",
            self.provider_name,
            reason,
        )
        authorization_url, verifier = await self.start(
            return_to, prompt="select_account", retry=True
        )
        redirect = RedirectResponse(url=authorization_url, status_code=302)
        self.set_cookie(redirect, verifier)
        return redirect

    def refuse_domain(
        self, account_email: str, state: Optional[str]
    ) -> RedirectResponse:
        """Send back an account whose domain AUTH_ALLOWED_EMAIL_DOMAINS doesn't list.

        No account is made or signed in. The log names the domain, not the address.
        """
        logger.warning(
            "OAuth %s sign-in refused: email domain %s is not allowed",
            self.provider_name,
            email_domain(account_email),
        )
        redirect = RedirectResponse(
            url=_sign_in_failed_url(
                _signed_return_to(_signed_state(state)), _SIGN_IN_NOT_ALLOWED
            ),
            status_code=302,
        )
        self.clear_cookie(redirect)
        return redirect


def _make_oauth_router(oauth_client, provider_name: str):
    """Create an OAuth router that sets a cookie and redirects to the app.

    fastapi_users' built-in OAuth callback returns a 204 with the auth
    cookie set.  We wrap it: the /authorize endpoint returns JSON with
    the authorization_url (consumed by the frontend), and the /callback
    endpoint authenticates the user, sets the httpOnly auth cookie, then
    redirects the browser back to the application — preserving the path
    and query string the user was on (carried through the signed state JWT).

    Each sign-in is bound to the browser that started it and uses PKCE (see
    _OAUTH_FLOW_COOKIE). The scopes are always the client's own minimal set.

    /authorize takes one optional ``prompt``, ``select_account``: the provider
    then shows its account picker instead of signing in an account it already
    knows without asking. The app asks for it after someone signs out or their
    session times out. Any other value is refused.

    A callback that cannot finish the sign-in starts a new one, once (see
    _RETRY_CLAIM). It asks for the account picker too, so nothing signs the
    person back in without them choosing an account.
    """
    oauth_router = APIRouter()
    flow = _SignInFlow(oauth_client, provider_name)

    # --- /authorize --------------------------------------------------------
    @oauth_router.get("/authorize")
    async def authorize(
        response: Response,
        return_to: Optional[str] = Query(None),
        prompt: Optional[Literal["select_account"]] = Query(None),
    ):
        authorization_url, verifier = await flow.start(return_to, prompt)
        flow.set_cookie(response, verifier)
        return {"authorization_url": authorization_url}

    # --- /callback ---------------------------------------------------------
    @oauth_router.get("/callback")
    async def callback(
        request: Request,
        code: str = Query(...),
        state: str = Query(None),
        user_manager=Depends(get_user_manager),
        strategy=Depends(cookie_backend.get_strategy),
    ):
        try:
            verifier = _checked_sign_in(state, request.cookies.get(_OAUTH_FLOW_COOKIE))
        except _RefusedSignIn as refused:
            return await flow.after_refusal(refused.reason, state)
        # Exchange code for token; the provider checks the verifier too.
        try:
            token = await oauth_client.get_access_token(
                code, flow.callback_url, verifier
            )
        except Exception as exc:
            logger.warning(
                "OAuth %s token exchange failed: %s",
                provider_name,
                _provider_error(exc),
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="OAUTH_EXCHANGE_ERROR",
            )

        account_id, account_email = await oauth_client.get_id_email(
            token["access_token"]
        )
        if account_email is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="OAUTH_NOT_AVAILABLE_EMAIL",
            )

        if not email_domain_allowed(account_email):
            return flow.refuse_domain(account_email, state)

        # Create or link user
        try:
            user = await user_manager.oauth_callback(
                oauth_client.name,
                token["access_token"],
                account_id,
                account_email,
                token.get("expires_at"),
                token.get("refresh_token"),
                request,
                associate_by_email=True,
                is_verified_by_default=True,
            )
        except UserAlreadyExists:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="OAUTH_USER_ALREADY_EXISTS",
            )
        except Exception:
            # The site failed, not the person: for example, the database refused
            # the connection. A 500 tells them so, and alerts count it.
            logger.exception(
                "OAuth %s sign-in could not create or link the user", provider_name
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=_SIGN_IN_SITE_FAILURE,
            )

        if not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="LOGIN_BAD_CREDENTIALS",
            )

        # Log in via cookie backend — sets the httpOnly auth cookie
        login_response = await cookie_backend.login(strategy, user)

        # Convert to a redirect, preserving the Set-Cookie header. Land back
        # on the URL the user was on before OAuth (carried in the signed
        # state JWT), so search-state query params survive the round-trip.
        redirect_target = _resolve_post_login_redirect(state)
        redirect = RedirectResponse(url=redirect_target, status_code=302)
        for header_name, header_value in login_response.raw_headers:
            if header_name.lower() == b"set-cookie":
                redirect.raw_headers.append((header_name, header_value))
        # Each sign-in's cookie is used once.
        flow.clear_cookie(redirect)

        return redirect

    return oauth_router


if google_oauth_client is not None:
    router.include_router(
        _make_oauth_router(google_oauth_client, "google"),
        prefix="/google",
        tags=["auth"],
    )

if microsoft_oauth_client is not None:
    router.include_router(
        _make_oauth_router(microsoft_oauth_client, "microsoft"),
        prefix="/microsoft",
        tags=["auth"],
    )
