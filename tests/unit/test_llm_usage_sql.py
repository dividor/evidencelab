"""The LLM usage queries send the same SQL as before SQLAlchemy assembled them.

The expected strings are the SQL the old f-string code produced, with comments
dropped and spacing evened out. The queries are compiled with the PostgreSQL
dialect and SQLAlchemy's ``:name`` placeholders, so the text can be compared
directly.
"""

import asyncio
import re
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.dialects import postgresql

from ui.backend.routes import llm_usage


def _text(query) -> str:
    """The compiled SQL with whitespace evened out, so layout doesn't count."""
    compiled = str(query.compile(dialect=postgresql.dialect(paramstyle="named")))
    squashed = " ".join(compiled.split())
    return re.sub(r"\s+\)", ")", re.sub(r"\(\s+", "(", squashed))


_USER_GROUPED = (
    "SELECT date_trunc(:bucket, ua.created_at) AS bucket_start, CASE WHEN ua.user_id "
    "IS NULL AND COALESCE(ua.filters->>'type', '') = 'pipeline' THEN '(pipeline)' "
    "ELSE COALESCE(u.email, '(anonymous)') END AS group_key, CASE WHEN ua.user_id IS "
    "NULL AND COALESCE(ua.filters->>'type', '') = 'pipeline' THEN '(pipeline)' ELSE "
    "COALESCE(NULLIF(TRIM(COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, "
    "'')), ''), u.email, '(anonymous)') END AS group_label, COUNT(*) AS "
    "request_count, COALESCE(SUM(ua.prompt_tokens), 0) AS prompt_tokens, "
    "COALESCE(SUM(ua.completion_tokens), 0) AS completion_tokens, "
    "COALESCE(SUM(COALESCE(ua.prompt_tokens, 0) + COALESCE(ua.completion_tokens, 0)),"
    " 0) AS total_tokens, COALESCE(SUM(ua.cost_usd), 0) AS cost_usd, "
    "SUM(ua.energy_kwh_min) AS energy_kwh_min, SUM(ua.energy_kwh_max) AS "
    "energy_kwh_max, SUM(ua.gwp_kgco2eq_min) AS gwp_kgco2eq_min, "
    "SUM(ua.gwp_kgco2eq_max) AS gwp_kgco2eq_max, SUM(ua.water_l_min) AS water_l_min, "
    "SUM(ua.water_l_max) AS water_l_max, COALESCE(SUM(CASE WHEN ua.energy_kwh_min IS "
    "NULL THEN COALESCE(ua.completion_tokens, 0) ELSE "
    "COALESCE(ua.footprint_unestimated_tokens, 0) END), 0) AS "
    "footprint_unestimated_tokens, jsonb_agg(ua.footprint_basis) FILTER (WHERE "
    "ua.footprint_basis IS NOT NULL) AS footprint_bases FROM user_activity ua LEFT "
    "JOIN users u ON u.id = ua.user_id WHERE ua.created_at >= :from_dt AND "
    "ua.created_at < :to_dt GROUP BY 1, 2, 3"
)

