"""MCP / A2A audit log read routes (admin only)."""

import json
import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import bindparam, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ui.backend.auth.db import get_async_session
from ui.backend.auth.users import current_superuser

logger = logging.getLogger(__name__)
router = APIRouter()


class McpAuditEntry(BaseModel):
    id: int
    created_at: str
    protocol: str
    tool_name: str
    auth_type: str
    user_id: Optional[str] = None
    user_email: Optional[str] = None
    user_display_name: Optional[str] = None
    client_ip: Optional[str] = None
    duration_ms: Optional[float] = None
    status: str
    error_message: Optional[str] = None
    output_summary: Optional[str] = None
    input_params: Optional[str] = None


class McpAuditResponse(BaseModel):
    items: List[McpAuditEntry]
    total: int
    page: int
    page_size: int


# The filters an admin can choose, each a fixed condition with a bound value.
_AUDIT_FILTERS = {
    "protocol": text("protocol = :protocol"),
    "status": text("status = :status"),
}

_AUDIT_COLUMNS = (
    "a.id",
    "a.created_at",
    "a.protocol",
    "a.tool_name",
    "a.auth_type",
    "a.user_id",
    "a.client_ip",
    "a.duration_ms",
    "a.status",
    "a.error_message",
    "a.output_summary",
    "a.input_params",
    "u.email AS user_email",
    "NULLIF(TRIM(COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, '')), '')"
    " AS user_display_name",
)

# Audit rows with the account that made each call, when there is one.
_AUDIT_FROM = (
    "mcp_audit_log a LEFT JOIN users u ON u.id::text = a.user_id"
    " AND a.user_id NOT IN ('', 'unknown', 'env_key')"
)


@router.get("/", response_model=McpAuditResponse)
async def list_mcp_audit(
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    protocol: Optional[str] = Query(None, description="Filter by 'mcp' or 'a2a'"),
    status: Optional[str] = Query(None, description="Filter by 'ok' or 'error'"),
    _user=Depends(current_superuser),
    db: AsyncSession = Depends(get_async_session),
):
    """Return a paginated, newest-first list of MCP/A2A audit log entries."""
    bind_params: dict = {
        name: value
        for name, value in (("protocol", protocol), ("status", status))
        if value
    }
    filters = [_AUDIT_FILTERS[name] for name in bind_params]

    count_query = (
        select(text("COUNT(*)")).select_from(text("mcp_audit_log")).where(*filters)
    )
    count_result = await db.execute(count_query, bind_params)
    total = count_result.scalar() or 0

    offset = (page - 1) * page_size
    bind_params["limit"] = page_size
    bind_params["offset"] = offset

    page_query = (
        select(*[text(column) for column in _AUDIT_COLUMNS])
        .select_from(text(_AUDIT_FROM))
        .where(*filters)
        .order_by(text("a.created_at DESC"))
        .limit(bindparam("limit"))
        .offset(bindparam("offset"))
    )
    rows = await db.execute(page_query, bind_params)

    items = [
        McpAuditEntry(
            id=row.id,
            created_at=(
                row.created_at.isoformat()
                if hasattr(row.created_at, "isoformat")
                else str(row.created_at)
            ),
            protocol=row.protocol,
            tool_name=row.tool_name,
            auth_type=row.auth_type,
            user_id=row.user_id or None,
            user_email=row.user_email,
            user_display_name=row.user_display_name,
            client_ip=row.client_ip,
            duration_ms=row.duration_ms,
            status=row.status,
            error_message=row.error_message,
            output_summary=row.output_summary,
            input_params=(
                json.dumps(row.input_params)
                if isinstance(row.input_params, dict)
                else row.input_params
            ),
        )
        for row in rows.mappings()
    ]

    return McpAuditResponse(items=items, total=total, page=page, page_size=page_size)
