"""LLM usage rollup routes for admins and the signed-in user's footprint.

Aggregates ``user_activity`` rows by user or by user-group, bucketed by
day / week / month, with an optional activity-type filter and a date
range. Returns one row per (bucket, group) pair plus a totals object.

Per the agreed design:

- Anonymous activity (``user_id IS NULL``) is preserved as a synthetic
  ``(anonymous)`` row in both groupings.
- A user belonging to multiple groups contributes their tokens / cost
  to **every** group they belong to (acknowledged over-count, surfaced
  to admins as a UI note).
- Users with no group memberships fall into a synthetic ``(no group)``
  row when grouping by group.
"""

import io
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Dict, List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import Select, TextClause, select, text, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from ui.backend.auth.db import get_async_session
from ui.backend.auth.models import User
from ui.backend.auth.users import current_active_user, current_superuser
from ui.backend.services.admin_audit import record_admin_change
from ui.backend.services.group_settings import (
    personal_impact_enabled,
    user_effective_settings,
)
from ui.backend.utils.app_limits import get_rate_limits, limiter
from ui.backend.utils.excel_text import append_text_row
from ui.backend.utils.llm_footprint import (
    describe_basis,
    describe_sources,
    footprint_method,
)

logger = logging.getLogger(__name__)

router = APIRouter()
_, _RATE_LIMIT_DEFAULT, _ = get_rate_limits()


class PersonalImpactSummary(BaseModel):
    from_date: date
    to_date: date
    energy_kwh_min: float | None
    energy_kwh_max: float | None
    gwp_kgco2eq_min: float | None
    gwp_kgco2eq_max: float | None
    water_l_min: float | None
    water_l_max: float | None
    completion_tokens: int
    footprint_unestimated_tokens: int
    estimated_output_tokens: int
    coverage_label: str | None


# ---------------------------------------------------------------------------
# Whitelists — never pass user input directly into SQL identifiers
# ---------------------------------------------------------------------------

_BUCKETS = {"day", "week", "month"}
_GROUP_BYS = {"user", "user_group"}
_SORT_KEYS = {
    "bucket_start",
    "group_label",
    "request_count",
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "cost_usd",
    "energy_kwh_max",
    "gwp_kgco2eq_max",
    "water_l_max",
}
_VALID_ACTIVITY_TYPES = {
    "search",
    "heatmap",
    "chat",
    "assistant-basic",
    "assistant-deep-research",
    "brief",
    # Server-side recorded types (see ui/backend/services/usage_recorder.py).
    "highlight",
    "evaluation",
    "mcp-assistant",
    "a2a-assistant",
    "translation",
    "pipeline",
}

_DEFAULT_RANGE_DAYS = 30
_ANONYMOUS_LABEL = "(anonymous)"
_NO_GROUP_LABEL = "(no group)"
# Document ingestion has no user or group: its rows get their own line.
_PIPELINE_LABEL = "(pipeline)"
_IS_PIPELINE = "COALESCE(ua.filters->>'type', '') = 'pipeline'"


# ---------------------------------------------------------------------------
# Input validation / coercion
# ---------------------------------------------------------------------------


def _validate_bucket(bucket: str) -> str:
    if bucket not in _BUCKETS:
        raise HTTPException(
            status_code=422,
            detail=f"bucket must be one of: {sorted(_BUCKETS)}",
        )
    return bucket


def _validate_group_by(group_by: str) -> str:
    if group_by not in _GROUP_BYS:
        raise HTTPException(
            status_code=422,
            detail=f"group_by must be one of: {sorted(_GROUP_BYS)}",
        )
    return group_by


def _validate_activity_type(activity_type: Optional[str]) -> Optional[str]:
    if activity_type is None or activity_type == "":
        return None
    if activity_type not in _VALID_ACTIVITY_TYPES:
        raise HTTPException(
            status_code=422,
            detail=f"activity_type must be one of: {sorted(_VALID_ACTIVITY_TYPES)}",
        )
    return activity_type


