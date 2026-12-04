"""
Search API Backend
FastAPI server that provides semantic search over indexed documents in Qdrant.
"""

import logging
import os
import signal
from typing import Any, List, Optional

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request  # noqa: F401
from fastapi.background import BackgroundTasks
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.security import APIKeyHeader
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware

from pipeline.db import (
    DB_VECTORS,
    DENSE_VECTOR_NAME,
    SUPPORTED_LLMS,
    SUPPORTED_RERANK_MODELS,
    UI_MODEL_COMBOS,
    get_default_filter_fields,
    load_datasources_config,
)
from pipeline.db.postgres_client_base import PostgresPoolTimeout
from pipeline.utilities.tasks import app as celery_app
from ui.backend import schemas as _api_schemas
from ui.backend.routes import assistant as assistant_routes
from ui.backend.routes import brief as brief_routes
from ui.backend.routes import brief_citations as brief_citations_routes
from ui.backend.routes import config as config_routes
from ui.backend.routes import documents as documents_routes
from ui.backend.routes import highlight as highlight_routes
from ui.backend.routes import search as search_routes
from ui.backend.routes import stats as stats_routes
from ui.backend.routes import summary as summary_routes
from ui.backend.routes.documents import get_document as _get_document
from ui.backend.routes.documents import get_document_chunks as _get_document_chunks
from ui.backend.routes.documents import get_document_logs as _get_document_logs
from ui.backend.routes.documents import get_documents as _get_documents
from ui.backend.routes.documents import get_queue_status as _get_queue_status
from ui.backend.routes.documents import reprocess_document as _reprocess_document
from ui.backend.routes.documents import (
    reprocess_document_toc as _reprocess_document_toc,
)
from ui.backend.routes.documents import serve_file as _serve_file
from ui.backend.routes.documents import serve_pdf as _serve_pdf
from ui.backend.routes.documents import (
    update_document_metadata as _update_document_metadata,
)
from ui.backend.routes.documents import update_document_toc as _update_document_toc
from ui.backend.routes.search import get_facets as _get_facets
from ui.backend.routes.search import perform_title_search as _perform_title_search
from ui.backend.routes.search import search as _search
from ui.backend.routes.search import (
    search_facet_values_endpoint as _search_facet_values_endpoint,
)
from ui.backend.routes.stats import get_stats as _get_stats
from ui.backend.schemas import DocumentMetadataUpdate, TocUpdate
from ui.backend.services.ai_daily_limit import (
    AiDailyLimitReached,
    ai_daily_limit_handler,
    validate_ai_daily_limit_setting,
)
from ui.backend.services.data_source_grants import load_request_grants
from ui.backend.services.search import (
    RERANK_MODEL,
    get_models,
    get_rerank_model,
    search_chunks,
    search_facet_values,
    search_titles,
)
from ui.backend.utils.app_limits import (
    get_rate_limits,
    limiter,
    rate_limit_exceeded_handler,
)
from ui.backend.utils.app_state import get_db_for_source, get_pg_for_source, logger
from ui.backend.utils.errors import (
    API_DEBUG,
    BUSY_DETAIL,
    INTERNAL_ERROR_DETAIL,
    INVALID_REQUEST_DETAIL,
    value_error_detail,
)
from ui.backend.utils.llm_footprint import validate_footprint_settings

# Add parent directory to path for imports


def _log_signal(signum, _frame) -> None:
    logger.warning("Received signal %s", signum)


signal.signal(signal.SIGTERM, _log_signal)
signal.signal(signal.SIGINT, _log_signal)

