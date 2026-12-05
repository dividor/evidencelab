"""Run engine for the admin evaluation harness.

Invokes the REAL search / AI-summary code paths for each test case, captures
the full raw output + latency, evaluates the case's assertions, and persists a
``test_results`` row. A failing/erroring case never aborts the run (it is
recorded as ``error`` with a message). On completion the engine aggregates and
persists ``summary_stats``.

The pure-ish, unit-testable pieces (``evaluate_case``, ``compute_summary_stats``)
take an injected ``runner``/``judge_fn_factory`` so they can be exercised with
fakes; ``run_experiment`` does the live wiring + DB orchestration. Experiments
run as a background task (the route returns immediately; the UI polls status).
"""

import json
import logging
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from sqlalchemy import func, select, update

from ui.backend.auth.db import async_session_factory
from ui.backend.auth.testing_models import (
    CAPABILITY_AI_SUMMARY,
    CAPABILITY_BRIEF,
    CAPABILITY_SEARCH,
    EXPERIMENT_COMPLETED,
    EXPERIMENT_DRAFT,
    EXPERIMENT_FAILED,
    EXPERIMENT_PENDING,
    EXPERIMENT_RUNNING,
    RESULT_ERROR,
    RESULT_FAIL,
    RESULT_PASS,
    TestCase,
    TestDataset,
    TestExperiment,
    TestResult,
    TestRun,
)
from ui.backend.services.brief_grading_errors import (
    brief_grading_error,
    section_outcome,
)
from ui.backend.services.brief_missing_section import missing_brief_result
from ui.backend.services.brief_template_evaluation import (
    TemplateSection,
    TemplateSelectionError,
    grade_template_checks,
    template_plan,
)
from ui.backend.services.citations import render_reference_lines
from ui.backend.services.evaluation_metrics import compute_summary_stats
from ui.backend.services.evaluation_metrics import progress_stats as _progress_stats
from ui.backend.services.job_liveness import write_while
from ui.backend.services.judge_reply import judge_max_tokens, leading_json
from ui.backend.services.llm_choice import CITATION_CHECK, JUDGE, group_choice
from ui.backend.services.result_shape import ResultShape
from ui.backend.services.search_defaults import (
    SYSTEM_SEARCH_DEFAULTS,
    default_section_types,
)
from ui.backend.services.search_models import search_warnings
from ui.backend.services.test_evaluators import evaluate_assertions
from ui.backend.utils.filter_helpers import resolve_doc_level_filters

logger = logging.getLogger(__name__)

CaseRunner = Callable[[Dict[str, Any]], Awaitable[Dict[str, Any]]]
JudgeFactory = Callable[
    [Dict[str, Any], List[Dict[str, Any]]], Awaitable[Callable[[str, str], float]]
]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------
# Live capability invocation
# ---------------------------------------------------------------------------


def _result_to_dict(r: Any) -> Dict[str, Any]:
    if hasattr(r, "model_dump"):
        return r.model_dump()
    if hasattr(r, "dict"):
        return r.dict()
    return r if isinstance(r, dict) else dict(r)


def _json_safe(obj: Any) -> Any:
    """Coerce an object graph to JSON-serialisable form (datetimes -> str, etc.)
    so it can be stored in a JSONB column."""
    return json.loads(json.dumps(obj, default=str))


# Per-result fields worth keeping for display/assertions; the rest (and the bulk
# of the payload) is dropped so stored ``actual_output`` stays small.
_RESULT_TEXT_LIMIT = 2000
_RESULT_KEEP = {
    "id",
    "chunk_id",
    "doc_id",
    "score",
    "title",
    "organization",
    "map_title",
    "map_organization",
    "country",
    "published_year",
    "document_type",
    "section_type",
    "url",
    "date",
    "published_date",
    "language",
}


def _compact_result(r: Any) -> Any:
    if not isinstance(r, dict):
        return r
    compact: Dict[str, Any] = {}
    for key, value in r.items():
        if key == "text" and isinstance(value, str):
            compact["text"] = value[:_RESULT_TEXT_LIMIT]
        elif key in _RESULT_KEEP:
            compact[key] = value
    return compact


def _storable_output(output: Any) -> Any:
    """Build a compact, JSON-safe copy of a case's raw output for persistence.

    Assertions have already run against the FULL output; this only shrinks what
    is stored (trimming per-result text and dropping bulky fields) and makes it
    JSON-serialisable.
    """
    if not isinstance(output, dict):
        return _json_safe(output)
    out = dict(output)
    for key in ("search_results", "results"):
        if isinstance(out.get(key), list):
            out[key] = [_compact_result(r) for r in out[key]]
    return _json_safe(out)


