"""The audit log records what administrators download, through the shared
helper in ui.backend.services.admin_audit."""

import uuid
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from starlette.requests import Request

from ui.backend.routes import llm_usage as llm_usage_routes
from ui.backend.routes import ratings as ratings_routes
from ui.backend.routes import testing as testing_routes
from ui.backend.services import admin_audit
from ui.backend.utils.app_limits import limiter

pytestmark = pytest.mark.unit

ADMIN = SimpleNamespace(id=uuid.uuid4(), email="admin@example.org", is_superuser=True)


def _request() -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/",
            "query_string": b"",
            "headers": [],
            "client": ("198.51.100.4", 1),
            "app": FastAPI(),
        }
    )


class TestRecordAdminChange:
    @pytest.mark.asyncio
    async def test_record_when_called_then_admin_address_and_plain_details(self):
        group_id = uuid.uuid4()
        with patch.object(admin_audit, "write_audit_event", AsyncMock()) as write:
            await admin_audit.record_admin_change(
                "group_datasources_set",
                ADMIN,
                _request(),
                group_id=group_id,
                before={"wfp", "uneg"},
                after=frozenset(),
                when=date(2026, 12, 3),
                changes={"is_active": {"from": True, "to": False}},
            )

        write.assert_awaited_once_with(
            "group_datasources_set",
            user_id=ADMIN.id,
            user_email="admin@example.org",
            ip_address="198.51.100.4",
            details={
                "group_id": str(group_id),
                "before": ["uneg", "wfp"],
                "after": [],
                "when": "2026-12-03",
                "changes": {"is_active": {"from": True, "to": False}},
            },
        )

    def test_client_ip_when_no_client_then_none(self):
        assert admin_audit.client_ip(None) is None
        assert admin_audit.client_ip(SimpleNamespace(client=None)) is None


class TestExportsRecorded:
    @pytest.fixture(autouse=True)
    def no_rate_limit(self, monkeypatch):
        monkeypatch.setattr(limiter, "enabled", False)

    @pytest.mark.asyncio
    async def test_ratings_export_when_downloaded_then_filters_recorded(self):
        session = SimpleNamespace(execute=AsyncMock(return_value=MagicMock()))
        session.execute.return_value.all.return_value = []
        request = _request()
        with patch.object(ratings_routes, "record_admin_change", AsyncMock()) as audit:
            await ratings_routes.export_ratings(
                request,
                rating_type="search_result",
                response_status=None,
                admin=ADMIN,
                session=session,
            )
        audit.assert_awaited_once_with(
            "ratings_exported",
            ADMIN,
            request,
            rating_type="search_result",
            response_status=None,
        )

    @pytest.mark.asyncio
    async def test_llm_usage_export_when_downloaded_then_report_recorded(self):
        request = _request()
        with patch.object(
            llm_usage_routes, "_fetch_usage_rows", AsyncMock(return_value=[])
        ), patch.object(llm_usage_routes, "record_admin_change", AsyncMock()) as audit:
            await llm_usage_routes.llm_usage_export(
                request,
                bucket="day",
                group_by="user",
                from_date=date(2026, 11, 1),
                to_date=date(2026, 11, 30),
                activity_type=None,
                sort_by="bucket_start",
                order="desc",
                admin=ADMIN,
                session=SimpleNamespace(),
            )
        event, who, sent = audit.await_args.args
        assert (event, who, sent) == ("llm_usage_exported", ADMIN, request)
        assert audit.await_args.kwargs["bucket"] == "day"
        assert audit.await_args.kwargs["group_by"] == "user"

    @pytest.mark.asyncio
    async def test_brief_check_export_when_downloaded_then_check_recorded(self):
        check_id = uuid.uuid4()
        brief_id = uuid.uuid4()
        check = SimpleNamespace(brief_id=brief_id, summary_stats={}, section_results=[])
        session = SimpleNamespace(refresh=AsyncMock())
        request = _request()
        with patch.object(
            testing_routes, "_get_check", AsyncMock(return_value=check)
        ), patch.object(
            testing_routes, "uses_claim_records", return_value=False
        ), patch.object(
            testing_routes, "check_rows", return_value=[]
        ), patch.object(
            testing_routes, "build_review_workbook", return_value=b"xlsx"
        ), patch.object(
            testing_routes, "record_admin_change", AsyncMock()
        ) as audit:
            response = await testing_routes.export_brief_check(
                request, check_id, admin=ADMIN, session=session
            )
        assert response.body == b"xlsx"
        audit.assert_awaited_once_with(
            "brief_check_exported",
            ADMIN,
            request,
            check_id=check_id,
            brief_id=brief_id,
        )