# Rate limiting configuration (from environment or defaults)
RATE_LIMIT_SEARCH, RATE_LIMIT_DEFAULT, RATE_LIMIT_AI = get_rate_limits()
MAX_CONCURRENT_SEARCHES = int(os.environ.get("MAX_CONCURRENT_SEARCHES", "8"))
# Loading the reranker at startup is only worth the memory when this process
# actually runs the model. Deployments that rerank through Azure Foundry or
# Google Vertex, or that do not rerank, should turn it off; the model still
# loads on first use if something asks for it.
PRELOAD_RERANK_MODEL = os.environ.get("PRELOAD_RERANK_MODEL", "true").lower() in (
    "1",
    "true",
    "yes",
)
PRELOAD_EMBEDDING_MODELS = os.environ.get(
    "PRELOAD_EMBEDDING_MODELS", "true"
).lower() in (
    "1",
    "true",
    "yes",
)
USE_EMBEDDING_SERVER = os.environ.get("USE_EMBEDDING_SERVER", "false").lower() in (
    "1",
    "true",
    "yes",
)
# Parse USER_MODULE mode: off | on_passive | on_active
# Backwards compatible: true/1/yes → on_active, false/0/no → off
_USER_MODULE_RAW = os.environ.get("USER_MODULE", "off").lower()
if _USER_MODULE_RAW in ("1", "true", "yes", "on_active"):
    USER_MODULE_MODE = "on_active"
elif _USER_MODULE_RAW in ("on_passive",):
    USER_MODULE_MODE = "on_passive"
else:
    USER_MODULE_MODE = "off"
# Auth module is loaded (True for both on_passive and on_active)
USER_MODULE = USER_MODULE_MODE != "off"

# A malformed daily AI limit stops the api here, not at the first AI request.
validate_ai_daily_limit_setting()
# So does a footprint setting EcoLogits doesn't know (a model or zone).
validate_footprint_settings()

# API Key Authentication
API_KEY = os.environ.get("API_SECRET_KEY")
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

# Sync config to the extracted verify module so it reads the same values.
from ui.backend.auth import api_key_verify as _akv  # noqa: E402

_akv.API_KEY = API_KEY
_akv.BROWSER_KEY = os.environ.get("REACT_APP_API_KEY") or None
_akv.USER_MODULE = USER_MODULE
_akv.USER_MODULE_MODE = USER_MODULE_MODE
if USER_MODULE:
    from ui.backend.auth.users import AUTH_SECRET as _SESSION_SECRET  # noqa: E402

    _akv.AUTH_SECRET = _SESSION_SECRET

if _akv.BROWSER_KEY and USER_MODULE_MODE == "on_active":
    logger.warning(
        "REACT_APP_API_KEY is set but sign-in is required (on_active): the key "
        "built into the web interface is public and is ignored as a credential. "
        "Build the web interface with REACT_APP_API_KEY empty."
    )
elif _akv.BROWSER_KEY and API_KEY and _akv.BROWSER_KEY == API_KEY:
    logger.warning(
        "REACT_APP_API_KEY is the same as API_SECRET_KEY, so the master key is "
        "public. MCP and A2A will not accept it: use a key created in Admin > "
        "API Keys or sign in, or set a different REACT_APP_API_KEY and rotate "
        "API_SECRET_KEY."
    )


async def verify_api_key(request: Request, api_key: str = Depends(api_key_header)):
    """Verify the API key from request header, or valid session cookie.

    Delegates to :func:`ui.backend.auth.api_key_verify.verify_api_key`
    which holds the actual logic (extracted so it can be unit-tested
    without importing the heavy pipeline modules).
    """
    from ui.backend.auth.api_key_verify import verify_api_key as _verify

    return await _verify(request, api_key)


# API documentation always available; endpoints still require API key.
# Users authenticate via the Authorize button in Swagger UI.
# root_path lets Swagger UI find /openapi.json when behind a reverse proxy
# that strips a path prefix (e.g. nginx /api/ → /).
ROOT_PATH = os.environ.get("API_ROOT_PATH", "")

# After the key check: hold a signed-in user's request to the data sources
# their groups were given (services/data_source_grants.py).
app = FastAPI(
    title="Evidence Lab API",
    dependencies=[Depends(verify_api_key), Depends(load_request_grants)],
    root_path=ROOT_PATH,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    swagger_ui_parameters={"persistAuthorization": True},
)


def _custom_openapi():
    """Strip OAuth2/Cookie schemes so Swagger Authorize only shows API key."""
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi

    servers = None
    if app.root_path:
        servers = [{"url": app.root_path}]
    schema = get_openapi(
        title=app.title,
        version=app.version,
        routes=app.routes,
        servers=servers,
    )
    schemes = schema.get("components", {}).get("securitySchemes", {})
    # Keep only the API key header scheme
    for name in list(schemes):
        if schemes[name].get("type") != "apiKey" or schemes[name].get("in") != "header":
            del schemes[name]
    # Update global security to reference only the remaining scheme
    schema["security"] = [{name: []} for name in schemes]
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi  # type: ignore[method-assign]

