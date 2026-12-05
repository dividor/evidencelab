"""Admin-made API keys are shown once, when made, and never stored."""

import hashlib
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from starlette.requests import Request

from ui.backend.auth.models import ApiKey
from ui.backend.auth.schemas import ApiKeyCreate, ApiKeyRead
from ui.backend.routes import api_keys as api_key_routes
from ui.backend.utils.app_limits import limiter

pytestmark = pytest.mark.unit

ADMIN = SimpleNamespace(id=uuid.uuid4(), email="admin@example.org")


def _request() -> Request:
    return Request(
        {"type": "http", "method": "POST", "path": "/api-keys/", "headers": []}
    )


class TestApiKeyNotStored:
    def test_model_when_inspected_then_has_no_key_copy(self):
        assert "key_value" not in ApiKey.__table__.columns

    def test_listing_schema_when_inspected_then_has_no_key_field(self):
        assert "key_value" not in ApiKeyRead.model_fields
        assert "key" not in ApiKeyRead.model_fields

    def test_master_key_route_when_listed_then_absent(self):
        paths = {route.path for route in api_key_routes.router.routes}
        assert "/legacy" not in paths


class TestCreateApiKey:
    @pytest.fixture(autouse=True)
    def quiet(self, monkeypatch):
        monkeypatch.setattr(limiter, "enabled", False)
        monkeypatch.setattr(api_key_routes, "invalidate_cache", MagicMock())
        monkeypatch.setattr(api_key_routes, "write_audit_event", AsyncMock())

    @pytest.mark.asyncio
    async def test_create_when_called_then_key_returned_and_only_hash_kept(self):
        added = []

        async def refresh(obj):
            obj.id = uuid.uuid4()
            obj.is_active = True
            obj.created_at = datetime.now(timezone.utc)

        session = SimpleNamespace(
            add=added.append, commit=AsyncMock(), refresh=AsyncMock(side_effect=refresh)
        )
        created = await api_key_routes.create_api_key(
            _request(), ApiKeyCreate(label="Reports"), admin=ADMIN, session=session
        )

        stored = added[0]
        assert created.key.startswith("el_")
        assert stored.key_hash == hashlib.sha256(created.key.encode()).hexdigest()
        assert created.key not in {
            str(value) for value in vars(stored).values() if value is not None
        }


class TestListApiKeys:
    @pytest.mark.asyncio
    async def test_list_when_called_then_no_key_values(self):
        key = ApiKey(
            id=uuid.uuid4(),
            label="Reports",
            key_hash="0" * 64,
            key_prefix="el_abc1234",
            is_active=True,
            created_at=datetime.now(timezone.utc),
        )
        result = MagicMock()
        result.all.return_value = [(key, "admin@example.org")]
        session = SimpleNamespace(execute=AsyncMock(return_value=result))

        listed = await api_key_routes.list_api_keys(admin=ADMIN, session=session)

        assert [item.model_dump().keys() for item in listed][0] == set(
            ApiKeyRead.model_fields
        )
        assert listed[0].key_prefix == "el_abc1234"