async def _run_search(
    case_input: Dict[str, Any], config: Dict[str, Any], db, pg, source: str
):
    """Run search through the same retrieval pipeline as the UI ``/search`` route
    (same retrieval, result building, field-boost/dedup post-processing), so an
    experiment reproduces what a user sees in the app.

    Document-level filters (``doc_titles``, ``region``, ``language`` and the
    data source's ``src_*`` fields) are resolved to ``doc_id`` filters here (via
    :func:`resolve_doc_level_filters`) because the harness calls the chunk
    search directly and so bypasses the route handler's own resolvers.

    Parameters default to the search UI's system defaults
    (:data:`SYSTEM_SEARCH_DEFAULTS`, what a user starts from before their group
    settings apply); the experiment ``config`` (model combo + "run as group"
    overlay) overrides them, and a case's own ``params`` override both.

    Degradation notes raised during retrieval (e.g. the reranker fell back to
    the unranked order) are returned under ``warnings`` so the case is still
    judged but the result shows why it may differ from the app.
    """
    from ui.backend.routes.search import (
        _apply_post_retrieval_boosts,
        _fetch_and_build_results,
        _parse_section_types,
        _run_search_chunks,
    )

    params = _effective_params(config, case_input)
    query = case_input.get("query", "")
    limit = int(params.get("limit", 50))
    min_chunk_size = int(params.get("min_chunk_size", 0))
    wide_search = bool(params.get("wide_search", False))
    wide_group_size = int(params.get("wide_group_size", 5))
    wide_limit = int(params.get("wide_limit", 20))
    filters = case_input.get("filters") or None
    if filters:
        filters = resolve_doc_level_filters(filters, pg, source)
    warnings: List[str] = []
    token = search_warnings.set(warnings)
    try:
        raw = await _run_search_chunks(
            query,
            limit=limit,
            dense_weight=params.get("dense_weight"),
            db=db,
            filters=filters,
            rerank=bool(params.get("rerank", False)),
            recency_boost=bool(params.get("recency_boost", False)),
            recency_weight=float(params.get("recency_weight", 0.15)),
            recency_scale_days=int(params.get("recency_scale_days", 365)),
            section_types=_parse_section_types(params.get("section_types")),
            keyword_boost_short_queries=bool(
                params.get("keyword_boost_short_queries", True)
            ),
            min_chunk_size=min_chunk_size,
            dense_model=params.get("embedding_model") or params.get("dense_model"),
            rerank_model=params.get("rerank_model"),
            max_rerank_candidates=int(params.get("max_rerank_candidates") or 0),
            wide_search=wide_search,
            wide_group_size=wide_group_size,
            wide_limit=wide_limit,
        )
    finally:
        search_warnings.reset(token)
    effective_limit = wide_limit * wide_group_size if wide_search else limit
    built = _fetch_and_build_results(
        pg, raw, source, effective_limit, min_chunk_size, ResultShape.for_source(source)
    )
    if not built:
        return _search_output(query, [], warnings)
    boosted = _apply_post_retrieval_boosts(
        built,
        query,
        bool(params.get("field_boost", True)),
        params.get("field_boost_fields"),
        bool(params.get("auto_min_score", False)),
        bool(params.get("deduplicate", True)),
        db,
        source,
    )
    results = [_result_to_dict(r) for r in boosted]
    return _search_output(query, results, warnings)


def _effective_params(
    config: Optional[Dict[str, Any]], case_input: Dict[str, Any]
) -> Dict[str, Any]:
    """Layer the run settings the way the search UI does: system defaults, then
    the experiment config (model combo + group overlay), then the case's own
    ``params``. A ``None`` in a higher layer never overrides a default."""
    params: Dict[str, Any] = dict(SYSTEM_SEARCH_DEFAULTS)
    params["section_types"] = default_section_types()
    for layer in (config or {}, case_input.get("params") or {}):
        params.update({k: v for k, v in layer.items() if v is not None})
    return params


def _search_output(
    query: str, results: List[Dict[str, Any]], warnings: List[str]
) -> Dict[str, Any]:
    out: Dict[str, Any] = {"query": query, "results": results, "count": len(results)}
    if warnings:
        out["warnings"] = list(warnings)
    return out


def _combo_summary_model(combo: Any) -> Optional[str]:
    sm = combo.get("summarization_model") if isinstance(combo, dict) else None
    if isinstance(sm, dict) and sm.get("model"):
        return sm["model"]
    return None


def _combo_judge_model(combo: Any) -> Optional[str]:
    jm = combo.get("judge_model") if isinstance(combo, dict) else None
    if isinstance(jm, dict) and jm.get("model"):
        return jm["model"]
    return None


def _default_summary_model() -> Optional[str]:
    """Pick a sensible default summary model from the app's configured combos.

    Mirrors how the UI resolves a model: prefer the default ui_model_combo's
    summarization model, then any combo's, then the first supported LLM.
    """
    try:
        from pipeline.db.config import (
            SUPPORTED_LLMS,
            UI_MODEL_COMBOS,
            get_default_model_combo,
        )
    except Exception:
        logger.exception("Failed to import config for default summary model")
        return None
    default = _combo_summary_model(UI_MODEL_COMBOS.get(get_default_model_combo()))
    if default:
        return default
    for combo in UI_MODEL_COMBOS.values():
        model = _combo_summary_model(combo)
        if model:
            return model
    return next(iter(SUPPORTED_LLMS), None)


def _summary_max_results(cfg: Dict[str, Any], result_count: int) -> int:
    """How many results the summary is built from: the configured cap, or every
    result when the group has switched the cap off (summary_limit_results=False)."""
    if cfg.get("summary_limit_results") is False:
        return result_count
    return int(cfg.get("max_results", 20))


async def _run_summary(
    case_input: Dict[str, Any], config: Dict[str, Any], db, pg, source: str
):
    from ui.backend.services.llm_service import generate_ai_summary_with_usage

    search_out = await _run_search(case_input, config, db, pg, source)
    cfg = _effective_params(config, case_input)
    model_key = cfg.get("summary_model") or _default_summary_model()
    raw_summary, usage = await generate_ai_summary_with_usage(
        query=case_input.get("query", ""),
        results=search_out["results"],
        max_results=_summary_max_results(cfg, len(search_out["results"])),
        model_key=model_key,
        temperature=cfg.get("temperature"),
        max_tokens=cfg.get("max_tokens"),
        system_prompt_override=cfg.get("summary_prompt"),
    )
    # Resolve the inline [N] citation markers to their documents, exactly as the
    # UI does, so the evaluated summary carries titles/links and assertions can
    # test references. The full summary (raw text + References) is what is judged.
    references = _build_references(raw_summary, search_out["results"])
    full_summary = raw_summary + _references_text(references)
    out = {
        "query": case_input.get("query", ""),
        "summary": full_summary,
        "raw_summary": raw_summary,
        "references": references,
        "usage": usage,
        "search_results": search_out["results"],
    }
    if search_out.get("warnings"):
        out["warnings"] = search_out["warnings"]
    return out


# Inline citation markers in the summary, e.g. "[3]" or "[3, 4]".
_CITATION_RE = re.compile(r"\[(\d+(?:,\s*\d+)*)\]")