# Add rate limiter to app
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, rate_limit_exceeded_handler)  # type: ignore[arg-type]
app.add_exception_handler(AiDailyLimitReached, ai_daily_limit_handler)
app.state.highlight_cache = highlight_routes._highlight_cache


# ---------------------------------------------------------------------------
# Request body size limit (ASVS V13.1.3)
# ---------------------------------------------------------------------------
MAX_REQUEST_BODY_BYTES = int(
    os.environ.get("MAX_REQUEST_BODY_BYTES", str(2 * 1024 * 1024))  # 2 MB
)

# Response compression. Cloud Run rejects uncompressed HTTP/1 responses
# above 32 MiB, and nginx only gzips proxied responses that carry cache
# headers, so the API compresses its own JSON. Event streams are excluded
# (see ui/backend/utils/gzip_middleware.py).
API_GZIP_ENABLED = os.environ.get("API_GZIP_ENABLED", "true").lower() in (
    "1",
    "true",
    "yes",
)
API_GZIP_MIN_BYTES = int(os.environ.get("API_GZIP_MIN_BYTES", "1024"))
API_GZIP_LEVEL = int(os.environ.get("API_GZIP_LEVEL", "6"))

_main_logger = logging.getLogger(__name__)

# Debug flag — when true, exception handlers return full error details.


class RequestBodyLimitMiddleware(BaseHTTPMiddleware):
    """Reject requests whose Content-Length exceeds the configured limit."""

    async def dispatch(self, request, call_next):  # type: ignore[override]
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > MAX_REQUEST_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={"detail": "Request body too large"},
            )
        return await call_next(request)


@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, exc: RequestValidationError):
    """Log which fields a 422 rejected: FastAPI's default logs nothing, which
    leaves a rejected request undiagnosable. Names and reasons only, never the
    values, which can hold a user's text."""
    fields = [(".".join(str(p) for p in e["loc"]), e["type"]) for e in exc.errors()]
    _main_logger.warning(
        "Request rejected on %s %s: %s", request.method, request.url.path, fields
    )
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    """Convert ValueError to HTTP 400 — sanitise detail in production."""
    detail = value_error_detail(exc)
    if detail == INVALID_REQUEST_DETAIL:
        _main_logger.warning(
            "ValueError on %s %s: %s", request.method, request.url.path, exc
        )
    return JSONResponse(status_code=400, content={"detail": detail})


@app.exception_handler(PostgresPoolTimeout)
async def postgres_pool_timeout_handler(request: Request, exc: PostgresPoolTimeout):
    """A request that waited too long for a database connection: busy, not broken."""
    _main_logger.warning(
        "No database connection for %s %s: %s", request.method, request.url.path, exc
    )
    return JSONResponse(status_code=503, content={"detail": BUSY_DETAIL})


@app.exception_handler(Exception)
async def generic_exception_handler(request: Request, exc: Exception):
    """Return a generic 500 — never expose internals in production."""
    _main_logger.exception(
        "Unhandled exception on %s %s", request.method, request.url.path
    )
    detail = str(exc) if API_DEBUG else INTERNAL_ERROR_DETAIL
    return JSONResponse(status_code=500, content={"detail": detail})