_USER_GROUPED_ONE_TYPE = (
    "SELECT date_trunc(:bucket, ua.created_at) AS bucket_start, CASE WHEN ua.user_id "
    "IS NULL AND COALESCE(ua.filters->>'type', '') = 'pipeline' THEN '(pipeline)' "
    "ELSE COALESCE(u.email, '(anonymous)') END AS group_key, CASE WHEN ua.user_id IS "
    "NULL AND COALESCE(ua.filters->>'type', '') = 'pipeline' THEN '(pipeline)' ELSE "
    "COALESCE(NULLIF(TRIM(COALESCE(u.first_name, '') || ' ' || COALESCE(u.last_name, "
    "'')), ''), u.email, '(anonymous)') END AS group_label, COUNT(*) AS "
    "request_count, COALESCE(SUM(ua.prompt_tokens), 0) AS prompt_tokens, "
    "COALESCE(SUM(ua.completion_tokens), 0) AS completion_tokens, "
    "COALESCE(SUM(COALESCE(ua.prompt_tokens, 0) + COALESCE(ua.completion_tokens, 0)),"
    " 0) AS total_tokens, COALESCE(SUM(ua.cost_usd), 0) AS cost_usd, "
    "SUM(ua.energy_kwh_min) AS energy_kwh_min, SUM(ua.energy_kwh_max) AS "
    "energy_kwh_max, SUM(ua.gwp_kgco2eq_min) AS gwp_kgco2eq_min, "
    "SUM(ua.gwp_kgco2eq_max) AS gwp_kgco2eq_max, SUM(ua.water_l_min) AS water_l_min, "
    "SUM(ua.water_l_max) AS water_l_max, COALESCE(SUM(CASE WHEN ua.energy_kwh_min IS "
    "NULL THEN COALESCE(ua.completion_tokens, 0) ELSE "
    "COALESCE(ua.footprint_unestimated_tokens, 0) END), 0) AS "
    "footprint_unestimated_tokens, jsonb_agg(ua.footprint_basis) FILTER (WHERE "
    "ua.footprint_basis IS NOT NULL) AS footprint_bases FROM user_activity ua LEFT "
    "JOIN users u ON u.id = ua.user_id WHERE ua.created_at >= :from_dt AND "
    "ua.created_at < :to_dt AND COALESCE(ua.filters->>'type', ua.filters->>'mode', "
    "'search') = :activity_type GROUP BY 1, 2, 3"
)

_GROUP_GROUPED = (
    "WITH expanded AS (SELECT ua.created_at, ua.prompt_tokens, ua.completion_tokens, "
    "ua.cost_usd, ua.energy_kwh_min, ua.energy_kwh_max, ua.gwp_kgco2eq_min, "
    "ua.gwp_kgco2eq_max, ua.water_l_min, ua.water_l_max, "
    "ua.footprint_unestimated_tokens, ua.footprint_basis, ug.id::text AS group_key, "
    "ug.name AS group_label FROM user_activity ua JOIN user_group_members ugm ON "
    "ugm.user_id = ua.user_id JOIN user_groups ug ON ug.id = ugm.group_id WHERE "
    "ua.user_id IS NOT NULL AND ua.created_at >= :from_dt AND ua.created_at < :to_dt "
    "UNION ALL SELECT ua.created_at, ua.prompt_tokens, ua.completion_tokens, "
    "ua.cost_usd, ua.energy_kwh_min, ua.energy_kwh_max, ua.gwp_kgco2eq_min, "
    "ua.gwp_kgco2eq_max, ua.water_l_min, ua.water_l_max, "
    "ua.footprint_unestimated_tokens, ua.footprint_basis, CASE WHEN "
    "COALESCE(ua.filters->>'type', '') = 'pipeline' THEN '(pipeline)' ELSE "
    "'(anonymous)' END AS group_key, CASE WHEN COALESCE(ua.filters->>'type', '') = "
    "'pipeline' THEN '(pipeline)' ELSE '(anonymous)' END AS group_label FROM "
    "user_activity ua WHERE ua.user_id IS NULL AND ua.created_at >= :from_dt AND "
    "ua.created_at < :to_dt UNION ALL SELECT ua.created_at, ua.prompt_tokens, "
    "ua.completion_tokens, ua.cost_usd, ua.energy_kwh_min, ua.energy_kwh_max, "
    "ua.gwp_kgco2eq_min, ua.gwp_kgco2eq_max, ua.water_l_min, ua.water_l_max, "
    "ua.footprint_unestimated_tokens, ua.footprint_basis, '(no group)' AS group_key, "
    "'(no group)' AS group_label FROM user_activity ua WHERE ua.user_id IS NOT NULL "
    "AND NOT EXISTS (SELECT 1 FROM user_group_members ugm WHERE ugm.user_id = "
    "ua.user_id) AND ua.created_at >= :from_dt AND ua.created_at < :to_dt) SELECT "
    "date_trunc(:bucket, created_at) AS bucket_start, group_key, group_label, "
    "COUNT(*) AS request_count, COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens, "
    "COALESCE(SUM(completion_tokens), 0) AS completion_tokens, "
    "COALESCE(SUM(COALESCE(prompt_tokens, 0) + COALESCE(completion_tokens, 0)), 0) AS"
    " total_tokens, COALESCE(SUM(cost_usd), 0) AS cost_usd, SUM(energy_kwh_min) AS "
    "energy_kwh_min, SUM(energy_kwh_max) AS energy_kwh_max, SUM(gwp_kgco2eq_min) AS "
    "gwp_kgco2eq_min, SUM(gwp_kgco2eq_max) AS gwp_kgco2eq_max, SUM(water_l_min) AS "
    "water_l_min, SUM(water_l_max) AS water_l_max, COALESCE(SUM(CASE WHEN "
    "energy_kwh_min IS NULL THEN COALESCE(completion_tokens, 0) ELSE "
    "COALESCE(footprint_unestimated_tokens, 0) END), 0) AS "
    "footprint_unestimated_tokens, jsonb_agg(footprint_basis) FILTER (WHERE "
    "footprint_basis IS NOT NULL) AS footprint_bases FROM expanded GROUP BY 1, 2, 3"
)

