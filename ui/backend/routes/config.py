import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

import pipeline.db as pipeline_db
from pipeline.db import (
    DB_VECTORS,
    DENSE_VECTOR_NAME,
    SUPPORTED_LLMS,
    SUPPORTED_RERANK_MODELS,
    UI_MODEL_COMBOS,
)
from ui.backend.schemas import LLMConfig, LLMDefaults, ModelComboConfig, ModelConfig
from ui.backend.services.llm_choice import config_defaults
from ui.backend.services.readiness import readiness_response
from ui.backend.utils.app_limits import get_rate_limits, limiter
from ui.backend.utils.app_state import get_pg_for_source

logger = logging.getLogger(__name__)

# Parse USER_MODULE mode: off | on_passive | on_active
# Backwards compatible: true/1/yes → on_active, false/0/no → off
_UM_RAW = os.environ.get("USER_MODULE", "off").lower()
if _UM_RAW in ("1", "true", "yes", "on_active"):
    _USER_MODULE_MODE = "on_active"
elif _UM_RAW in ("on_passive",):
    _USER_MODULE_MODE = "on_passive"
else:
    _USER_MODULE_MODE = "off"
_USER_MODULE = _USER_MODULE_MODE != "off"

# Conditional imports for user module — resolved at module load time so
# FastAPI can wire up Depends() correctly.
if _USER_MODULE:
    from ui.backend.auth.db import get_async_session as _get_session_dep
    from ui.backend.auth.users import optional_current_user as _resolve_user_dep
    from ui.backend.services.permissions import (
        filter_datasources,
        get_user_datasource_keys,
    )
else:

    async def _noop_user():  # type: ignore[misc]
        return None

    async def _noop_session():  # type: ignore[misc]
        return None

    _resolve_user_dep = _noop_user  # type: ignore[assignment]
    _get_session_dep = _noop_session  # type: ignore[assignment]

_RATE_LIMIT_SEARCH, RATE_LIMIT_DEFAULT, _RATE_LIMIT_AI = get_rate_limits()
router = APIRouter()


@router.get("/")
@limiter.limit(RATE_LIMIT_DEFAULT)
def root(request: Request):
    """API root"""
    return {
        "name": "Humanitarian Evaluation Search API",
        "version": "1.0.0",
        "endpoints": {
            "/search": "Semantic search",
            "/facets": "Get filter facets",
            "/document/{doc_id}": "Get document metadata",
            "/pdf/{doc_id}": "Serve PDF file",
            "/highlight/{doc_id}": "Get highlight bounding boxes",
            "/highlight/{doc_id}": "Get highlight bounding boxes",
            "/ai-summary": "Generate AI summary of search results",
            "/config/models": "Get available embedding models",
            "/config/llms": "Get available LLM models",
            "/config/model-combos": "Get UI model combos",
        },
    }


@router.get("/config/models", response_model=List[ModelConfig])
def get_config_models():
    """Get list of available embedding models."""
    models_list = []

    for name, config in DB_VECTORS.items():
        if config.get("enabled", False):
            # Create a nice description
            source = config.get("source", "huggingface")

            # Format description for UI
            if source == "azure_foundry":
                desc = f"Azure Foundry ({name})"
            elif source == "aws_bedrock":
                desc = f"{config['model_id']} ({config['size']} dimensions)"
            else:
                desc = f"{name} ({source})"

            models_list.append(
                ModelConfig(
                    name=name, description=desc, is_default=(name == DENSE_VECTOR_NAME)
                )
            )

    return models_list


@router.get("/config/llms", response_model=List[LLMConfig])
def get_config_llms():
    """Get list of available LLM models."""
    llms_list = []

    for name, config in SUPPORTED_LLMS.items():
        llms_list.append(
            LLMConfig(
                name=name,
                model=config.get("model", ""),
                provider=config.get("provider", "huggingface"),
                inference_provider=config.get("inference_provider"),
                supports_temperature=config.get("supports_temperature", True),
            )
        )

    return llms_list