@app.on_event("startup")
async def startup_event():
    """Preload embedding models and pipeline data on API startup."""
    logger.info("API startup (pid=%s)", os.getpid())

    # Block insecure auth secrets in production (ASVS V14.1.2)
    if USER_MODULE:
        raw_secret = os.environ.get("AUTH_SECRET_KEY", "")
        _insecure_values = {
            "CHANGE-ME-IN-PRODUCTION",
            "changeme-generate-a-real-secret",
            "changeme",
            "secret",
            "",
        }
        if raw_secret in _insecure_values or len(raw_secret) < 32:
            logger.critical(
                "AUTH_SECRET_KEY is insecure (len=%d). An ephemeral key has "
                "been generated, but tokens will NOT survive restarts. "
                "Set AUTH_SECRET_KEY to a random 32+ character string "
                "(e.g. `openssl rand -hex 32`).",
                len(raw_secret),
            )
    if not API_KEY:
        logger.error(
            "API_SECRET_KEY is not set. The API will not start without it. "
            "Set API_SECRET_KEY in .env (e.g. `openssl rand -hex 32`)."
        )
        raise SystemExit(1)
    logger.info("Max concurrent searches: %s", MAX_CONCURRENT_SEARCHES)
    # Recover test runs orphaned by a previous restart: their background task
    # did not survive, so a "running" row on startup is always stale.
    if USER_MODULE:
        from ui.backend.services.citation_check_runner import recover_orphaned_checks
        from ui.backend.services.test_runner import recover_orphaned_runs

        await recover_orphaned_runs()
        await recover_orphaned_checks()
    if not PRELOAD_EMBEDDING_MODELS:
        logger.info("⏩ Skipping model preload (PRELOAD_EMBEDDING_MODELS=false)")
    elif USE_EMBEDDING_SERVER:
        logger.info("⏩ Skipping embedding model preload (USE_EMBEDDING_SERVER=true)")
    else:
        logger.info("🚀 API starting up - preloading embedding models...")
        get_models()  # This will load and cache the models
        logger.info("✅ Embedding models preloaded and ready")
    # Preload reranker model if configured. This loads a *local* model into
    # this process, which costs memory for the life of the API — pointless for
    # a deployment that reranks through a hosted service, or not at all.
    if not PRELOAD_RERANK_MODEL:
        logger.info("⏩ Skipping reranker preload (PRELOAD_RERANK_MODEL=false)")
    elif RERANK_MODEL:
        logger.info("🔄 Preloading reranker model...")
        get_rerank_model()
        logger.info("✅ Reranker model preloaded and ready")
    # Warm pipeline data cache for all configured data sources
    import threading

    _config = load_datasources_config()
    _data_subdirs = [
        v.get("data_subdir")
        for v in _config.get("datasources", {}).values()
        if isinstance(v, dict) and v.get("data_subdir")
    ]
    if not _data_subdirs:
        logger.error("No datasources found in config — skipping cache warm")
        return
    for _source in _data_subdirs:
        threading.Thread(
            target=stats_routes.warm_pipeline_cache, args=(_source,), daemon=True
        ).start()


@app.on_event("shutdown")
async def shutdown_event():
    logger.warning("API shutdown (pid=%s)", os.getpid())


def root(request: Request):
    return config_routes.root(request)


def health():
    return config_routes.health()


async def get_datasources_config():
    return await config_routes.get_datasources_config()


async def generate_summary(request: Request, body):
    return await summary_routes.generate_summary(request, body)


async def stream_summary(request: Request, body):
    return await summary_routes.stream_summary(request, body)


async def translate(request: Request, body):
    return await summary_routes.translate(request, body)


def infer_paragraphs_from_bboxes(text: str, bboxes: List[tuple]) -> str:
    return highlight_routes.infer_paragraphs_from_bboxes(text, bboxes)


def find_semantic_matches_sync(
    phrases: List[str],
    clean_text: str,
    original_text: str,
    index_map: List[int],
):
    return highlight_routes.find_semantic_matches_sync(
        phrases=phrases,
        clean_text=clean_text,
        original_text=original_text,
        index_map=index_map,
    )


async def highlight_text(request):
    return await highlight_routes.highlight_text(request)


def get_config_models():
    config_routes.DB_VECTORS = DB_VECTORS
    config_routes.DENSE_VECTOR_NAME = DENSE_VECTOR_NAME
    return config_routes.get_config_models()


def get_config_llms():
    config_routes.SUPPORTED_LLMS = SUPPORTED_LLMS
    return config_routes.get_config_llms()


def get_config_model_combos():
    config_routes.DB_VECTORS = DB_VECTORS
    config_routes.UI_MODEL_COMBOS = UI_MODEL_COMBOS
    config_routes.SUPPORTED_RERANK_MODELS = SUPPORTED_RERANK_MODELS
    config_routes.SUPPORTED_LLMS = SUPPORTED_LLMS
    return config_routes.get_config_model_combos()


def get_stats(
    data_source: Optional[str] = None,
):
    stats_routes.get_db_for_source = get_db_for_source
    stats_routes.get_pg_for_source = get_pg_for_source
    return _get_stats(data_source=data_source)