_GROUP_GROUPED_ONE_TYPE = (
    "WITH expanded AS (SELECT ua.created_at, ua.prompt_tokens, ua.completion_tokens, "
    "ua.cost_usd, ua.energy_kwh_min, ua.energy_kwh_max, ua.gwp_kgco2eq_min, "
    "ua.gwp_kgco2eq_max, ua.water_l_min, ua.water_l_max, "
    "ua.footprint_unestimated_tokens, ua.footprint_basis, ug.id::text AS group_key, "
    "ug.name AS group_label FROM user_activity ua JOIN user_group_members ugm ON "
    "ugm.user_id = ua.user_id JOIN user_groups ug ON ug.id = ugm.group_id WHERE "
    "ua.user_id IS NOT NULL AND ua.created_at >= :from_dt AND ua.created_at < :to_dt "
    "AND COALESCE(ua.filters->>'type', ua.filters->>'mode', 'search') = "
    ":activity_type UNION ALL SELECT ua.created_at, ua.prompt_tokens, "
    "ua.completion_tokens, ua.cost_usd, ua.energy_kwh_min, ua.energy_kwh_max, "
    "ua.gwp_kgco2eq_min, ua.gwp_kgco2eq_max, ua.water_l_min, ua.water_l_max, "
    "ua.footprint_unestimated_tokens, ua.footprint_basis, CASE WHEN "
    "COALESCE(ua.filters->>'type', '') = 'pipeline' THEN '(pipeline)' ELSE "
    "'(anonymous)' END AS group_key, CASE WHEN COALESCE(ua.filters->>'type', '') = "
    "'pipeline' THEN '(pipeline)' ELSE '(anonymous)' END AS group_label FROM "
    "user_activity ua WHERE ua.user_id IS NULL AND ua.created_at >= :from_dt AND "
    "ua.created_at < :to_dt AND COALESCE(ua.filters->>'type', ua.filters->>'mode', "
    "'search') = :activity_type UNION ALL SELECT ua.created_at, ua.prompt_tokens, "
    "ua.completion_tokens, ua.cost_usd, ua.energy_kwh_min, ua.energy_kwh_max, "
    "ua.gwp_kgco2eq_min, ua.gwp_kgco2eq_max, ua.water_l_min, ua.water_l_max, "
    "ua.footprint_unestimated_tokens, ua.footprint_basis, '(no group)' AS group_key, "
    "'(no group)' AS group_label FROM user_activity ua WHERE ua.user_id IS NOT NULL "
    "AND NOT EXISTS (SELECT 1 FROM user_group_members ugm WHERE ugm.user_id = "
    "ua.user_id) AND ua.created_at >= :from_dt AND ua.created_at < :to_dt AND "
    "COALESCE(ua.filters->>'type', ua.filters->>'mode', 'search') = :activity_type) "
    "SELECT date_trunc(:bucket, created_at) AS bucket_start, group_key, group_label, "
    "COUNT(*) AS request_count, COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens, "
    "COALESCE(SUM(completion_tokens), 0) AS completion_tokens, "
    "COALESCE(SUM(COALESCE(prompt_tokens, 0) + COALESCE(completion_tokens, 0)), 0) AS"
    " total_tokens, COALESCE(SUM(cost_usd), 0) AS cost_usd, SUM(energy_kwh_min) AS "
    "energy_kwh_min, SUM(energy_kwh_max) AS energy_kwh_max, SUM(gwp_kgco2eq_min) AS "
    "gwp_kgco2eq_min, SUM(gwp_kgco2eq_max) AS gwp_kgco2eq_max, SUM(water_l_min) AS "
    "water_l_min, SUM(water_l_max) AS water_l_max, COALESCE(SUM(CASE WHEN "
    "energy_kwh_min IS NULL THEN COALESCE(completion_tokens, 0) ELSE "
    "COALESCE(footprint_unestimated_tokens, 0) END), 0) AS "
    "footprint_unestimated_tokens, jsonb_agg(footprint_basis) FILTER (WHERE "
    "footprint_basis IS NOT NULL) AS footprint_bases FROM expanded GROUP BY 1, 2, 3"
)