def _resolve_date_range(
    from_date: Optional[date], to_date: Optional[date]
) -> Tuple[datetime, datetime]:
    """Default to the last ``_DEFAULT_RANGE_DAYS`` days, inclusive of today.

    Coerces to UTC-aware datetimes so the ``created_at`` comparison matches
    the timezone of the column. The ``to`` bound is exclusive (today + 1).
    """
    today = datetime.now(timezone.utc).date()
    if to_date is None:
        to_date = today
    if from_date is None:
        from_date = to_date - timedelta(days=_DEFAULT_RANGE_DAYS)
    if from_date > to_date:
        raise HTTPException(status_code=422, detail="from_date must be <= to_date")
    start_dt = datetime.combine(from_date, datetime.min.time(), tzinfo=timezone.utc)
    end_dt = datetime.combine(
        to_date + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc
    )
    return start_dt, end_dt


# ---------------------------------------------------------------------------
# SQL construction. SQLAlchemy assembles each query from fixed SQL pieces
# written in this module; every value arrives as a bound parameter.
# ---------------------------------------------------------------------------

# The rows inside the chosen date range.
_IN_RANGE = "ua.created_at >= :from_dt AND ua.created_at < :to_dt"

# Mirrors the ActivityManager frontend semantics: a row's effective type is
# ``filters.type`` if set, otherwise ``filters.mode``, otherwise the default
# ``'search'``. Plain search rows are logged with no ``type`` key at all, so a
# literal ``filters->>'type' = 'search'`` filter would return nothing; COALESCE
# matches the default-to-'search' behaviour the admin sees in the Activity tab.
_ACTIVITY_TYPE_FILTER = (
    "COALESCE(ua.filters->>'type', ua.filters->>'mode', 'search') = :activity_type"
)


def _activity_type_filters(activity_type: Optional[str]) -> List[TextClause]:
    """The activity-type condition, when a type was chosen.

    The value is bound via ``:activity_type``; the caller has already checked
    it against ``_VALID_ACTIVITY_TYPES``.
    """
    return [text(_ACTIVITY_TYPE_FILTER)] if activity_type else []


def _columns(*expressions: str) -> List[TextClause]:
    """One SELECT-list entry per fixed SQL expression."""
    return [text(expression) for expression in expressions]


# Estimated footprint columns (migration 0042). SUM leaves them NULL when no
# row in the group has an estimate, so the UI shows "—" rather than 0.
_FOOTPRINT_COLUMNS = (
    "energy_kwh_min",
    "energy_kwh_max",
    "gwp_kgco2eq_min",
    "gwp_kgco2eq_max",
    "water_l_min",
    "water_l_max",
)


def _footprint_sums(alias: str, *, include_basis: bool = True) -> List[str]:
    """SUMs of the footprint columns, plus the output tokens with no estimate.

    A row with no estimate at all (from before 0042, or whose calls were all to
    models EcoLogits doesn't cover) counts all its output tokens as
    unestimated; a row with an estimate counts only its uncovered calls'.
    """
    prefix = f"{alias}." if alias else ""
    sums = [f"SUM({prefix}{c}) AS {c}" for c in _FOOTPRINT_COLUMNS]
    sums.append(
        "COALESCE(SUM(CASE WHEN "
        f"{prefix}energy_kwh_min IS NULL THEN COALESCE({prefix}completion_tokens, 0) "
        f"ELSE COALESCE({prefix}footprint_unestimated_tokens, 0) END), 0)"
        " AS footprint_unestimated_tokens"
    )
    # Each row's {model: output tokens}, merged per model in Python.
    if include_basis:
        sums.append(
            f"jsonb_agg({prefix}footprint_basis) "
            f"FILTER (WHERE {prefix}footprint_basis IS NOT NULL) AS footprint_bases"
        )
    return sums


def _usage_sums(prefix: str) -> List[str]:
    """Request count, token totals and cost for one group of rows."""
    return [
        "COUNT(*) AS request_count",
        f"COALESCE(SUM({prefix}prompt_tokens), 0) AS prompt_tokens",
        f"COALESCE(SUM({prefix}completion_tokens), 0) AS completion_tokens",
        f"COALESCE(SUM(COALESCE({prefix}prompt_tokens, 0)"
        f" + COALESCE({prefix}completion_tokens, 0)), 0) AS total_tokens",
        f"COALESCE(SUM({prefix}cost_usd), 0) AS cost_usd",
    ]