async def get_documents(
    organization: Optional[str] = None,
    document_type: Optional[str] = None,
    published_year: Optional[str] = None,
    language: Optional[str] = None,
    file_format: Optional[str] = None,
    status: Optional[str] = None,
    title: Optional[str] = None,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
    data_source: Optional[str] = None,
    target_language: Optional[str] = None,
    toc_approved: Optional[bool] = None,
    sdg: Optional[str] = None,
    cross_cutting_theme: Optional[str] = None,
    sort_by: str = "year",
    order: str = "desc",
):
    documents_routes.get_db_for_source = get_db_for_source
    documents_routes.get_pg_for_source = get_pg_for_source
    return await _get_documents(
        organization=organization,
        document_type=document_type,
        published_year=published_year,
        language=language,
        file_format=file_format,
        status=status,
        title=title,
        search=search,
        page=page,
        page_size=page_size,
        data_source=data_source,
        target_language=target_language,
        toc_approved=toc_approved,
        sdg=sdg,
        cross_cutting_theme=cross_cutting_theme,
        sort_by=sort_by,
        order=order,
    )


def perform_title_search(
    request: Request,
    q: str,
    limit: int = 50,
    dense_weight: Optional[float] = None,
    data_source: Optional[str] = None,
    model: Optional[str] = None,
    organization: Optional[str] = None,
    published_year: Optional[str] = None,
    country: Optional[str] = None,
):
    search_routes.get_db_for_source = get_db_for_source
    search_routes.search_titles = search_titles
    return _perform_title_search(
        request=request,
        q=q,
        limit=limit,
        dense_weight=dense_weight,
        data_source=data_source,
        model=model,
        organization=organization,
        published_year=published_year,
        country=country,
    )


async def search(
    request: Request,
    q: str,
    limit: int = 50,
    organization: Optional[str] = None,
    title: Optional[str] = None,
    published_year: Optional[str] = None,
    document_type: Optional[str] = None,
    country: Optional[str] = None,
    language: Optional[str] = None,
    dense_weight: Optional[float] = None,
    rerank: bool = False,
    recency_boost: bool = False,
    recency_weight: float = 0.15,
    recency_scale_days: int = 365,
    section_types: Optional[str] = None,
    keyword_boost_short_queries: bool = True,
    data_source: Optional[str] = None,
    min_chunk_size: int = 0,
    model: Optional[str] = None,
    rerank_model: Optional[str] = None,
    rerank_model_page_size: Optional[int] = None,
    wide_search: bool = False,
    wide_group_size: int = 5,
    wide_limit: int = 20,
    auto_min_score: bool = False,
    deduplicate: bool = True,
    field_boost: bool = True,
    field_boost_fields: Optional[str] = None,
):
    search_routes.get_db_for_source = get_db_for_source
    search_routes.get_pg_for_source = get_pg_for_source
    search_routes.search_chunks = search_chunks
    return await _search(
        request=request,
        q=q,
        limit=limit,
        organization=organization,
        title=title,
        published_year=published_year,
        document_type=document_type,
        country=country,
        language=language,
        dense_weight=dense_weight,
        rerank=rerank,
        recency_boost=recency_boost,
        recency_weight=recency_weight,
        recency_scale_days=recency_scale_days,
        section_types=section_types,
        keyword_boost_short_queries=keyword_boost_short_queries,
        data_source=data_source,
        min_chunk_size=min_chunk_size,
        model=model,
        rerank_model=rerank_model,
        rerank_model_page_size=rerank_model_page_size,
        wide_search=wide_search,
        wide_group_size=wide_group_size,
        wide_limit=wide_limit,
        auto_min_score=auto_min_score,
        deduplicate=deduplicate,
        field_boost=field_boost,
        field_boost_fields=field_boost_fields,
    )


async def search_facet_values_endpoint(
    request: Request,
    field: str,
    q: str,
    limit: int = 100,
    data_source: Optional[str] = None,
    dense_weight: Optional[float] = None,
):
    search_routes.get_db_for_source = get_db_for_source
    search_routes.search_facet_values = search_facet_values
    return await _search_facet_values_endpoint(
        request=request,
        field=field,
        q=q,
        limit=limit,
        data_source=data_source,
        dense_weight=dense_weight,
    )