_PERSONAL_FOOTPRINT = (
    "SELECT COALESCE(SUM(ua.completion_tokens), 0) AS completion_tokens, "
    "SUM(ua.energy_kwh_min) AS energy_kwh_min, SUM(ua.energy_kwh_max) AS "
    "energy_kwh_max, SUM(ua.gwp_kgco2eq_min) AS gwp_kgco2eq_min, "
    "SUM(ua.gwp_kgco2eq_max) AS gwp_kgco2eq_max, SUM(ua.water_l_min) AS water_l_min, "
    "SUM(ua.water_l_max) AS water_l_max, COALESCE(SUM(CASE WHEN ua.energy_kwh_min IS "
    "NULL THEN COALESCE(ua.completion_tokens, 0) ELSE "
    "COALESCE(ua.footprint_unestimated_tokens, 0) END), 0) AS "
    "footprint_unestimated_tokens FROM user_activity ua WHERE ua.user_id = :user_id "
    "AND ua.created_at >= :from_dt AND ua.created_at < :to_dt"
)


@pytest.mark.unit
class TestLlmUsageSql:
    @pytest.mark.parametrize(
        ("activity_type", "expected"),
        [(None, _USER_GROUPED), ("search", _USER_GROUPED_ONE_TYPE)],
    )
    def test_user_grouped_sql_when_built_then_unchanged(self, activity_type, expected):
        query = llm_usage._build_user_grouped_sql("week", activity_type)

        assert _text(query) == expected

    @pytest.mark.parametrize(
        ("activity_type", "expected"),
        [(None, _GROUP_GROUPED), ("search", _GROUP_GROUPED_ONE_TYPE)],
    )
    def test_group_grouped_sql_when_built_then_unchanged(self, activity_type, expected):
        query = llm_usage._build_group_grouped_sql("week", activity_type)

        assert _text(query) == expected

    def test_personal_footprint_sql_when_built_then_unchanged(self):
        assert _text(llm_usage._build_personal_footprint_sql()) == _PERSONAL_FOOTPRINT

    @pytest.mark.parametrize(
        ("group_by", "activity_type", "expected"),
        [
            ("user", None, _USER_GROUPED),
            ("user_group", "search", _GROUP_GROUPED_ONE_TYPE),
        ],
    )
    def test_fetch_usage_rows_when_run_then_sends_query_and_values(
        self, group_by, activity_type, expected
    ):
        session = MagicMock()
        result = MagicMock()
        result.mappings.return_value = []
        session.execute = AsyncMock(return_value=result)
        from_dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
        to_dt = datetime(2026, 2, 1, tzinfo=timezone.utc)

        rows = asyncio.run(
            llm_usage._fetch_usage_rows(
                session, "month", group_by, from_dt, to_dt, activity_type
            )
        )

        assert rows == []
        query, params = session.execute.call_args.args
        assert _text(query) == expected
        expected_params = {"bucket": "month", "from_dt": from_dt, "to_dt": to_dt}
        if activity_type:
            expected_params["activity_type"] = activity_type
        assert params == expected_params