# The per-row figures each branch of the group query passes on.
_ACTIVITY_FIGURES = (
    "ua.created_at",
    "ua.prompt_tokens",
    "ua.completion_tokens",
    "ua.cost_usd",
    *(
        f"ua.{c}"
        for c in (
            *_FOOTPRINT_COLUMNS,
            "footprint_unestimated_tokens",
            "footprint_basis",
        )
    ),
)

# Document ingestion has no user: it gets its own line, before "(anonymous)".
_PIPELINE_OR_ANONYMOUS = (
    f"CASE WHEN {_IS_PIPELINE} THEN '{_PIPELINE_LABEL}' ELSE '{_ANONYMOUS_LABEL}' END"
)
_USER_KEY = (
    f"CASE WHEN ua.user_id IS NULL AND {_IS_PIPELINE} THEN '{_PIPELINE_LABEL}'"
    f" ELSE COALESCE(u.email, '{_ANONYMOUS_LABEL}') END AS group_key"
)
_USER_LABEL = (
    f"CASE WHEN ua.user_id IS NULL AND {_IS_PIPELINE} THEN '{_PIPELINE_LABEL}'"
    " ELSE COALESCE(NULLIF(TRIM("
    "COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, '')"
    f"), ''), u.email, '{_ANONYMOUS_LABEL}') END AS group_label"
)


def _build_user_grouped_sql(bucket: str, activity_type: Optional[str]) -> Select:
    """Aggregation query for ``group_by=user``.

    ``bucket`` is bound as ``:bucket`` at execute time; it is in the signature
    so both builders take the same arguments.
    """
    return (
        select(
            *_columns(
                "date_trunc(:bucket, ua.created_at) AS bucket_start",
                _USER_KEY,
                _USER_LABEL,
                *_usage_sums("ua."),
                *_footprint_sums("ua"),
            )
        )
        .select_from(text("user_activity ua LEFT JOIN users u ON u.id = ua.user_id"))
        .where(text(_IN_RANGE), *_activity_type_filters(activity_type))
        .group_by(text("1, 2, 3"))
    )


def _members_branch(filters: List[TextClause]) -> Select:
    """Rows for each (activity, group) pair the user belongs to."""
    return (
        select(
            *_columns(
                *_ACTIVITY_FIGURES, "ug.id::text AS group_key", "ug.name AS group_label"
            )
        )
        .select_from(
            text(
                "user_activity ua"
                " JOIN user_group_members ugm ON ugm.user_id = ua.user_id"
                " JOIN user_groups ug ON ug.id = ugm.group_id"
            )
        )
        .where(text("ua.user_id IS NOT NULL"), text(_IN_RANGE), *filters)
    )


def _anonymous_branch(filters: List[TextClause]) -> Select:
    """The anonymous bucket; document ingestion gets its own line."""
    return (
        select(
            *_columns(
                *_ACTIVITY_FIGURES,
                f"{_PIPELINE_OR_ANONYMOUS} AS group_key",
                f"{_PIPELINE_OR_ANONYMOUS} AS group_label",
            )
        )
        .select_from(text("user_activity ua"))
        .where(text("ua.user_id IS NULL"), text(_IN_RANGE), *filters)
    )


def _no_group_branch(filters: List[TextClause]) -> Select:
    """Signed-in users with no group memberships."""
    return (
        select(
            *_columns(
                *_ACTIVITY_FIGURES,
                f"'{_NO_GROUP_LABEL}' AS group_key",
                f"'{_NO_GROUP_LABEL}' AS group_label",
            )
        )
        .select_from(text("user_activity ua"))
        .where(
            text("ua.user_id IS NOT NULL"),
            text(
                "NOT EXISTS (SELECT 1 FROM user_group_members ugm"
                " WHERE ugm.user_id = ua.user_id)"
            ),
            text(_IN_RANGE),
            *filters,
        )
    )