@router.get("/config/llm-defaults", response_model=LLMDefaults)
def get_config_llm_defaults():
    """config.json's model for the search AI summary, Briefs, evaluation
    judging, citation checking and translation, which a group uses unless
    Group Settings > LLMs chooses another."""
    return LLMDefaults(**config_defaults())


def _location_from_source(source: Optional[str]) -> str:
    if not source:
        return "Local"
    if source in {"azure_foundry", "google_vertex", "aws_bedrock", "openai", "api"}:
        return "API"
    return "Local"


def _location_from_llm(model_name: Optional[str]) -> str:
    if not model_name:
        return "Local"
    llm_config = SUPPORTED_LLMS.get(model_name, {})
    provider = llm_config.get("provider")
    inference_provider = llm_config.get("inference_provider")
    if provider or inference_provider:
        return "API"
    return _location_from_source(provider)


def _resolve_embedding_model_id(
    combo_name: str, embedding_key: str
) -> tuple[str, Dict[str, Any]]:
    embedding_config = DB_VECTORS.get(embedding_key)
    if not embedding_config:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Embedding model '{embedding_key}' not found in DB_VECTORS "
                f"for combo '{combo_name}'"
            ),
        )
    embedding_model_id = embedding_config.get("model_id")
    if not embedding_model_id:
        raise HTTPException(
            status_code=500,
            detail=(
                f"Embedding model '{embedding_key}' missing model_id "
                f"for combo '{combo_name}'"
            ),
        )
    return embedding_model_id, embedding_config


def _resolve_optional_model_key(config_value: Any) -> Optional[str]:
    if isinstance(config_value, dict):
        return config_value.get("model")
    return None


def _resolve_reranker_location(reranker_key: Optional[str]) -> str:
    reranker_config = SUPPORTED_RERANK_MODELS.get(reranker_key or "", {})
    reranker_provider = reranker_config.get("provider")
    reranker_source = reranker_config.get("source")
    return "API" if reranker_provider or reranker_source == "huggingface" else "Local"


def _build_model_combo(combo_name: str, combo: Dict[str, Any]) -> Dict[str, Any]:
    embedding_key = combo.get("embedding_model")
    assert (
        embedding_key is not None
    ), f"Missing 'embedding_model' in combo '{combo_name}'"
    embedding_model_id, embedding_config = _resolve_embedding_model_id(
        combo_name, str(embedding_key)
    )
    summarization_key = _resolve_optional_model_key(combo.get("summarization_model"))
    semantic_key = _resolve_optional_model_key(combo.get("semantic_highlighting_model"))
    reranker_key = combo.get("reranker_model")
    return {
        **combo,
        "embedding_model_id": embedding_model_id,
        "embedding_model_location": _location_from_source(
            embedding_config.get("source")
        ),
        "sparse_model_location": "Local" if combo.get("sparse_model") else None,
        "summarization_model_location": _location_from_llm(summarization_key),
        "semantic_highlighting_location": _location_from_llm(semantic_key),
        "reranker_model_location": _resolve_reranker_location(reranker_key),
    }


@router.get("/config/model-combos", response_model=Dict[str, ModelComboConfig])
def get_config_model_combos(data_source: Optional[str] = None):
    """Get list of available model combos for the UI.

    If data_source is provided, only return combos whose embedding_model
    is in the datasource's pipeline.index.dense_models.
    """
    indexed_models = _get_indexed_models(data_source) if data_source else None
    combos_with_ids: Dict[str, Dict[str, Any]] = {}
    for combo_name, combo in UI_MODEL_COMBOS.items():
        if indexed_models is not None:
            embedding = combo.get("embedding_model", "")
            if embedding not in indexed_models:
                continue
        combos_with_ids[combo_name] = _build_model_combo(combo_name, combo)
    return combos_with_ids