def _build_references(
    summary: str, results: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Map cited [N] markers to the Nth search result (the UI's citation model)."""
    cited: List[int] = []
    seen = set()
    for match in _CITATION_RE.finditer(summary or ""):
        for part in match.group(1).split(","):
            try:
                num = int(part.strip())
            except ValueError:
                continue
            if num not in seen:
                seen.add(num)
                cited.append(num)
    references: List[Dict[str, Any]] = []
    for num in sorted(cited):
        idx = num - 1
        if not (0 <= idx < len(results)):
            continue
        r = results[idx] if isinstance(results[idx], dict) else {}
        references.append(
            {
                "number": num,
                "title": r.get("title") or r.get("map_title"),
                "organization": r.get("organization") or r.get("map_organization"),
                "year": r.get("year") or r.get("published_year"),
                "country": r.get("country"),
                "doc_id": r.get("doc_id"),
                "url": r.get("url") or r.get("link"),
                # Page of the cited chunk, carried through so the rendered
                # References can show ``p.<page>`` exactly as the search UI does.
                "page_num": r.get("page_num"),
            }
        )
    return references


def _references_text(references: List[Dict[str, Any]]) -> str:
    """Render references as an appended section, grouped by document with each
    citation's page number — the same shape the search UI shows (see
    :mod:`ui.backend.services.citations`)."""
    lines = render_reference_lines(references)
    if not lines:
        return ""
    return "\n".join(["", "", "## References", *lines])


def _resolve_combo(name: Optional[str]) -> Dict[str, Optional[str]]:
    """Resolve a ui_model_combo (e.g. 'Google Vertex') to its embedding /
    summarization / reranker models — the same mapping the search UI uses."""
    if not name:
        return {}
    try:
        from pipeline.db.config import UI_MODEL_COMBOS
    except Exception:
        logger.exception("Failed to import UI_MODEL_COMBOS")
        return {}
    combo = UI_MODEL_COMBOS.get(name) or {}
    sm = combo.get("summarization_model")
    sm = sm if isinstance(sm, dict) else {}
    return {
        "embedding_model": combo.get("embedding_model"),
        "summary_model": _combo_summary_model(combo),
        # The model that judges llm_judge assertions; unset, the summary model.
        "judge_model": _combo_judge_model(combo),
        "rerank_model": combo.get("reranker_model"),
        # The UI caps the candidates it sends to the reranker per combo.
        "max_rerank_candidates": combo.get("rerank_model_page_size"),
        # Use the combo's summary token budget so the summary is generated in
        # full (not cut off by a small default max_tokens). The combo's
        # temperature is deliberately not used: the UI always sends its own
        # summary temperature (system default 0, or the group's), so the
        # harness takes that from SYSTEM_SEARCH_DEFAULTS / the group overlay.
        "max_tokens": sm.get("max_tokens"),
    }


# Group search_settings (camelCase) -> run-config keys consumed by _run_search.
# Mirrors the frontend useGroupDefaults param mapping so "run as group" matches
# what that group's members see in the search UI.
_GROUP_SETTING_MAP = {
    "denseWeight": "dense_weight",
    "rerank": "rerank",
    "recencyBoost": "recency_boost",
    "recencyWeight": "recency_weight",
    "recencyScaleDays": "recency_scale_days",
    "keywordBoostShortQueries": "keyword_boost_short_queries",
    "minChunkSize": "min_chunk_size",
    "autoMinScore": "auto_min_score",
    "deduplicate": "deduplicate",
    "fieldBoost": "field_boost",
    "wideSearch": "wide_search",
    "wideGroupSize": "wide_group_size",
    "wideLimit": "wide_limit",
    "summaryLimitResults": "summary_limit_results",
    "summaryMaxResults": "max_results",
    "summaryTemperature": "temperature",
}

# Group Settings > LLMs: the group's models override the model combo's. Kept
# apart from _GROUP_SETTING_MAP, whose keys are search settings with a UI default.
_GROUP_MODEL_MAP = {
    "embeddingModel": "embedding_model",
    "summaryModel": "summary_model",
    "judgeModel": "judge_model",
}


def _group_settings_to_config(settings: Any) -> Dict[str, Any]:
    """Translate a group's ``search_settings`` blob into run-config keys."""
    out: Dict[str, Any] = {}
    if not isinstance(settings, dict):
        return out
    for camel, snake in {**_GROUP_SETTING_MAP, **_GROUP_MODEL_MAP}.items():
        if settings.get(camel) is not None:
            out[snake] = settings[camel]
    sections = settings.get("sectionTypes")
    if isinstance(sections, list) and sections:
        out["section_types"] = ",".join(str(s) for s in sections)
    elif isinstance(sections, str) and sections:
        out["section_types"] = sections
    boost = settings.get("fieldBoostFields")
    if isinstance(boost, dict) and boost:
        out["field_boost_fields"] = ",".join(f"{k}:{v}" for k, v in boost.items())
    elif isinstance(boost, str) and boost:
        out["field_boost_fields"] = boost
    return out


async def _apply_group(session, config: Dict[str, Any]) -> Dict[str, Any]:
    """If ``group_id`` is set, overlay that group's search settings + summary
    prompt so the run reproduces that group's configured behaviour."""
    group_id = config.get("group_id")
    if not group_id:
        return config
    try:
        from ui.backend.auth.models import UserGroup

        group = await session.get(UserGroup, uuid.UUID(str(group_id)))
    except Exception:
        logger.exception("Failed to resolve group %s", group_id)
        return config
    if group is None:
        return config
    config.update(_group_settings_to_config(group.search_settings))
    if config.get("capability") == CAPABILITY_BRIEF:
        settings = group.search_settings or {}
        for field, key in {
            "briefTargetWords": "brief_target_words",
            "briefModel": "brief_model",
            "briefCitationCheck": "brief_citation_check",
            "briefSectionPrompt": "brief_prompt",
            "citationCheckModel": "citation_model",
            "briefRules": "brief_rules",
        }.items():
            if settings.get(field) is not None:
                config[key] = settings[field]
    config["group_name"] = group.name
    if group.summary_prompt:
        config["summary_prompt"] = group.summary_prompt
    return config


async def _apply_judge_choice(
    session, config: Dict[str, Any], user_id: Any
) -> Optional[str]:
    """Without "run as group", the judge that the triggering admin's groups
    choose (Group Settings > LLMs) overrides config.json's. Returns why the run
    can't go ahead (a choice config.json no longer lists), else None."""
    if config.get("group_id") or user_id is None:
        return None
    from fastapi import HTTPException

    from ui.backend.services.group_settings import user_groups

    try:
        groups = await user_groups(session, user_id)
        choice = group_choice(groups, JUDGE)
        if config.get("capability") == CAPABILITY_BRIEF and config.get(
            "brief_citation_check"
        ):
            checker = group_choice(groups, CITATION_CHECK)
            if checker:
                config["citation_model"] = checker
    except HTTPException as exc:
        return str(exc.detail)
    if choice:
        config["judge_model"] = choice
    return None


def _unlisted_model_problem(config: Dict[str, Any]) -> Optional[str]:
    """Why the run can't go ahead, if its summary or judge model (from the
    experiment, its model combo or a group's choice) isn't in config.json."""
    from utils.llm_factory import supported_llm_key

    jobs = [("summary_model", "summary"), ("judge_model", "judge")]
    if config.get("capability") == CAPABILITY_BRIEF:
        jobs.append(("brief_model", "Brief"))
        if config.get("brief_citation_check"):
            jobs.append(("citation_model", "citation checker"))
    for key, role in jobs:
        name = config.get(key)
        if name and supported_llm_key(str(name)) is None:
            return (
                f"The {role} model '{name}' is not in config.json's supported_llms. "
                "Choose another in Group Settings > LLMs, or in the experiment."
            )
    return None


def run_config_snapshot(config: Dict[str, Any]) -> Dict[str, Any]:
    """The configuration a run actually executes with, flattened for storage on
    ``test_runs.config``: the chosen combo + group, the resolved models, and
    every search/summary setting after the UI system defaults, the combo and
    the group overlay have been applied (the same layering as ``_run_search``).
    Stored per run so runs remain comparable once the experiment, the group or
    the combos change."""
    snapshot = _effective_params(config, {})
    snapshot["summary_model"] = (
        snapshot.get("summary_model") or _default_summary_model()
    )
    snapshot["judge_model"] = snapshot.get("judge_model") or snapshot["summary_model"]
    if snapshot.get("capability") == CAPABILITY_BRIEF and not snapshot.get(
        "citation_model"
    ):
        snapshot["citation_model"] = snapshot["judge_model"]
    return _json_safe(snapshot)


def effective_config(config: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Merge a chosen model combo into the run config so the harness uses the
    same embedding/summary/reranker models as the UI. Explicit config values
    take precedence over the combo's defaults."""
    cfg = dict(config or {})
    combo = _resolve_combo(cfg.get("model_combo"))
    for key in (
        "embedding_model",
        "summary_model",
        "judge_model",
        "rerank_model",
        "max_rerank_candidates",
        "max_tokens",
    ):
        if cfg.get(key) is None and combo.get(key) is not None:
            cfg[key] = combo[key]
    return cfg


def build_case_runner(
    capability: str, config: Dict[str, Any], data_source: str
) -> CaseRunner:
    """Build a live per-case runner. Validates ``data_source`` (raises ValueError)."""
    from ui.backend.utils.app_state import get_db_for_source, get_pg_for_source

    db = get_db_for_source(data_source)
    pg = get_pg_for_source(data_source)
    if capability == CAPABILITY_SEARCH:
        return lambda case_input: _run_search(case_input, config, db, pg, data_source)
    if capability == CAPABILITY_AI_SUMMARY:
        return lambda case_input: _run_summary(case_input, config, db, pg, data_source)
    if capability == CAPABILITY_BRIEF:
        from ui.backend.services.brief_experiment import run_brief_case

        return lambda case_input: run_brief_case(case_input, config, data_source)
    raise ValueError(f"Unknown capability: {capability!r}")


# ---------------------------------------------------------------------------
# LLM judge (always on — an ``llm_judge`` assertion is enough to enable it)
# ---------------------------------------------------------------------------


def _parse_score(text: str) -> float:
    match = re.search(r"\d+(?:\.\d+)?", text or "")
    if not match:
        return 0.0
    return max(0.0, min(1.0, float(match.group(0))))


def _parse_judgement(text: str) -> Tuple[float, str]:
    """Parse a judge reply into ``(score in [0, 1], reason)``.

    Prefers a JSON object ``{"score": .., "reason": ..}``; falls back to the
    first number for the score and the raw text as the reason.
    """
    raw = text or ""
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        try:
            data = json.loads(match.group(0))
            score = max(0.0, min(1.0, float(data.get("score"))))
            return score, str(data.get("reason", "")).strip()
        except (ValueError, TypeError):
            pass
    return _parse_score(raw), raw.strip()


_JUDGE_SYSTEM_PROMPT = (
    "You are a meticulous, strict evaluator. The prompt has four clearly "
    "delimited sections: the RUBRIC, the AI SUMMARY, the REFERENCES, and the "
    "SEARCH RESULTS.\n"
    "- You judge ONLY the AI SUMMARY against the RUBRIC, literally and precisely "
    "— do not invent extra criteria.\n"
    "- The REFERENCES (documents resolved from the summary's [N] citations) and "
    "the SEARCH RESULTS (source passages the summary was generated from) are "
    "CONTEXT ONLY — they are NOT part of the summary. Use them only to check "
    "grounding (whether the summary's claims/citations are supported).\n"
    'Respond with ONLY a JSON object {"score": <number 0.0-1.0>, '
    '"reason": "<one or two sentence justification that refers to the rubric>"}.'
)

# How much of each source to include as grounding context for the judge.
_JUDGE_CONTEXT_MAX_RESULTS = 20
_JUDGE_CONTEXT_TEXT_LIMIT = 1200


def _format_judge_references(references: List[Dict[str, Any]]) -> str:
    """Grouped, page-numbered citation list for the judge (no markdown header) —
    the same rendering the search UI and the stored summary use (see
    :mod:`ui.backend.services.citations`)."""
    lines = render_reference_lines(references)
    if not lines:
        return "(no citations resolved in the summary)"
    return "\n".join(lines)


def _format_judge_context(output: Dict[str, Any]) -> str:
    """Render the search results the summary was built from, numbered to match
    the inline [N] citations, so the judge can assess grounding."""
    results = output.get("search_results") or output.get("results") or []
    blocks = []
    for i, r in enumerate(results[:_JUDGE_CONTEXT_MAX_RESULTS], start=1):
        if not isinstance(r, dict):
            continue
        title = r.get("title") or r.get("map_title") or r.get("doc_id") or "Untitled"
        org = r.get("organization") or r.get("map_organization") or ""
        meta = f" ({org})" if org else ""
        text = str(r.get("text") or "")[:_JUDGE_CONTEXT_TEXT_LIMIT]
        blocks.append(f"[{i}] {title}{meta}\n{text}".strip())
    return "\n\n".join(blocks) if blocks else "(no search results)"


async def _judge_call(
    prompt: str,
    model_key: Optional[str],
    system: str = _JUDGE_SYSTEM_PROMPT,
) -> Tuple[str, Dict[str, Any]]:
    """Raw LLM completion for judging — deliberately NOT routed through the
    AI-summary templates (which would reframe the rubric as a search query).

    Returns ``(reply_text, usage)``: the reply's JSON object (see
    ``judge_reply.leading_json``) and the token-usage payload from
    ``summarize_usage_metadata``, so judge calls are cost-tracked. The answer
    may use up to ``judge_max_tokens()`` tokens.
    """
    from langchain_core.callbacks import UsageMetadataCallbackHandler
    from langchain_core.messages import HumanMessage, SystemMessage

    from ui.backend.services.llm_service import (
        _strip_code_fences,
        summarize_usage_metadata,
    )
    from utils.llm_factory import get_llm, message_text

    llm = get_llm(model=model_key, temperature=0.0, max_tokens=judge_max_tokens())
    usage_handler = UsageMetadataCallbackHandler()
    response = await llm.ainvoke(
        [
            SystemMessage(content=system),
            HumanMessage(content=prompt),
        ],
        config={"callbacks": [usage_handler]},
    )
    reply = leading_json(_strip_code_fences(message_text(response).strip()))
    return reply, summarize_usage_metadata(usage_handler, model_key)


def make_judge_factory(config: Dict[str, Any]) -> JudgeFactory:
    """Return an async judge factory that scores ``llm_judge`` assertions.

    Always enabled: adding an ``llm_judge`` assertion is sufficient (no separate
    config flag). Each distinct rubric is judged once per case via a raw LLM
    call, asking for both a score and a short reason.
    """
    cfg = config or {}
    model_key = (
        cfg.get("judge_model") or cfg.get("summary_model") or _default_summary_model()
    )

    async def factory(output, expectations):
        if output.get("capability") == CAPABILITY_BRIEF:
            from ui.backend.services.brief_experiment import judge_brief

            return await judge_brief(output, expectations, model_key)
        # Judge the raw AI summary; references + search results are context only.
        summary = str(output.get("raw_summary") or output.get("summary") or "")
        refs_text = _format_judge_references(output.get("references") or [])
        context = _format_judge_context(output)
        verdicts: Dict[str, Tuple[float, str, str]] = {}
        for assertion in expectations:
            if assertion.get("type") != "llm_judge":
                continue
            rubric = str(assertion.get("rubric", ""))
            if rubric in verdicts:
                continue
            user_prompt = (
                "Judge the AI SUMMARY below against the RUBRIC. The REFERENCES "
                "and SEARCH RESULTS are context only (NOT part of the summary).\n\n"
                "================== RUBRIC ==================\n"
                f"{rubric}\n\n"
                "============ AI SUMMARY (judge THIS) ============\n"
                f"{summary}\n\n"
                "==== REFERENCES (cited docs — NOT part of the summary) ====\n"
                f"{refs_text}\n\n"
                "== SEARCH RESULTS (sources for grounding — NOT the summary) ==\n"
                f"{context}\n\n"
                'Respond with ONLY the JSON object {"score": <0.0-1.0>, '
                '"reason": "..."}.'
            )
            full_prompt = f"SYSTEM:\n{_JUDGE_SYSTEM_PROMPT}\n\nUSER:\n{user_prompt}"
            logger.info("[LLM judge] model=%s rubric=%r", model_key, rubric[:300])
            judged, judge_usage = await _judge_call(user_prompt, model_key)
            logger.info("[LLM judge] response=%r", judged[:400])
            if judge_usage and isinstance(output, dict):
                # Stash judge usage on the case output so it is persisted in
                # actual_output and rolled into the case's token totals.
                output.setdefault("judge_usage", []).append(judge_usage)
            score, reason = _parse_judgement(judged)
            verdicts[rubric] = (score, reason, full_prompt)
        return lambda _text, rubric: verdicts.get(str(rubric), (0.0, "", ""))

    return factory


# ---------------------------------------------------------------------------
# Per-case evaluation (testable with an injected runner/judge factory)
# ---------------------------------------------------------------------------


_NO_CASE_USAGE = {"prompt_tokens": None, "completion_tokens": None, "cost_usd": None}


def _case_usage_totals(output: Any) -> Dict[str, Any]:
    """Combine a case's summary + judge usage into per-case token/cost totals.

    Cost is summed per LLM call from each call's own model rate (summary and
    judge models can differ), so mixed-model cases stay accurate. All values
    are None when the case made no LLM calls (e.g. search-only experiments).

    Monitoring only: a malformed usage payload must never fail a case that
    ran successfully, so unexpected errors are logged and yield None totals.
    """
    from ui.backend.utils.llm_costs import compute_cost

    try:
        entries: List[Dict[str, Any]] = []
        if isinstance(output, dict):
            if isinstance(output.get("usage"), dict):
                entries.extend(output["usage"].get("model_usage") or [output["usage"]])
            entries.extend(
                e for e in output.get("judge_usage") or [] if isinstance(e, dict)
            )
        prompt = sum(int(e.get("prompt_tokens") or 0) for e in entries)
        completion = sum(int(e.get("completion_tokens") or 0) for e in entries)
        costs = []
        for e in entries:
            cost = compute_cost(
                e.get("llm_model"), e.get("prompt_tokens"), e.get("completion_tokens")
            )
            if cost is not None:
                costs.append(cost)
        return {
            "prompt_tokens": prompt or None,
            "completion_tokens": completion or None,
            "cost_usd": sum(costs) if costs else None,
        }
    except Exception:
        logger.warning("Failed to total case LLM usage", exc_info=True)
        return dict(_NO_CASE_USAGE)


async def evaluate_case(
    case_input: Any,
    expectations: List[Dict[str, Any]],
    runner: CaseRunner,
    judge_factory: Optional[JudgeFactory] = None,
) -> Dict[str, Any]:
    """Run one case and evaluate its assertions. Errors are isolated, not raised."""
    started = time.time()
    output = None
    try:
        output = await runner(case_input)
        if output.get("capability") == CAPABILITY_BRIEF and (
            not output.get("written") or not (output.get("summary") or "").strip()
        ):
            return missing_brief_result(
                output, expectations, started, _case_usage_totals(output)
            )
        latency_ms = int((time.time() - started) * 1000)
        if isinstance(case_input, TemplateSection):
            assertion_results = await grade_template_checks(
                output, expectations, judge_factory
            )
            passed = all(r.get("passed") for r in assertion_results)
            # A check the system could not grade has no score of its own.
            score = min(
                (r.get("score", 0.0) for r in assertion_results if not r.get("error")),
                default=1.0,
            )
        else:
            judge_fn = (
                await judge_factory(output, expectations) if judge_factory else None
            )
            assertion_results, passed, score = evaluate_assertions(
                expectations, output, judge_fn=judge_fn
            )
    except Exception as exc:
        logger.exception("Evaluation case errored")
        return {
            "status": RESULT_ERROR,
            "score": None,
            "actual_output": output,
            "assertion_results": None,
            "latency_ms": int((time.time() - started) * 1000),
            "error_message": (
                "The evaluator could not grade this output."
                if output is not None
                else str(exc)[:500]
            ),
            **_case_usage_totals(output),
        }
    grading_error = brief_grading_error(assertion_results)
    # A failed check decides the result; "error" only when nothing failed and a
    # check could not be graded (see section_outcome).
    status = (
        section_outcome(assertion_results)
        if grading_error
        else (RESULT_PASS if passed else RESULT_FAIL)
    )
    return {
        "status": status,
        "score": None if status == RESULT_ERROR else score,
        "actual_output": output,
        "assertion_results": assertion_results,
        "latency_ms": latency_ms,
        "error_message": grading_error,
        # Judge usage is stashed on the output by the judge factory, so the
        # totals must be computed after the judge has run.
        **_case_usage_totals(output),
    }


# ---------------------------------------------------------------------------
# Experiment orchestration (DB + live wiring)
# ---------------------------------------------------------------------------


async def _load_cases(session, dataset_id) -> List[TestCase]:
    result = await session.execute(
        select(TestCase).where(TestCase.dataset_id == dataset_id)
    )
    return list(result.scalars().all())


def _resolve_case_plan(
    case_expectations: Dict[str, Any], case_id: str, capability: Optional[str] = None
) -> Tuple[bool, List[Dict[str, Any]]]:
    """From the assertion matrix, return ``(is_active, active_assertions)``.

    Matrix shape::

        {"columns": [assertion, ...],
         "cases": {case_id: {"active": bool, "cols": [bool, ...],
                             "ovr": [str, ...]}}}

    Inactive or unknown cases return ``(False, [])`` and are skipped by the
    runner. Only assertion columns whose aligned ``cols`` flag is true (and that
    reference a real column) are returned. For an ``llm_judge`` column, a
    non-empty per-cell override in ``ovr`` replaces that case's rubric.
    """
    matrix = case_expectations or {}
    columns = matrix.get("columns") or []
    state = (matrix.get("cases") or {}).get(case_id)
    if not isinstance(state, dict) or not state.get("active", False):
        return False, []
    cols = state.get("cols") or []
    overrides = state.get("ovr") or []
    assertions: List[Dict[str, Any]] = []
    for i, enabled in enumerate(cols):
        if not enabled or i >= len(columns) or not isinstance(columns[i], dict):
            continue
        assertion = columns[i]
        override = overrides[i] if i < len(overrides) else None
        if (
            assertion.get("type")
            in ("llm_judge", "brief_writing", "brief_factual", "brief_relevance")
            and isinstance(override, str)
            and override.strip()
        ):
            from ui.backend.services.brief_experiment_claims import is_factual_criterion

            if capability == "brief" and is_factual_criterion(assertion):
                assertion = {**assertion, "type": "brief_factual"}
            assertion = {**assertion, "rubric": override.strip()}
        assertions.append(assertion)
    return True, assertions


async def _next_run_number(session, experiment_id) -> int:
    result = await session.execute(
        select(func.max(TestRun.run_number)).where(
            TestRun.experiment_id == experiment_id
        )
    )
    return int(result.scalar() or 0) + 1


def _mirror_run_to_experiment(experiment: TestExperiment, run: TestRun) -> None:
    """Reflect a run's outcome onto the experiment for the list/summary view."""
    experiment.status = run.status
    experiment.summary_stats = dict(run.summary_stats) if run.summary_stats else None
    experiment.started_at = run.started_at
    experiment.finished_at = run.finished_at


# Several api copies may share the database, so a run owns its rows only
# while they still say running: every write below is conditional on that
# (``job_liveness.write_while``), and a run that a cancel or orphan recovery
# failed meanwhile stops, keeping that record.
_ACTIVE = (EXPERIMENT_RUNNING, EXPERIMENT_PENDING)


async def _fail_run(
    session, experiment: TestExperiment, run: TestRun, message: str
) -> None:
    """Fail a run (and its experiment) this runner still owns."""
    run_id, experiment_id = run.id, experiment.id
    now = _utcnow()
    error = {"error": message[:500]}
    await write_while(
        session,
        TestRun,
        run_id,
        _ACTIVE,
        status=EXPERIMENT_FAILED,
        finished_at=now,
        summary_stats=error,
    )
    await write_while(
        session,
        TestExperiment,
        experiment_id,
        _ACTIVE,
        status=EXPERIMENT_FAILED,
        finished_at=now,
        summary_stats=error,
    )


async def _mark_failed(session, experiment: TestExperiment, message: str) -> None:
    """Catastrophic-failure path: fail the experiment and any running run."""
    experiment_id = experiment.id
    # The triggering error may have left the session in a failed transaction;
    # roll back so these status writes can commit. The rollback expires the
    # experiment's attributes, hence the id kept above.
    await session.rollback()
    now = _utcnow()
    error = {"error": message[:500]}
    await session.execute(
        update(TestRun)
        .where(
            TestRun.experiment_id == experiment_id,
            TestRun.status == EXPERIMENT_RUNNING,
        )
        .values(status=EXPERIMENT_FAILED, finished_at=now, summary_stats=error)
        .execution_options(synchronize_session=False)
    )
    await session.execute(
        update(TestExperiment)
        .where(
            TestExperiment.id == experiment_id,
            TestExperiment.status.in_(list(_ACTIVE)),
        )
        .values(status=EXPERIMENT_FAILED, finished_at=now, summary_stats=error)
        .execution_options(synchronize_session=False)
    )
    await session.commit()


async def _publish_progress(
    session, run: TestRun, completed: int, total: int, sections=None
) -> bool:
    """Store the run's progress, with whatever rows the session holds. False
    when the run is no longer ours (cancelled, or failed as orphaned by
    another api copy); the pending rows are then dropped."""
    run_id = run.id
    if await write_while(
        session,
        TestRun,
        run_id,
        (EXPERIMENT_RUNNING,),
        summary_stats=_progress_stats(completed, total, sections),
    ):
        return True
    logger.info("Test run %s was stopped by another writer", run_id)
    return False


def _active_case_plan(
    matrix: Dict[str, Any], cases: List[TestCase], capability: Optional[str] = None
) -> List[Tuple[TestCase, List[Dict[str, Any]]]]:
    """Resolve the cases that will actually run and the assertions each needs.

    Building the plan up front lets the runner publish a total case count for
    progress reporting before it starts executing.
    """
    plan: List[Tuple[TestCase, List[Dict[str, Any]]]] = []
    for case in cases:
        active, assertions = _resolve_case_plan(matrix, str(case.id), capability)
        if active:
            plan.append((case, assertions))
    return plan


def _build_result_row(
    experiment: TestExperiment, run: TestRun, case: TestCase, outcome: Dict[str, Any]
) -> TestResult:
    """Build a compact, JSON-safe ``TestResult`` for one evaluated case.

    The full output can carry datetimes and be megabytes large; assertions have
    already run against it, so only a trimmed, serialisable copy is persisted.
    """
    stored = dict(outcome)
    stored["actual_output"] = _storable_output(outcome.get("actual_output"))
    stored["assertion_results"] = _json_safe(outcome.get("assertion_results"))
    return TestResult(
        experiment_id=experiment.id,
        run_id=run.id,
        test_case_id=None if isinstance(case, TemplateSection) else case.id,
        **stored,
    )


async def _record_run_usage(
    experiment: TestExperiment,
    run: TestRun,
    dataset: TestDataset,
    cfg: Dict[str, Any],
    stats: Optional[Dict[str, Any]] = None,
) -> None:
    """Mirror a finished run's token totals into a ``user_activity`` row.

    One aggregated row per run (keyed by the run's own id), typed
    ``evaluation`` and attributed to the user who triggered the run, so the
    admin Token Usage rollup includes evaluation spend without flooding the
    activity list with per-case rows. Cost is the per-call-accurate total
    from ``summary_stats``, not recomputed from the summed token counts.

    Monitoring only: called after the run has already been committed as
    completed — a recording failure must never flip that run to failed, so
    errors are logged and swallowed.
    """
    from decimal import Decimal

    from ui.backend.services.usage_recorder import record_llm_usage
    from utils.llm_factory import resolve_effective_model_key

    try:
        # The runner passes the stats it just wrote: the session's copy of the
        # run is not synchronised with its conditional writes.
        stats = stats if stats is not None else (run.summary_stats or {})
        usage = {
            # The supported_llms key, as each call's usage is labelled, even
            # when the experiment names the model by its provider id.
            "llm_model": resolve_effective_model_key(
                cfg.get("brief_model")
                or cfg.get("summary_model")
                or cfg.get("judge_model")
            ),
            "prompt_tokens": stats.get("prompt_tokens"),
            "completion_tokens": stats.get("completion_tokens"),
        }
        cost = stats.get("cost_usd")
        await record_llm_usage(
            usage=usage,
            activity_type="evaluation",
            query=f"Evaluation: {experiment.name} (run {run.run_number})",
            user_id=run.created_by_user_id,
            search_id=run.id,
            server_owned=True,
            filters_extra={
                "experiment_id": str(experiment.id),
                "experiment_name": experiment.name,
                "run_id": str(run.id),
                "run_number": run.run_number,
                "data_source": dataset.data_source,
                "cases": stats.get("total"),
            },
            cost_usd=Decimal(str(cost)) if cost is not None else None,
        )
    except Exception:
        logger.warning("Failed to record evaluation run usage", exc_info=True)


# Statuses a runner may take over. The Run route queues as pending; a draft
# or completed experiment can be executed directly (tests, scripts).
_CLAIMABLE = (EXPERIMENT_PENDING, EXPERIMENT_DRAFT, EXPERIMENT_COMPLETED)


async def _execute(
    session, experiment: TestExperiment, triggered_by_user_id=None
) -> None:
    dataset = await session.get(TestDataset, experiment.dataset_id)
    started = time.time()
    # A rolled-back write expires the row's attributes, so keep what is needed
    # afterwards in locals.
    experiment_id = experiment.id
    # Each execution is a new run; prior runs and their results are preserved.
    # The run is attributed to whoever clicked Run (falling back to the
    # experiment's creator for programmatic invocations) so token usage is
    # charged to the actual spender.
    run = TestRun(
        experiment_id=experiment_id,
        run_number=await _next_run_number(session, experiment_id),
        status=EXPERIMENT_RUNNING,
        started_at=_utcnow(),
        created_by_user_id=triggered_by_user_id or experiment.created_by_user_id,
    )
    session.add(run)
    # The experiment is ours only while nobody else holds it: a running row
    # belongs to another api copy, and a failed one was cancelled, or failed
    # as orphaned, after it was queued.
    claimed = await write_while(
        session,
        TestExperiment,
        experiment_id,
        _CLAIMABLE,
        status=EXPERIMENT_RUNNING,
        started_at=run.started_at,
        finished_at=None,
    )
    if not claimed:
        logger.info("Experiment %s is running or was stopped; not run", experiment_id)
        return
    await session.refresh(run)

    if dataset is None:
        await _fail_run(session, experiment, run, "Dataset not found")
        return
    # Resolve the chosen model combo into concrete embedding/summary/reranker
    # models, then overlay any "run as group" settings, so the run matches the
    # search UI / that group's configuration.
    config = await _apply_group(
        session, effective_config(_requested_config(experiment, dataset))
    )
    problem = await _apply_judge_choice(session, config, triggered_by_user_id)
    problem = problem or _unlisted_model_problem(config)
    if problem:
        await _fail_run(session, experiment, run, problem)
        return
    run.config = run_config_snapshot(config)
    try:
        runner = build_case_runner(
            dataset.capability,
            run.config if dataset.capability == CAPABILITY_BRIEF else config,
            dataset.data_source,
        )
    except Exception as exc:
        logger.exception("Failed to build case runner")
        await _fail_run(session, experiment, run, str(exc))
        return
    judge_factory = make_judge_factory(config)
    matrix = experiment.case_expectations or {}

    # Resolve the active cases up front so the total is known, then publish
    # progress (and stream each result) as the run advances. Committing per case
    # — safe because the session is created with expire_on_commit=False — lets
    # the polling UI report how far along the run is instead of a blind "running".
    try:
        plan, sections = await _plan_with_sections(session, dataset, config, matrix)
    except TemplateSelectionError as exc:
        await _fail_run(session, experiment, run, str(exc))
        return
    total = len(plan)
    if not await _publish_progress(session, run, 0, total, sections):
        return

    case_results: List[Dict[str, Any]] = []
    for completed, (case, assertions) in enumerate(plan, start=1):
        outcome = await _evaluate_planned(case, assertions, runner, judge_factory)
        case_results.append(outcome)
        session.add(_build_result_row(experiment, run, case, outcome))
        if not await _publish_progress(session, run, completed, total, sections):
            return

    stats = _final_stats(dataset, case_results, started)
    if await _complete_run(session, run, experiment_id, stats):
        await _record_run_usage(experiment, run, dataset, config, stats)


def _requested_config(
    experiment: TestExperiment, dataset: TestDataset
) -> Dict[str, Any]:
    """The experiment's stored config, completed for a Brief experiment with
    the model combo's brief settings."""
    requested = dict(experiment.config or {})
    if dataset.capability == CAPABILITY_BRIEF:
        from pipeline.db.config import UI_MODEL_COMBOS, get_default_model_combo
        from ui.backend.services.brief_experiment import configure_brief

        requested.pop("brief_topic", None)  # Older experiments stored a separate topic.
        requested["capability"] = CAPABILITY_BRIEF
        requested["model_combo"] = (
            requested.get("model_combo") or get_default_model_combo()
        )
        configure_brief(requested, UI_MODEL_COMBOS[requested["model_combo"]])
    return requested


async def _plan_with_sections(
    session, dataset: TestDataset, config: Dict[str, Any], matrix: Dict[str, Any]
) -> Tuple[List[Tuple[Any, List[Dict[str, Any]]]], Optional[List[Dict[str, Any]]]]:
    """The cases to run, in order, and for a Brief experiment the template
    sections they stand for (shown as the remaining work while it runs).
    Raises ``TemplateSelectionError`` when no template section matches."""
    if dataset.capability != CAPABILITY_BRIEF:
        cases = await _load_cases(session, dataset.id)
        return _active_case_plan(matrix, cases, dataset.capability), None
    plan = await template_plan(session, config, matrix)
    sections = [
        {
            "template": case.template.name,
            "heading": case.headings[case.position].title,
            "number": case.number,
        }
        for case, _ in plan
    ]
    return plan, sections


async def _evaluate_planned(case, assertions, runner, judge_factory) -> Dict[str, Any]:
    if isinstance(case, TemplateSection):
        return await case.evaluate(assertions, runner, judge_factory)
    return await evaluate_case(case.input, assertions, runner, judge_factory)


def _final_stats(
    dataset: TestDataset, case_results: List[Dict[str, Any]], started: float
) -> Dict[str, Any]:
    """The run's aggregate stats; a Brief run also carries its factual-claim
    metrics."""
    stats = compute_summary_stats(case_results, int((time.time() - started) * 1000))
    if dataset.capability == CAPABILITY_BRIEF:
        from ui.backend.services.brief_score_metrics import factual_claim_metrics

        stats = {**stats, **factual_claim_metrics(case_results)}
    return stats


async def _complete_run(
    session, run: TestRun, experiment_id, stats: Dict[str, Any]
) -> bool:
    """Mark the run completed and mirror it onto its experiment for the
    list/summary view, while both still say running. False when another
    writer (Cancel, orphan recovery) took the run meanwhile."""
    now = _utcnow()
    run_id, run_started = run.id, run.started_at
    if not await write_while(
        session,
        TestRun,
        run_id,
        (EXPERIMENT_RUNNING,),
        status=EXPERIMENT_COMPLETED,
        finished_at=now,
        summary_stats=stats,
    ):
        return False
    await write_while(
        session,
        TestExperiment,
        experiment_id,
        (EXPERIMENT_RUNNING,),
        status=EXPERIMENT_COMPLETED,
        started_at=run_started,
        finished_at=now,
        summary_stats=stats,
    )
    return True


async def run_experiment(
    experiment_id, session_factory=None, triggered_by_user_id=None
) -> None:
    """Background entrypoint: load the experiment and execute one run of it.

    ``triggered_by_user_id`` is the admin who clicked Run (captured at the
    route boundary before the request context is gone) — the run and its
    token usage are attributed to them.
    """
    factory = session_factory or async_session_factory
    async with factory() as session:
        experiment = await session.get(TestExperiment, experiment_id)
        if experiment is None:
            logger.error("run_experiment: experiment %s not found", experiment_id)
            return
        try:
            await _execute(session, experiment, triggered_by_user_id)
        except Exception:
            logger.exception("Experiment %s failed unexpectedly", experiment_id)
            await _mark_failed(session, experiment, "Experiment failed")