def _build_group_grouped_sql(bucket: str, activity_type: Optional[str]) -> Select:
    """Aggregation query for ``group_by=user_group``.

    A row is emitted once per (bucket, group) pair. A user belonging to
    N groups contributes their tokens to all N groups.
    """
    filters = _activity_type_filters(activity_type)
    expanded = union_all(
        _members_branch(filters),
        _anonymous_branch(filters),
        _no_group_branch(filters),
    ).cte("expanded")
    return (
        select(
            *_columns(
                "date_trunc(:bucket, created_at) AS bucket_start",
                "group_key",
                "group_label",
                *_usage_sums(""),
                *_footprint_sums(""),
            )
        )
        .select_from(expanded)
        .group_by(text("1, 2, 3"))
    )


def _build_personal_footprint_sql() -> Select:
    """One account's output tokens and footprint over a date range."""
    return (
        select(
            *_columns(
                "COALESCE(SUM(ua.completion_tokens), 0) AS completion_tokens",
                *_footprint_sums("ua", include_basis=False),
            )
        )
        .select_from(text("user_activity ua"))
        .where(text("ua.user_id = :user_id"), text(_IN_RANGE))
    )


# ---------------------------------------------------------------------------
# Row → response payload
# ---------------------------------------------------------------------------


def _row_to_dict(row: Any) -> Dict[str, Any]:
    """Convert a SQLAlchemy ``Row`` mapping into the response shape."""
    bucket_start = row.bucket_start
    if isinstance(bucket_start, datetime):
        bucket_start = bucket_start.date().isoformat()
    elif isinstance(bucket_start, date):
        bucket_start = bucket_start.isoformat()
    cost = row.cost_usd
    if isinstance(cost, Decimal):
        cost_value: Any = format(cost.quantize(Decimal("0.000001")), "f")
    else:
        cost_value = cost
    return {
        "bucket_start": bucket_start,
        "group_key": row.group_key,
        "group_label": row.group_label,
        "request_count": int(row.request_count),
        "prompt_tokens": int(row.prompt_tokens),
        "completion_tokens": int(row.completion_tokens),
        "total_tokens": int(row.total_tokens),
        "cost_usd": cost_value,
        **{c: _float_or_none(getattr(row, c)) for c in _FOOTPRINT_COLUMNS},
        "footprint_unestimated_tokens": int(row.footprint_unestimated_tokens),
        "footprint_basis": _describe_bases(_basis_tokens(row.footprint_bases or [])),
    }


def _basis_tokens(bases: List[Dict[str, Any]]) -> Dict[str, int]:
    """Sum ``{model: output tokens}`` dicts per model."""
    tokens: Dict[str, int] = {}
    for basis in bases:
        for model, count in (basis or {}).items():
            tokens[model] = tokens.get(model, 0) + int(count)
    return tokens


def _describe_bases(tokens: Dict[str, int]) -> List[Dict[str, Any]]:
    """Each estimated model's source and assumption, most tokens first."""
    return [
        {**describe_basis(model), "output_tokens": count}
        for model, count in sorted(tokens.items(), key=lambda item: -item[1])
    ]


def _float_or_none(value: Any) -> Optional[float]:
    return None if value is None else float(value)


