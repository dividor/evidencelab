"""Guards against taking over an account: no email or password change through
PATCH /users/me, a Google or Microsoft sign-in that claims an unverified
account, and FIRST_SUPERUSER_EMAIL only for a verified account."""

import secrets
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi_users import exceptions as fu_exceptions
from pydantic import ValidationError

from ui.backend.auth import first_admin
from ui.backend.auth import users as users_module
from ui.backend.auth.schemas import (
    EMAIL_NOT_CHANGEABLE,
    PASSWORD_NOT_CHANGEABLE,
    UserUpdate,
)
from ui.backend.auth.users import UserManager

pytestmark = pytest.mark.unit

# The hash the password helper returns for the random replacement password.
REPLACEMENT_HASH = secrets.token_hex(16)


class TestUserUpdate:
    def test_update_when_names_only_then_accepted(self):
        update = UserUpdate(first_name="Ada", last_name="Lovelace")
        assert update.create_update_dict() == {
            "first_name": "Ada",
            "last_name": "Lovelace",
        }

    def test_update_when_email_given_then_refused(self):
        with pytest.raises(ValidationError, match=EMAIL_NOT_CHANGEABLE):
            UserUpdate(email="someone.else@example.org")

    def test_update_when_password_given_then_refused(self):
        with pytest.raises(ValidationError, match="Forgot password"):
            UserUpdate(password=secrets.token_urlsafe(16))
        assert "Forgot password" in PASSWORD_NOT_CHANGEABLE


def _user(*, verified: bool, active: bool = True):
    return SimpleNamespace(
        id=uuid.uuid4(),
        email="person@example.org",
        is_verified=verified,
        is_active=active,
        oauth_accounts=[],
    )


def _manager(existing):
    """A UserManager whose database holds EXISTING (or no account)."""
    user_db = AsyncMock()
    user_db.get_by_oauth_account.return_value = None
    user_db.get_by_email.return_value = existing
    user_db.add_oauth_account.side_effect = lambda user, _account: user
    user_db.update.side_effect = lambda user, changes: SimpleNamespace(
        **{**vars(user), **changes}
    )
    manager = UserManager(user_db)
    manager.password_helper = MagicMock()
    manager.password_helper.generate.return_value = secrets.token_urlsafe(16)
    manager.password_helper.hash.return_value = REPLACEMENT_HASH
    return manager


async def _sign_in(manager):
    return await manager.oauth_callback(
        "microsoft",
        "access-token",
        "account-1",
        "person@example.org",
        associate_by_email=True,
        is_verified_by_default=True,
    )


class TestOAuthLinking:
    @pytest.fixture(autouse=True)
    def audit(self):
        with patch.object(users_module, "write_audit_event", AsyncMock()) as audit:
            yield audit

    @pytest.mark.asyncio
    async def test_link_when_account_unverified_then_password_replaced(self, audit):
        existing = _user(verified=False)
        manager = _manager(existing)

        user = await _sign_in(manager)

        assert user.id == existing.id
        manager.user_db.update.assert_awaited_once()
        changes = manager.user_db.update.await_args.args[1]
        assert changes == {"is_verified": True, "hashed_password": REPLACEMENT_HASH}
        assert user.is_verified is True
        assert audit.await_args.args[0] == "oauth_sign_in"
        assert audit.await_args.kwargs["details"] == {
            "provider": "microsoft",
            "active": True,
            "password_replaced": True,
        }

    @pytest.mark.asyncio
    async def test_link_when_account_verified_then_password_kept(self, audit):
        existing = _user(verified=True)
        manager = _manager(existing)

        user = await _sign_in(manager)

        assert user is existing
        manager.user_db.update.assert_not_awaited()
        assert audit.await_args.kwargs["details"]["password_replaced"] is False

    @pytest.mark.asyncio
    async def test_sign_in_when_account_linked_before_then_recorded(self, audit):
        """A repeat sign-in (an account already linked to this provider) is
        recorded too: before, only the first was, as a registration."""
        existing = _user(verified=True)
        existing.oauth_accounts = []
        manager = _manager(existing)
        manager.user_db.get_by_oauth_account.return_value = existing

        await _sign_in(manager)

        audit.assert_awaited_once()
        assert audit.await_args.kwargs["user_id"] == existing.id

    @pytest.mark.asyncio
    async def test_sign_in_when_switched_off_then_recorded_as_inactive(self, audit):
        existing = _user(verified=True, active=False)
        manager = _manager(existing)
        manager.user_db.get_by_oauth_account.return_value = existing

        await _sign_in(manager)

        assert audit.await_args.kwargs["details"]["active"] is False

    @pytest.mark.asyncio
    async def test_unverified_lookup_when_no_account_then_none(self):
        manager = _manager(None)
        manager.get_by_email = AsyncMock(side_effect=fu_exceptions.UserNotExists())
        assert await manager._unverified_account("nobody@example.org") is None


class _Sessions:
    """An async session factory whose query finds USER."""

    def __init__(self, user):
        result = MagicMock()
        result.scalars.return_value.first.return_value = user
        self.session = SimpleNamespace(
            execute=AsyncMock(return_value=result), commit=AsyncMock()
        )

    def __call__(self):
        return self

    async def __aenter__(self):
        return self.session

    async def __aexit__(self, *exc):
        return False


class TestFirstSuperuser:
    @pytest.fixture(autouse=True)
    def audit(self):
        with patch.object(first_admin, "write_audit_event", AsyncMock()) as audit:
            yield audit

    @pytest.mark.asyncio
    async def test_promote_when_verified_then_admin(self, audit):
        user = SimpleNamespace(
            id=uuid.uuid4(),
            email="admin@example.org",
            is_superuser=False,
            is_verified=True,
        )
        sessions = _Sessions(user)

        promoted = await first_admin.promote_first_superuser(
            sessions, " Admin@Example.org "
        )

        assert promoted is True
        assert sessions.session.execute.await_count == 2
        sessions.session.commit.assert_awaited_once()
        assert audit.await_args.args[0] == "admin_granted"
        assert audit.await_args.kwargs["user_id"] == user.id

    @pytest.mark.asyncio
    async def test_promote_when_unverified_then_not_admin(self, audit):
        user = SimpleNamespace(
            id=uuid.uuid4(),
            email="admin@example.org",
            is_superuser=False,
            is_verified=False,
        )
        sessions = _Sessions(user)

        assert (
            await first_admin.promote_first_superuser(sessions, "admin@example.org")
            is False
        )
        assert sessions.session.execute.await_count == 1
        sessions.session.commit.assert_not_awaited()
        audit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_promote_when_no_account_then_nothing(self, audit):
        sessions = _Sessions(None)
        assert (
            await first_admin.promote_first_superuser(sessions, "admin@example.org")
            is False
        )
        audit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_promote_when_already_admin_then_nothing(self, audit):
        user = SimpleNamespace(
            id=uuid.uuid4(),
            email="admin@example.org",
            is_superuser=True,
            is_verified=True,
        )
        sessions = _Sessions(user)
        assert (
            await first_admin.promote_first_superuser(sessions, "admin@example.org")
            is False
        )
        sessions.session.commit.assert_not_awaited()