async def get_facets(
    request: Request,
    organization: Optional[str] = None,
    title: Optional[str] = None,
    published_year: Optional[str] = None,
    document_type: Optional[str] = None,
    country: Optional[str] = None,
    language: Optional[str] = None,
    data_source: Optional[str] = None,
    q: Optional[str] = None,
    count_documents: bool = False,
):
    search_routes.get_db_for_source = get_db_for_source
    search_routes.get_default_filter_fields = get_default_filter_fields
    return await _get_facets(
        request=request,
        organization=organization,
        title=title,
        published_year=published_year,
        document_type=document_type,
        country=country,
        language=language,
        data_source=data_source,
        q=q,
        count_documents=count_documents,
    )


def get_document(doc_id: str, data_source: Optional[str] = None):
    documents_routes.get_db_for_source = get_db_for_source
    documents_routes.get_pg_for_source = get_pg_for_source
    return _get_document(doc_id=doc_id, data_source=data_source)


def get_document_logs(doc_id: str, data_source: Optional[str] = None):
    documents_routes.get_db_for_source = get_db_for_source
    return _get_document_logs(doc_id=doc_id, data_source=data_source)


def update_document_toc(
    doc_id: str,
    body: TocUpdate,
    request: Request,
    background: BackgroundTasks,
    data_source: Optional[str],
    admin: Any,
):
    documents_routes.get_db_for_source = get_db_for_source
    return _update_document_toc(
        doc_id=doc_id,
        toc_update=body,
        request=request,
        background=background,
        data_source=data_source,
        admin=admin,
    )


def update_document_metadata(
    doc_id: str,
    body: DocumentMetadataUpdate,
    request: Request,
    background: BackgroundTasks,
    data_source: Optional[str],
    admin: Any,
):
    documents_routes.get_db_for_source = get_db_for_source
    documents_routes.get_pg_for_source = get_pg_for_source
    return _update_document_metadata(
        doc_id=doc_id,
        update=body,
        request=request,
        background=background,
        data_source=data_source,
        admin=admin,
    )


async def get_document_chunks(
    doc_id: str,
    data_source: Optional[str] = None,
    target_language: Optional[str] = None,
):
    documents_routes.get_db_for_source = get_db_for_source
    documents_routes.get_pg_for_source = get_pg_for_source
    return await _get_document_chunks(
        doc_id=doc_id, data_source=data_source, target_language=target_language
    )


async def get_queue_status():
    documents_routes.get_db_for_source = get_db_for_source
    documents_routes.celery_app = celery_app
    return await _get_queue_status()


def reprocess_document(
    doc_id: str,
    request: Request,
    background: BackgroundTasks,
    data_source: Optional[str],
    admin: Any,
    replace_summary: bool,
):
    documents_routes.get_db_for_source = get_db_for_source
    return _reprocess_document(
        doc_id=doc_id,
        request=request,
        background=background,
        data_source=data_source,
        admin=admin,
        replace_summary=replace_summary,
    )


async def reprocess_document_toc(
    doc_id: str, request: Request, data_source: Optional[str], admin: Any
):
    documents_routes.get_db_for_source = get_db_for_source
    return await _reprocess_document_toc(
        doc_id=doc_id, request=request, data_source=data_source, admin=admin
    )


async def serve_pdf(doc_id: str, data_source: Optional[str] = None):
    documents_routes.get_db_for_source = get_db_for_source
    return await _serve_pdf(doc_id=doc_id, data_source=data_source)


async def serve_file(file_path: str):
    return await _serve_file(file_path=file_path)


async def get_chunk_highlights(chunk_id: str, data_source: Optional[str] = None):
    highlight_routes.get_db_for_source = get_db_for_source
    highlight_routes.get_pg_for_source = get_pg_for_source
    return await highlight_routes.get_chunk_highlights(
        chunk_id=chunk_id, data_source=data_source
    )


async def get_highlights(
    doc_id: str,
    page: Optional[int] = None,
    text: Optional[str] = None,
    data_source: Optional[str] = None,
):
    highlight_routes.get_db_for_source = get_db_for_source
    highlight_routes.get_pg_for_source = get_pg_for_source
    return await highlight_routes.get_highlights(
        doc_id=doc_id, page=page, text=text, data_source=data_source
    )