def compute_totals(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Sum the numeric columns across already-bucketed rows."""
    totals_int = {
        "request_count": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "footprint_unestimated_tokens": 0,
    }
    cost_total = Decimal(0)
    for r in rows:
        for k in totals_int:
            totals_int[k] += int(r[k])
        if r["cost_usd"] is not None:
            cost_total += Decimal(str(r["cost_usd"]))
    return {
        **totals_int,
        "cost_usd": format(cost_total.quantize(Decimal("0.000001")), "f"),
        **{c: _sum_or_none(r[c] for r in rows) for c in _FOOTPRINT_COLUMNS},
        "footprint_basis": _describe_bases(
            _basis_tokens(
                [
                    {b["model"]: b["output_tokens"]}
                    for r in rows
                    for b in r["footprint_basis"]
                ]
            )
        ),
    }


def _sum_or_none(values: Any) -> Optional[float]:
    """Sum of the values that are set; None when none is."""
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def sort_rows(
    rows: List[Dict[str, Any]], sort_by: str, order: str
) -> List[Dict[str, Any]]:
    """Stable-sort rows in Python so the same logic powers JSON + XLSX."""
    if sort_by not in _SORT_KEYS:
        sort_by = "bucket_start"
    reverse = order != "asc"

    def key(r: Dict[str, Any]):
        v = r[sort_by]
        # Decimal-as-string costs sort lexicographically without coercion.
        if sort_by == "cost_usd" and v is not None:
            return Decimal(str(v))
        if sort_by in _FOOTPRINT_COLUMNS:
            # Rows with no estimate sort below every estimate.
            return (v is not None, v or 0.0)
        return v

    return sorted(rows, key=key, reverse=reverse)


# ---------------------------------------------------------------------------
# Query execution
# ---------------------------------------------------------------------------


async def _fetch_usage_rows(
    session: AsyncSession,
    bucket: str,
    group_by: str,
    from_dt: datetime,
    to_dt: datetime,
    activity_type: Optional[str],
) -> List[Dict[str, Any]]:
    """Run the appropriate SQL and return shaped row dicts."""
    if group_by == "user_group":
        query = _build_group_grouped_sql(bucket, activity_type)
    else:
        query = _build_user_grouped_sql(bucket, activity_type)
    params: Dict[str, Any] = {
        "bucket": bucket,
        "from_dt": from_dt,
        "to_dt": to_dt,
    }
    if activity_type:
        params["activity_type"] = activity_type
    result = await session.execute(query, params)
    return [_row_to_dict(r) for r in result.mappings()]


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


def _format_personal_impact_coverage(estimated: int, total: int) -> str | None:
    if estimated == 0:
        return None
    if estimated == total:
        return "all"

    scaled = 100 * estimated
    if scaled < total:
        return "less than 1%"
    if scaled > 99 * total:
        return "more than 99%"
    return f"about {scaled / total:.0f}%"


@router.get("/me/footprint", tags=["llm-usage"])
@limiter.limit(_RATE_LIMIT_DEFAULT)
async def personal_impact_summary(
    request: Request,
    response: Response,
    period: Literal["30-days", "year-to-date"] = "30-days",
    user: User = Depends(current_active_user),
    session: AsyncSession = Depends(get_async_session),
) -> PersonalImpactSummary:
    """Summarize stored footprint estimates for the signed-in account."""
    settings = await user_effective_settings(session, user.id)
    if not personal_impact_enabled(settings):
        raise HTTPException(
            status_code=403, detail="Personal environmental impact is off."
        )

    today = datetime.now(timezone.utc).date()
    start = (
        today - timedelta(days=_DEFAULT_RANGE_DAYS - 1)
        if period == "30-days"
        else today.replace(month=1, day=1)
    )
    from_dt, to_dt = _resolve_date_range(start, today)
    result = await session.execute(
        _build_personal_footprint_sql(),
        {"user_id": user.id, "from_dt": from_dt, "to_dt": to_dt},
    )
    response.headers["Cache-Control"] = "private, no-store"
    row = result.mappings().one()
    total = row["completion_tokens"]
    estimated = total - row["footprint_unestimated_tokens"]
    return PersonalImpactSummary(
        from_date=start,
        to_date=today,
        estimated_output_tokens=estimated,
        coverage_label=_format_personal_impact_coverage(estimated, total),
        **row,
    )


@router.get("/summary", tags=["llm-usage"])
async def llm_usage_summary(
    bucket: str = Query("week"),
    group_by: str = Query("user"),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    activity_type: Optional[str] = Query(None),
    sort_by: str = Query("bucket_start"),
    order: str = Query("desc"),
    _admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Return one row per (time-bucket, user-or-group) plus totals."""
    bucket = _validate_bucket(bucket)
    group_by = _validate_group_by(group_by)
    activity_type = _validate_activity_type(activity_type)
    from_dt, to_dt = _resolve_date_range(from_date, to_date)

    rows = await _fetch_usage_rows(
        session, bucket, group_by, from_dt, to_dt, activity_type
    )
    rows = sort_rows(rows, sort_by, order)
    totals = compute_totals(rows)

    return {
        "rows": rows,
        "totals": totals,
        # What each model's figures rest on, once per model rather than per
        # row: the screen's pop-up for a Basis badge shows it.
        "footprint_sources": [
            describe_sources(b["model"]) for b in totals["footprint_basis"]
        ],
        "footprint_method": footprint_method(),
        "bucket": bucket,
        "group_by": group_by,
        "from_date": from_dt.date().isoformat(),
        "to_date": (to_dt - timedelta(days=1)).date().isoformat(),
        "activity_type": activity_type,
    }


# Export columns for the estimated footprint, in base units, as stored.
_FOOTPRINT_HEADERS = (
    "Energy min (kWh)",
    "Energy max (kWh)",
    "Emissions min (kg CO2eq)",
    "Emissions max (kg CO2eq)",
    "Water min (L)",
    "Water max (L)",
    "Output tokens with no footprint estimate",
    "Footprint basis",
)


def _basis_text(basis: List[Dict[str, Any]]) -> str:
    """e.g. "nova-2-lite: 1200 output tokens, assumed (Amazon publishes ...)"."""
    parts = []
    for b in basis:
        how = f"assumed ({b['assumption']})" if b["assumed"] else "EcoLogits"
        sources = ", ".join(b["ecologits_models"])
        parts.append(
            f"{b['model']}: {b['output_tokens']} output tokens, {how}: {sources}"
        )
    return "; ".join(parts)


def _footprint_cells(r: Dict[str, Any]) -> List[Any]:
    return [
        *(r[c] for c in _FOOTPRINT_COLUMNS),
        r["footprint_unestimated_tokens"],
        _basis_text(r["footprint_basis"]),
    ]


@router.get("/export", tags=["llm-usage"])
async def llm_usage_export(
    request: Request,
    bucket: str = Query("week"),
    group_by: str = Query("user"),
    from_date: Optional[date] = Query(None),
    to_date: Optional[date] = Query(None),
    activity_type: Optional[str] = Query(None),
    sort_by: str = Query("bucket_start"),
    order: str = Query("desc"),
    admin: User = Depends(current_superuser),
    session: AsyncSession = Depends(get_async_session),
):
    """Same query as ``/summary`` but returns an XLSX file."""
    import openpyxl

    bucket = _validate_bucket(bucket)
    group_by = _validate_group_by(group_by)
    activity_type = _validate_activity_type(activity_type)
    from_dt, to_dt = _resolve_date_range(from_date, to_date)
    await record_admin_change(
        "llm_usage_exported",
        admin,
        request,
        bucket=bucket,
        group_by=group_by,
        from_date=from_dt,
        to_date=to_dt,
        activity_type=activity_type,
    )

    rows = await _fetch_usage_rows(
        session, bucket, group_by, from_dt, to_dt, activity_type
    )
    rows = sort_rows(rows, sort_by, order)
    totals = compute_totals(rows)

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "LLM Usage"
    append_text_row(
        ws,
        [
            f"Bucket start ({bucket})",
            "User" if group_by == "user" else "Group",
            "Requests",
            "Prompt Tokens",
            "Completion Tokens",
            "Total Tokens",
            "Cost (USD)",
            *_FOOTPRINT_HEADERS,
        ],
    )
    for r in rows:
        append_text_row(
            ws,
            [
                r["bucket_start"],
                r["group_label"],
                r["request_count"],
                r["prompt_tokens"],
                r["completion_tokens"],
                r["total_tokens"],
                float(r["cost_usd"]) if r["cost_usd"] is not None else None,
                *_footprint_cells(r),
            ],
        )
    append_text_row(
        ws,
        [
            "TOTAL",
            "",
            totals["request_count"],
            totals["prompt_tokens"],
            totals["completion_tokens"],
            totals["total_tokens"],
            float(totals["cost_usd"]),
            *_footprint_cells(totals),
        ],
    )

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    filename = f"llm_usage_{group_by}_{bucket}_{stamp}.xlsx"
    return StreamingResponse(
        buf,
        media_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