def _get_indexed_models(data_source: str) -> set:
    """Return the set of dense model names indexed for a datasource."""
    config = pipeline_db.load_datasources_config()
    datasources = config.get("datasources", {})
    for key, ds_cfg in datasources.items():
        if not isinstance(ds_cfg, dict):
            continue
        if ds_cfg.get("data_subdir") == data_source or key == data_source:
            return set(
                ds_cfg.get("pipeline", {}).get("index", {}).get("dense_models", [])
            )
    return set()


@router.get("/config/datasources")
async def get_datasources_config(
    request: Request,
    current_user=Depends(_resolve_user_dep),
    session=Depends(_get_session_dep),
):
    """Get datasources configuration for UI, enriched with document totals.

    When the user module is enabled, the response is filtered to only include
    datasources the authenticated user has permission to access.
    """
    # One synchronous Postgres round trip per datasource, on an endpoint the
    # UI calls on every page load; inline it holds the event loop for all of
    # them at once.
    datasources = await run_in_threadpool(_datasources_with_totals)

    # Filter datasources by user permissions when user module is active.
    # on_active: deny-by-default — unauthenticated users see nothing.
    # on_passive: unauthenticated users see all datasources; authenticated
    #   non-superusers are filtered by group permissions.
    if _USER_MODULE:
        try:
            if current_user is None:
                if _USER_MODULE_MODE == "on_active":
                    datasources = {}
                # on_passive: unauthenticated users see all datasources
            elif not current_user.is_superuser:
                allowed = await get_user_datasource_keys(session, current_user.id)
                datasources = filter_datasources(datasources, allowed)
        except Exception:
            logger.exception("Permission check failed — denying datasource access")
            datasources = {}  # Deny by default on error

    return datasources


def _datasources_with_totals() -> dict:
    """Load datasource config and attach document totals; runs in a thread."""
    config = pipeline_db.load_datasources_config()
    datasources = config.get("datasources", {})
    for _name, ds_config in datasources.items():
        data_subdir = ds_config.get("data_subdir")
        if not data_subdir:
            continue
        try:
            pg = get_pg_for_source(data_subdir)
            status_counts = pg.fetch_status_counts()
            ds_config["total_documents"] = sum(status_counts.values())
        except Exception:
            pass
    return datasources


@router.get("/config/auth-status")
def get_auth_status():
    """Return auth module mode and available login methods (for frontend)."""
    email_disabled = os.environ.get("DISABLE_EMAIL_LOGIN", "false").lower() in (
        "1",
        "true",
        "yes",
    )
    google_enabled = bool(
        os.environ.get("OAUTH_GOOGLE_CLIENT_ID")
        and os.environ.get("OAUTH_GOOGLE_CLIENT_SECRET")
    )
    microsoft_enabled = bool(
        os.environ.get("OAUTH_MICROSOFT_CLIENT_ID")
        and os.environ.get("OAUTH_MICROSOFT_CLIENT_SECRET")
    )
    # Session timing — exposed so the frontend can size its sliding-refresh
    # cadence and idle timeout from the same source of truth as the backend,
    # keeping the two caps aligned without a frontend rebuild.
    token_lifetime = int(os.environ.get("AUTH_TOKEN_LIFETIME", "3600"))
    idle_timeout = int(os.environ.get("AUTH_IDLE_TIMEOUT", "3600"))
    return {
        "user_module_enabled": _USER_MODULE,
        "user_module_mode": _USER_MODULE_MODE,
        "email_login_disabled": email_disabled,
        "google_oauth_enabled": google_enabled,
        "microsoft_oauth_enabled": microsoft_enabled,
        "token_lifetime_seconds": token_lifetime,
        "session_idle_timeout_seconds": idle_timeout,
    }


@router.get("/health")
def health():
    """The API is running. It doesn't look at the database or search."""
    return {"status": "healthy"}


@router.get("/health/ready")
@limiter.limit(RATE_LIMIT_DEFAULT)
async def health_ready(request: Request):
    """The site can do its job: 200 when the database and search answer, else 503."""
    status_code, body = await readiness_response()
    return JSONResponse(
        status_code=status_code, content=body, headers={"Cache-Control": "no-store"}
    )