# CORS configuration - read allowed origins from environment
CORS_ORIGINS = os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
if not CORS_ORIGINS or CORS_ORIGINS == [""]:
    # Development fallback - localhost only
    CORS_ORIGINS = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]

# CORS allowed headers - explicit whitelist instead of "*"
_CORS_HEADERS_RAW = os.environ.get("CORS_ALLOWED_HEADERS", "")
CORS_HEADERS = [h.strip() for h in _CORS_HEADERS_RAW.split(",") if h.strip()]
if not CORS_HEADERS:
    CORS_HEADERS = [
        "Content-Type",
        "Authorization",
        "X-API-Key",
        "X-CSRF-Token",
        "Accept",
        "Accept-Language",
    ]

# Innermost middleware: compresses route responses; outer middlewares only
# add headers or reject requests, and their own bodies are small.
if API_GZIP_ENABLED:
    from ui.backend.utils.gzip_middleware import SelectiveGZipMiddleware  # noqa: E402

    app.add_middleware(
        SelectiveGZipMiddleware,
        minimum_size=API_GZIP_MIN_BYTES,
        compresslevel=API_GZIP_LEVEL,
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
    allow_headers=CORS_HEADERS,
)

# Security response headers (always active — defence-in-depth)
from ui.backend.auth.security_headers import SecurityHeadersMiddleware  # noqa: E402

app.add_middleware(SecurityHeadersMiddleware)

# Request body size limit (ASVS V13.1.3)
app.add_middleware(RequestBodyLimitMiddleware)

# CSRF protection (only when user module / cookie auth is active)
if USER_MODULE:
    from ui.backend.auth.csrf import CSRFMiddleware  # noqa: E402

    app.add_middleware(CSRFMiddleware)

# on_active: deny unauthenticated requests to all data endpoints
if USER_MODULE_MODE == "on_active":
    from ui.backend.auth.active_auth import ActiveAuthMiddleware  # noqa: E402
    from ui.backend.auth.users import AUTH_SECRET  # noqa: E402

    app.add_middleware(
        ActiveAuthMiddleware,
        auth_secret=AUTH_SECRET,
        api_key=API_KEY,
        browser_key=_akv.BROWSER_KEY,
    )


# Models: the routes bind the canonical request/response models from
# ui.backend.schemas; these aliases exist only for backwards compatibility
# with code (and tests) that historically imported them from main. Aliasing
# instead of redefining keeps them from silently drifting out of sync.
SearchResult = _api_schemas.SearchResult
ModelConfig = _api_schemas.ModelConfig
SearchResponse = _api_schemas.SearchResponse
FacetValue = _api_schemas.FacetValue
Facets = _api_schemas.Facets
HighlightBox = _api_schemas.HighlightBox
HighlightResponse = _api_schemas.HighlightResponse
HighlightMatch = _api_schemas.HighlightMatch
SummaryModelConfig = _api_schemas.SummaryModelConfig
UnifiedHighlightRequest = _api_schemas.UnifiedHighlightRequest
UnifiedHighlightResponse = _api_schemas.UnifiedHighlightResponse
AISummaryRequest = _api_schemas.AISummaryRequest
TranslateRequest = _api_schemas.TranslateRequest
AISummaryResponse = _api_schemas.AISummaryResponse


app.include_router(config_routes.router)
app.include_router(summary_routes.router)
app.include_router(highlight_routes.router)
app.include_router(stats_routes.router)
app.include_router(search_routes.router)
app.include_router(assistant_routes.router, tags=["assistant"])
app.include_router(brief_routes.router, tags=["brief"])
app.include_router(brief_citations_routes.anonymous_router, tags=["brief"])
app.include_router(documents_routes.router)

# User authentication & permissions module (opt-in via USER_MODULE env var)
if USER_MODULE:
    from ui.backend.auth.rate_limit import check_auth_rate_limit
    from ui.backend.routes import auth as auth_routes
    from ui.backend.routes import groups as groups_routes
    from ui.backend.routes import users as users_routes

    app.include_router(
        auth_routes.router,
        prefix="/auth",
        tags=["auth"],
        dependencies=[Depends(check_auth_rate_limit)],
    )
    app.include_router(users_routes.router, prefix="/users", tags=["users"])
    app.include_router(groups_routes.router, prefix="/groups", tags=["groups"])

    from ui.backend.routes import activity as activity_routes
    from ui.backend.routes import api_keys as api_keys_routes
    from ui.backend.routes import brief_central as brief_central_routes
    from ui.backend.routes import brief_library as brief_library_routes
    from ui.backend.routes import brief_versions as brief_versions_routes
    from ui.backend.routes import document_summary as document_summary_routes
    from ui.backend.routes import llm_usage as llm_usage_routes
    from ui.backend.routes import mcp_audit as mcp_audit_routes
    from ui.backend.routes import moderation as moderation_routes
    from ui.backend.routes import ratings as ratings_routes
    from ui.backend.routes import research as research_routes
    from ui.backend.routes import testing as testing_routes
    from ui.backend.routes import toc_validator as toc_validator_routes

    app.include_router(ratings_routes.router, prefix="/ratings", tags=["ratings"])
    app.include_router(activity_routes.router, prefix="/activity", tags=["activity"])
    app.include_router(research_routes.router, prefix="/research", tags=["research"])
    app.include_router(brief_central_routes.router, tags=["brief-central"])
    app.include_router(brief_citations_routes.router, tags=["brief-citations"])
    app.include_router(brief_library_routes.router, tags=["brief-library"])
    app.include_router(brief_versions_routes.router, tags=["brief-versions"])
    app.include_router(api_keys_routes.router, prefix="/api-keys", tags=["api-keys"])
    app.include_router(mcp_audit_routes.router, prefix="/mcp-audit", tags=["mcp-audit"])
    app.include_router(llm_usage_routes.router, prefix="/llm-usage", tags=["llm-usage"])
    app.include_router(testing_routes.router, prefix="/testing", tags=["testing"])
    app.include_router(
        toc_validator_routes.router, prefix="/toc-validator", tags=["toc-validator"]
    )
    app.include_router(
        moderation_routes.router, prefix="/moderation", tags=["moderation"]
    )
    app.include_router(
        document_summary_routes.router,
        prefix="/document-summaries",
        tags=["document-summaries"],
    )
    logger.info("User module enabled (USER_MODULE=%s)", USER_MODULE_MODE)

    # Auto-promote first superuser on startup (if configured)
    _FIRST_SUPERUSER_EMAIL = os.environ.get("FIRST_SUPERUSER_EMAIL", "").strip()

    @app.on_event("startup")
    async def promote_first_superuser():
        """Auto-promote a user to superuser based on FIRST_SUPERUSER_EMAIL."""
        if not _FIRST_SUPERUSER_EMAIL:
            return
        from sqlalchemy import select
        from sqlalchemy import update as sa_update

        from ui.backend.auth.db import async_session_factory
        from ui.backend.auth.models import User

        async with async_session_factory() as session:
            result = await session.execute(
                select(User).where(User.email == _FIRST_SUPERUSER_EMAIL)
            )
            user = result.scalars().first()
            if user is None:
                logger.info(
                    "FIRST_SUPERUSER_EMAIL=%s — user not registered yet; "
                    "will be promoted on next restart after registration.",
                    _FIRST_SUPERUSER_EMAIL,
                )
                return
            if user.is_superuser:
                logger.debug(
                    "FIRST_SUPERUSER_EMAIL=%s — already a superuser.",
                    _FIRST_SUPERUSER_EMAIL,
                )
                return
            await session.execute(
                sa_update(User)
                .where(User.id == user.id)
                .values(is_superuser=True, is_verified=True)
            )
            await session.commit()
            logger.info(
                "Promoted %s to superuser (FIRST_SUPERUSER_EMAIL).",
                _FIRST_SUPERUSER_EMAIL,
            )

    # Expose USER_MODULE mode so config route can read it
    app.state.user_module_enabled = True
    app.state.user_module_mode = USER_MODULE_MODE
else:
    app.state.user_module_enabled = False
    app.state.user_module_mode = "off"

if __name__ == "__main__":
    # Host configurable for security - 0.0.0.0 for Docker, 127.0.0.1 for local dev
    host = os.environ.get("API_HOST", "127.0.0.1")
    port = int(os.environ.get("API_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)
