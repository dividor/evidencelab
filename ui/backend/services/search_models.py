import importlib
import logging
import math
import os
import re
import threading
import time
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from dotenv import load_dotenv

from pipeline.db import DENSE_VECTOR_NAME  # noqa: E402
from pipeline.db import DB_VECTORS, SUPPORTED_RERANK_MODELS, get_application_config
from pipeline.utilities.aws_bedrock_client import (
    BedrockEmbeddingClient,
    rerank_with_aws_bedrock,
)
from pipeline.utilities.azure_client import AzureEmbeddingClient  # noqa: E402
from pipeline.utilities.embedding_client import RemoteEmbeddingClient  # noqa: E402
from pipeline.utilities.google_vertex_client import (  # noqa: E402
    GoogleVertexEmbeddingClient,
)
from pipeline.utilities.openai_embedding_client import OpenAIEmbeddingClient
from ui.backend.services.azure_foundry_reranker import rerank_with_azure_foundry
from ui.backend.services.cohere_compatible_reranker import rerank_with_cohere_compatible
from ui.backend.services.google_vertex_reranker import (  # noqa: E402
    RerankerUnavailableError,
    rerank_with_google_vertex,
)

load_dotenv()

logger = logging.getLogger(__name__)

# Load search configuration
app_config = get_application_config()
search_config = app_config.get("search", {})

# Load search configuration from environment - MUST be set in .env
DENSE_MODEL = DENSE_VECTOR_NAME
SPARSE_MODEL = "Qdrant/bm25"  # TODO: Load from config if needed, or keep constant
USE_EMBEDDING_SERVER = os.getenv("USE_EMBEDDING_SERVER", "false").lower() in (
    "1",
    "true",
    "yes",
)
EMBEDDING_API_URL = os.getenv("EMBEDDING_API_URL")
MAX_DOC_ID_FILTER = int(os.getenv("SEARCH_DOC_ID_FILTER_LIMIT", "10000"))

_resolved_embedding_api_url: Optional[str] = None

# Rerank model key from config, fallback to default
RERANK_MODEL = search_config.get(
    "rerank_model", "jinaai/jina-reranker-v2-base-multilingual"
)
SEARCH_DENSE_WEIGHT = float(search_config.get("dense_weight", 1.0))

# E5 models require special prefixes for queries and passages
IS_E5_MODEL = "e5" in DENSE_MODEL.lower()

SEARCH_HNSW_EF = int(os.getenv("SEARCH_HNSW_EF", search_config.get("hnsw_ef", 128)))
SEARCH_EXACT = os.getenv(
    "SEARCH_EXACT", str(search_config.get("exact", False))
).lower() in ("1", "true", "yes")
QUANTIZATION_RESCORE = os.getenv(
    "QUANTIZATION_RESCORE", str(search_config.get("quantization_rescore", True))
).lower() in ("1", "true", "yes")
SEARCH_FETCH_LIMIT = int(os.getenv("SEARCH_FETCH_LIMIT", "50"))

# Cache models for reuse
_dense_models_cache: dict[str, Any] = {}
_dense_models_lock = threading.Lock()
_sparse_model = None
_sparse_model_lock = threading.Lock()
_rerank_models_cache: dict[str, Any] = {}
_rerank_models_lock = threading.Lock()
# Local reranking loads a model into this process and scores in-process, so
# running several at once multiplies resident memory and has OOM-killed the
# API before. Keep it at one by default.
MAX_CONCURRENT_RERANKS = int(os.environ.get("MAX_CONCURRENT_RERANKS", "1"))
_rerank_semaphore = threading.Semaphore(MAX_CONCURRENT_RERANKS)

# Degradation notes for the current search (e.g. the reranker fell back to the
# unranked order). A caller that wants them sets this to a list for the
# duration of its search; the list is shared with worker threads because
# ``run_in_threadpool`` copies the context, so appends made there are visible
# to the caller. Left unset (the UI path), notes are only logged.
search_warnings: ContextVar[Optional[List[str]]] = ContextVar(
    "search_warnings", default=None
)


def note_search_warning(message: str) -> None:
    """Record a degradation note for the current search, if anyone is collecting."""
    notes = search_warnings.get()
    if notes is not None:
        notes.append(message)


# A hosted reranker (Azure Foundry, Google Vertex) is an HTTP call: it costs
# this process a socket and some waiting, not a model's worth of memory. It
# shared the local limit above, which serialised every reranked search in
# deployments that use a hosted reranker. Bound it separately, high enough to
# overlap requests but low enough to stay inside provider rate limits.
MAX_CONCURRENT_REMOTE_RERANKS = int(
    os.environ.get("MAX_CONCURRENT_REMOTE_RERANKS", "8")
)
_remote_rerank_semaphore = threading.Semaphore(MAX_CONCURRENT_REMOTE_RERANKS)


def _normalize_embedding_url(url: str) -> str:
    if "://" not in url:
        url = f"http://{url}"
    return url.rstrip("/")


def _embedding_server_healthy(base_url: str) -> bool:
    parsed = urlparse(base_url)
    if parsed.scheme not in ("http", "https"):
        return False
    health_paths = ("/health", "/")
    for path in health_paths:
        try:
            request = Request(f"{base_url}{path}", method="GET")
            with urlopen(request, timeout=1) as response:
                if 200 <= response.status < 300:
                    return True
        except Exception:
            continue
    return False


def _reset_cached_embedding_url(env_url: Optional[str]) -> None:
    global _resolved_embedding_api_url
    if not env_url:
        return
    parsed_env_url = urlparse(_normalize_embedding_url(env_url))
    if parsed_env_url.hostname == "embedding-server":
        _resolved_embedding_api_url = None


def _build_embedding_candidates(
    env_url: Optional[str],
) -> tuple[List[str], Optional[str]]:
    candidates: List[str] = []
    port = 7997
    normalized_env_url = None

    if env_url:
        normalized_env_url = _normalize_embedding_url(env_url)
        candidates.append(normalized_env_url)
        parsed_env_url = urlparse(normalized_env_url)
        if parsed_env_url.port:
            port = parsed_env_url.port
        if parsed_env_url.hostname == "embedding-server":
            logger.warning(
                "Embedding server URL points to docker host %s; enabling host fallbacks.",
                normalized_env_url,
            )

    host_fallbacks = [
        f"http://host.docker.internal:{port}",
        f"http://localhost:{port}",
    ]
    for fallback in host_fallbacks:
        if fallback not in candidates:
            candidates.append(fallback)
    return candidates, normalized_env_url


def get_embedding_api_url() -> str:
    global _resolved_embedding_api_url

    env_url = EMBEDDING_API_URL
    _reset_cached_embedding_url(env_url)

    if _resolved_embedding_api_url:
        if _embedding_server_healthy(_resolved_embedding_api_url):
            return _resolved_embedding_api_url
        logger.warning(
            "Cached embedding server URL %s is not reachable; re-resolving.",
            _resolved_embedding_api_url,
        )
        _resolved_embedding_api_url = None

    candidates, normalized_env_url = _build_embedding_candidates(env_url)

    for candidate in candidates:
        if _embedding_server_healthy(candidate):
            _resolved_embedding_api_url = candidate
            if env_url and normalized_env_url and candidate != normalized_env_url:
                logger.warning(
                    "Embedding server at %s not reachable; falling back to %s",
                    normalized_env_url,
                    candidate,
                )
            elif not env_url:
                logger.info(
                    "Embedding server URL not set; using local server at %s",
                    candidate,
                )
            return candidate

    if env_url:
        raise RuntimeError(
            "Embedding server not reachable at any configured URL. "
            f"Tried: {', '.join(candidates)}"
        )
    raise RuntimeError(
        "EMBEDDING_API_URL must be set or a local embedding server must be running."
    )


def add_query_prefix(text: str, model_name: str = "") -> str:
    """Add 'query: ' prefix for E5 models during search."""
    # Check if 'e5' is in the model name (case insensitive)
    if "e5" in model_name.lower():
        return f"query: {text}"
    return text


def _resolve_vector_name(
    vector_name: Optional[str],
    db_vectors: Optional[Dict[str, Any]] = None,
    dense_model: Optional[str] = None,
) -> str:
    resolved_name = vector_name or dense_model or DENSE_MODEL
    vectors = db_vectors or DB_VECTORS
    if resolved_name not in vectors:
        raise ValueError(f"Unknown vector name: {resolved_name}")
    if not vectors[resolved_name].get("enabled", True):
        raise ValueError(f"Vector name disabled: {resolved_name}")
    return resolved_name


def _validate_vector_name(
    vector_name: str, db_vectors: Optional[Dict[str, Any]] = None
) -> None:
    vectors = db_vectors or DB_VECTORS
    if vector_name not in vectors:
        raise ValueError(f"Unknown vector name: {vector_name}")
    if not vectors[vector_name].get("enabled", True):
        raise ValueError(f"Vector name disabled: {vector_name}")


def _refresh_embedding_server_base_url(model: Any) -> None:
    if not hasattr(model, "base_url"):
        return
    model.base_url = get_embedding_api_url()


def _get_cached_dense_model(vector_name: str) -> Any:
    return _dense_models_cache.get(vector_name)


def _init_dense_model(vector_name: str, vec_config: Dict[str, Any]) -> Any:
    model_id = vec_config.get("model_id")
    if not model_id:
        raise ValueError(f"Missing model_id for {vector_name}")

    source = vec_config.get("source", "huggingface")
    if source == "azure_foundry":
        api_key = os.getenv("AZURE_FOUNDRY_KEY")
        endpoint = os.getenv("AZURE_FOUNDRY_ENDPOINT")
        if not api_key or not endpoint:
            raise ValueError(
                "AZURE_FOUNDRY_KEY and AZURE_FOUNDRY_ENDPOINT are required."
            )
        return AzureEmbeddingClient(
            api_key=api_key,
            endpoint=endpoint,
            deployment_name=str(model_id),
        )

    if source == "google_vertex":
        output_dimensionality = vec_config.get("output_dimensionality")
        return GoogleVertexEmbeddingClient(
            model_id=str(model_id),
            output_dimensionality=output_dimensionality,
        )

    if source == "aws_bedrock":
        return BedrockEmbeddingClient(
            model_id=str(model_id),
            dimensions=vec_config.get("size"),
            input_type="search_query",
        )

    if source == "openai":
        base_url_env = vec_config.get("base_url_env", "OPENAI_BASE_URL")
        base_url = os.getenv(base_url_env)
        if not base_url:
            raise ValueError(f"{base_url_env} is required for source 'openai'.")
        return OpenAIEmbeddingClient(
            base_url=base_url,
            model_name=str(model_id),
            api_key=os.getenv(vec_config.get("api_key_env", "OPENAI_API_KEY")),
        )

    if USE_EMBEDDING_SERVER:
        if source not in {"huggingface", "fastembed"}:
            raise ValueError(
                f"Embedding server does not support source '{source}' for {vector_name}"
            )
        client = RemoteEmbeddingClient(
            base_url=get_embedding_api_url(),
            model_name=model_id,
        )
        _refresh_embedding_server_base_url(client)
        return client

    fastembed = importlib.import_module("fastembed")
    return fastembed.TextEmbedding(model_id)


def get_dense_model(
    vector_name: Optional[str] = None,
    *,
    db_vectors: Optional[Dict[str, Any]] = None,
    cache: Optional[Dict[str, Any]] = None,
    lock: Optional[threading.Lock] = None,
    dense_model: Optional[str] = None,
):
    resolved = _resolve_vector_name(
        vector_name, db_vectors=db_vectors, dense_model=dense_model
    )
    vectors = db_vectors or DB_VECTORS
    cache = cache if cache is not None else _dense_models_cache
    lock = lock if lock is not None else _dense_models_lock
    cached = cache.get(resolved)
    if cached is not None:
        return cached
    with lock:
        cached = cache.get(resolved)
        if cached is not None:
            return cached
        vec_config = vectors[resolved]
        model = _init_dense_model(resolved, vec_config)
        cache[resolved] = model
        return model


def get_sparse_model(
    *,
    model_name: Optional[str] = None,
    cache: Optional[Any] = None,
    lock: Optional[threading.Lock] = None,
):
    model_name = model_name or SPARSE_MODEL
    cache = cache if cache is not None else _sparse_model
    lock = lock if lock is not None else _sparse_model_lock
    if cache is not None:
        return cache
    with lock:
        if _sparse_model is not None:
            return _sparse_model
        fastembed = importlib.import_module("fastembed")
        sparse_model = fastembed.SparseTextEmbedding(model_name)
        globals()["_sparse_model"] = sparse_model
        return sparse_model


def get_models(
    dense_vector_name: Optional[str] = None,
    *,
    db_vectors: Optional[Dict[str, Any]] = None,
    dense_cache: Optional[Dict[str, Any]] = None,
    dense_lock: Optional[threading.Lock] = None,
    sparse_cache: Optional[Any] = None,
    sparse_lock: Optional[threading.Lock] = None,
    dense_model: Optional[str] = None,
):
    dense_model_instance = get_dense_model(
        dense_vector_name,
        db_vectors=db_vectors,
        cache=dense_cache,
        lock=dense_lock,
        dense_model=dense_model,
    )
    sparse_model_instance = get_sparse_model(
        cache=sparse_cache, lock=sparse_lock, model_name=SPARSE_MODEL
    )
    return dense_model_instance, sparse_model_instance


def _resolve_rerank_model_name(
    model_key: Optional[str], rerank_model: Optional[str] = None
) -> str:
    if model_key:
        return model_key
    return rerank_model or RERANK_MODEL


def _get_rerank_model_config(
    model_key: Optional[str],
    supported_rerank_models: Optional[Dict[str, Any]] = None,
    rerank_model: Optional[str] = None,
) -> Dict[str, Any]:
    model_name = _resolve_rerank_model_name(model_key, rerank_model=rerank_model)
    supported = supported_rerank_models or SUPPORTED_RERANK_MODELS
    if model_name in supported:
        return supported[model_name]
    normalized = model_name.lower()
    for key, config in supported.items():
        if key.lower() == normalized:
            return config
        model_id = str(config.get("model_id", "")).lower()
        if model_id == normalized:
            return config
    return {}


def _is_azure_foundry_reranker(config: Dict[str, Any]) -> bool:
    return (
        config.get("provider") == "azure_foundry"
        or config.get("source") == "azure_foundry"
    )


def _rerank_via_vertex_with_fallback(
    query: str, documents: List[str], vertex_model_id: str
) -> Optional[List[float]]:
    """Call the Vertex reranker; return ``None`` on transient unavailability.

    On a known-transient Google outage (``RerankerUnavailableError``) this
    emits a prominent ``WARNING`` and returns ``None`` so the caller knows
    to fall back to the unranked results. Other exceptions propagate so a
    real bug isn't silently masked.
    """
    try:
        return rerank_with_google_vertex(
            query=query, documents=documents, model_id=vertex_model_id
        )
    except RerankerUnavailableError as exc:
        bar = "=" * 72
        logger.warning(
            "%s\nVERTEX RERANKER UNAVAILABLE — falling back to no-rerank.\n"
            "  reason : %s\n"
            "  query  : %r\n"
            "  docs   : %d (returned in original score order)\n"
            "  model  : %s\n"
            "If this persists, switch the model combo's rerank_model to a "
            "non-Vertex option (e.g. jinaai/jina-reranker-v2-base-multilingual) "
            "or disable rerank, and check GCP status for Discovery Engine.\n"
            "%s",
            bar,
            exc,
            query,
            len(documents),
            vertex_model_id,
            bar,
        )
        return None


def _rerank_via_cohere_compatible_with_fallback(
    query: str,
    documents: List[str],
    model_id: str,
    config: Dict[str, Any],
) -> Optional[List[float]]:
    """Call a Cohere-compatible reranker; ``None`` on transient unavailability.

    Mirrors the Vertex behaviour: a transient failure (HTTP 429/5xx, network
    error, timeout) logs a warning and returns ``None`` so the caller falls
    back to the unranked results. Other errors propagate.
    """
    try:
        return rerank_with_cohere_compatible(
            query=query, documents=documents, model_id=model_id, config=config
        )
    except RerankerUnavailableError as exc:
        logger.warning(
            "Cohere-compatible reranker unavailable (%s); falling back to "
            "no-rerank for %d documents (model %s).",
            exc,
            len(documents),
            model_id,
        )
        return None


def _compute_rerank_scores(
    query: str,
    documents: List[str],
    rerank_model: Optional[str],
    rerank_config: Dict[str, Any],
    model_name: str,
    supported_rerank_models: Optional[Dict[str, Any]],
    rerank_model_loader: Optional[Any],
) -> Optional[List[float]]:
    """Run the appropriate reranker and return per-document scores.

    Returns ``None`` when the chosen backend has signalled a transient
    unavailability (e.g. Vertex 503), telling the caller to skip the
    rerank step and return the original result order untouched. Other
    backends raise on failure so genuine bugs aren't silently swallowed.
    """
    if _is_azure_foundry_reranker(rerank_config):
        deployment = rerank_config.get("model_id", model_name)
        with _remote_rerank_semaphore:
            return rerank_with_azure_foundry(
                query=query,
                documents=documents,
                deployment=deployment,
                config=rerank_config,
            )
    if _is_google_vertex_reranker(rerank_config):
        vertex_model_id = rerank_config.get("model_id", model_name)
        with _remote_rerank_semaphore:
            return _rerank_via_vertex_with_fallback(query, documents, vertex_model_id)
    if _is_aws_bedrock_reranker(rerank_config):
        with _remote_rerank_semaphore:
            return rerank_with_aws_bedrock(
                query=query,
                documents=documents,
                model_id=rerank_config.get("model_id", model_name),
                region=rerank_config.get("region"),
            )
    if _is_cohere_compatible_reranker(rerank_config):
        with _remote_rerank_semaphore:
            return _rerank_via_cohere_compatible_with_fallback(
                query,
                documents,
                rerank_config.get("model_id", model_name),
                rerank_config,
            )
    if rerank_model_loader is not None:
        reranker = rerank_model_loader(rerank_model)
    else:
        reranker = get_rerank_model(
            rerank_model, supported_rerank_models=supported_rerank_models
        )
    with _rerank_semaphore:
        return list(reranker.rerank(query, documents))


def _is_google_vertex_reranker(config: Dict[str, Any]) -> bool:
    return (
        config.get("provider") == "google_vertex"
        or config.get("source") == "google_vertex"
    )


def _is_aws_bedrock_reranker(config: Dict[str, Any]) -> bool:
    return config.get("provider") == "aws_bedrock"


def _is_cohere_compatible_reranker(config: Dict[str, Any]) -> bool:
    return config.get("provider") == "cohere_compatible"


def get_rerank_model(
    model_key: Optional[str] = None,
    *,
    supported_rerank_models: Optional[Dict[str, Any]] = None,
    cache: Optional[Dict[str, Any]] = None,
    lock: Optional[threading.Lock] = None,
    rerank_model: Optional[str] = None,
):
    model_name = _resolve_rerank_model_name(model_key, rerank_model=rerank_model)
    supported = supported_rerank_models or SUPPORTED_RERANK_MODELS
    cache = cache if cache is not None else _rerank_models_cache
    lock = lock if lock is not None else _rerank_models_lock
    cached = cache.get(model_name)
    if cached is not None:
        return cached

    with lock:
        cached = cache.get(model_name)
        if cached is not None:
            return cached

        rerank_config = _get_rerank_model_config(
            model_name, supported_rerank_models=supported, rerank_model=rerank_model
        )
        if supported and model_name not in supported:
            raise ValueError(f"Unknown rerank model: {model_name}")
        if _is_azure_foundry_reranker(rerank_config):
            model = {"type": "azure_foundry", "config": rerank_config}
        elif _is_google_vertex_reranker(rerank_config):
            model = {"type": "google_vertex", "config": rerank_config}
        elif _is_aws_bedrock_reranker(rerank_config):
            model = {"type": "aws_bedrock", "config": rerank_config}
        elif _is_cohere_compatible_reranker(rerank_config):
            model = {"type": "cohere_compatible", "config": rerank_config}
        else:
            cross_encoder_module = importlib.import_module(
                "fastembed.rerank.cross_encoder"
            )
            model_id = rerank_config.get("model_id", model_name)
            model = cross_encoder_module.TextCrossEncoder(model_name=model_id)

        cache[model_name] = model
        return model


def rerank_results(
    query: str,
    results: List[Any],
    rerank_model: Optional[str] = None,
    limit: Optional[int] = None,
    chunk_cache: Optional[Dict[str, Dict[str, Any]]] = None,
    max_rerank_candidates: int = 0,
    supported_rerank_models: Optional[Dict[str, Any]] = None,
    rerank_model_loader: Optional[Any] = None,
) -> List[Any]:
    if not results:
        return results

    t_rerank_start = time.time()
    if max_rerank_candidates <= 0:
        max_rerank_candidates = len(results)
    candidates_to_rerank = results[:max_rerank_candidates]
    remaining_results = results[max_rerank_candidates:]

    # Extract text for reranking
    t_rerank_prepare_start = time.time()
    documents = []
    for result in candidates_to_rerank:
        chunk_payload = (
            chunk_cache.get(str(result.id))
            if chunk_cache and result.id is not None
            else None
        )
        chunk_text = (
            chunk_payload.get("sys_text")
            if chunk_payload and chunk_payload.get("sys_text")
            else result.payload.get("text")
        )
        if chunk_text:
            documents.append(chunk_text)
        else:
            documents.append("")
    t_rerank_prepare_end = time.time()
    logger.info(
        "[TIMING] rerank prepare_docs: %.3fs (%s docs)",
        t_rerank_prepare_end - t_rerank_prepare_start,
        len(documents),
    )

    model_name = _resolve_rerank_model_name(rerank_model)
    logger.info(
        "Reranking %s results with %s (max_concurrent=%s)...",
        len(documents),
        model_name,
        MAX_CONCURRENT_RERANKS,
    )
    rerank_config = _get_rerank_model_config(
        rerank_model, supported_rerank_models=supported_rerank_models
    )
    t_rerank_infer_start = time.time()
    rerank_scores = _compute_rerank_scores(
        query=query,
        documents=documents,
        rerank_model=rerank_model,
        rerank_config=rerank_config,
        model_name=model_name,
        supported_rerank_models=supported_rerank_models,
        rerank_model_loader=rerank_model_loader,
    )
    if rerank_scores is None:
        # Reranker signalled transient unavailability — return the original
        # result order rather than 500-ing the search route.
        note_search_warning(
            f"Reranker {model_name} unavailable; {len(documents)} results "
            "returned in original (unreranked) order"
        )
        return results
    t_rerank_infer_end = time.time()
    logger.info(
        "[TIMING] rerank inference: %.3fs (%s docs)",
        t_rerank_infer_end - t_rerank_infer_start,
        len(documents),
    )

    # Combine results with rerank scores (rerank returns raw float scores)
    results_with_scores = list(zip(candidates_to_rerank, rerank_scores))

    # Sort by rerank score (descending)
    results_with_scores.sort(key=lambda x: x[1], reverse=True)

    # Update scores and return
    reranked_results = []
    for result, rerank_score in results_with_scores:
        # Update the score to reflect the rerank score
        result.score = rerank_score
        reranked_results.append(result)

    # Add remaining results (not reranked) at the end
    reranked_results.extend(remaining_results)

    # Apply limit if specified
    if limit is not None:
        reranked_results = reranked_results[:limit]

    t_rerank_end = time.time()
    logger.info(
        "[TIMING] rerank total: %.3fs (%s results)",
        t_rerank_end - t_rerank_start,
        len(reranked_results),
    )
    logger.info(f"✓ Reranking complete, returning {len(reranked_results)} results")
    return reranked_results


def apply_recency_boost(
    results: List[Any],
    recency_weight: float = 0.15,
    scale_days: int = 365,
) -> List[Any]:
    """
    Apply recency boosting to search results based on publication date.

    Uses Gaussian decay function where:
    - Documents from this year (or last year) get maximum boost (1.0)
    - Older documents decay exponentially based on scale_days

    The decay is calculated from the *end* of the publication year, so:
    - 2025 reports: full boost (current year)
    - 2024 reports: full boost (less than 1 year old)
    - 2023 reports: partial boost (decaying based on scale)

    The final score is: (1 - recency_weight) * original_score + recency_weight * recency_factor

    Args:
        results: List of Qdrant ScoredPoint objects
        recency_weight: How much to weight recency vs relevance (0.0-1.0).
                        Default 0.15 = 15% recency, 85% relevance
        scale_days: Days for decay to reach ~37% of max boost.
                    Default 365 = 1 year scale (so reports 1+ years old start decaying)

    Returns:
        Reordered list with adjusted scores
    """
    if not results:
        return results

    # Use current date as reference point
    now = datetime.now()
    now_unix = int(now.timestamp())
    scale_seconds = scale_days * 24 * 60 * 60

    # Calculate recency-adjusted scores
    scored_results = []
    for result in results:
        original_score = result.score
        published_unix = result.payload.get("published_date_unix")
        pub_year = None
        if published_unix is not None:
            pub_year = datetime.fromtimestamp(published_unix).year
        else:
            raw_year = result.payload.get("map_published_year")
            if raw_year:
                try:
                    pub_year = int(str(raw_year)[:4])
                except (ValueError, TypeError):
                    pass

        if pub_year is None:
            # No publication date - use neutral factor
            recency_factor = 0.5
        else:
            pub_year_end_unix = int(datetime(pub_year, 12, 31).timestamp())
            age_seconds = max(0, now_unix - pub_year_end_unix)
            recency_factor = math.exp(-0.5 * (age_seconds / scale_seconds) ** 2)

        # Combine original score with recency factor
        # Normalize recency_factor to similar scale as score (scores are typically 0-1)
        adjusted_score = (
            1 - recency_weight
        ) * original_score + recency_weight * recency_factor

        scored_results.append((result, adjusted_score, original_score, recency_factor))

    # Sort by adjusted score (descending)
    scored_results.sort(key=lambda x: x[1], reverse=True)

    # Update scores and return
    reordered_results = []
    for result, adjusted_score, original_score, recency_factor in scored_results:
        result.score = adjusted_score
        # Store original score and recency factor in payload for transparency
        result.payload["_original_score"] = original_score
        result.payload["_recency_factor"] = recency_factor
        reordered_results.append(result)

    logger.info(
        f"✓ Applied recency boost (weight={recency_weight}, scale={scale_days}d) "
        f"to {len(results)} results"
    )
    return reordered_results


def _detect_field_values_in_query(
    query: str, known_values: List[str], min_length: int = 3
) -> List[str]:
    """Detect which known field values appear in the query.

    Uses case-insensitive word-boundary matching with longest-first ordering
    to handle multi-word values like "South Sudan" before "Sudan".
    Skips values shorter than min_length to avoid false positives.
    """
    query_lower = query.lower()
    # Sort by length descending so "South Sudan" matches before "Sudan"
    sorted_values = sorted(known_values, key=len, reverse=True)
    matched = []
    for value in sorted_values:
        if len(value) < min_length:
            continue
        # Use word boundaries to avoid partial matches
        pattern = r"\b" + re.escape(value.lower()) + r"\b"
        if re.search(pattern, query_lower):
            matched.append(value)
            # Remove matched value from query to avoid double-matching
            query_lower = re.sub(pattern, " ", query_lower)
    return matched


def _split_field_value(value: str | list[str]) -> List[str]:
    """Keep array entries intact and split legacy comma-separated strings."""
    entries = value if isinstance(value, list) else re.split("[,;]", value)
    return [entry.strip() for entry in entries if entry.strip()]


_FIELD_ACCESSORS = {
    "organization": lambda r: r.organization or "",
    "country": lambda r: r.metadata.get("map_country", "") or "",
}


def _build_text_patterns(
    detected: Dict[str, List[str]],
) -> Dict[str, List[re.Pattern]]:
    """Pre-compile word-boundary regex patterns for text content matching."""
    return {
        field: [re.compile(r"\b" + re.escape(v) + r"\b", re.IGNORECASE) for v in vals]
        for field, vals in detected.items()
    }


def _compute_boost_multiplier(
    result: Any,
    detected: Dict[str, List[str]],
    boost_fields: Dict[str, float],
    text_patterns: Dict[str, List[re.Pattern]],
) -> float:
    """Compute the boost multiplier for a single result."""
    multiplier = 1.0
    for field, matched_values in detected.items():
        weight = boost_fields[field]
        accessor = _FIELD_ACCESSORS.get(
            field, lambda r, f=field: r.metadata.get(f"map_{f}", "") or ""
        )
        raw_value = accessor(result)
        result_values = [v.lower() for v in _split_field_value(raw_value)]

        if any(rv in matched_values for rv in result_values):
            multiplier += weight
        else:
            text_to_check = (result.text or "") + " " + (result.title or "")
            if any(p.search(text_to_check) for p in text_patterns[field]):
                multiplier += weight
    return multiplier


def _detect_boost_fields(
    query: str, boost_fields: Dict[str, float], known_values: Dict[str, List[str]]
) -> Dict[str, List[str]]:
    """Detect which known field values appear in the query."""
    detected: Dict[str, List[str]] = {}
    for field, weight in boost_fields.items():
        if field not in known_values or weight <= 0:
            continue
        matches = _detect_field_values_in_query(query, known_values[field])
        if matches:
            detected[field] = [m.lower() for m in matches]
    return detected


def exclusive_candidate_filters(query, boost_fields, known_values):
    """Find stored facet values matching the exclusive terms in a research query."""
    exclusive = {field: weight for field, weight in boost_fields.items() if weight >= 1}
    detected = _detect_boost_fields(query, exclusive, known_values)
    return {
        field: [
            value
            for value in known_values[field]
            if any(part.lower() in matches for part in _split_field_value(value))
        ]
        for field, matches in detected.items()
    }


def _result_matches_field(result, field, detected_vals, text_patterns):
    """Check if a result matches detected values for a field (metadata or text)."""
    accessor = _FIELD_ACCESSORS.get(
        field, lambda r, f=field: r.metadata.get(f"map_{f}", "") or ""
    )
    raw_value = accessor(result)
    result_vals = [v.lower() for v in _split_field_value(raw_value)]
    if any(rv in detected_vals for rv in result_vals):
        return True
    text = (result.text or "") + " " + (result.title or "")
    return any(p.search(text) for p in text_patterns.get(field, []))


def _passes_exclusive_filter(result, exclusive_fields, detected, text_patterns):
    """Return True if result matches ALL exclusive fields (metadata or text)."""
    for field in exclusive_fields:
        if not _result_matches_field(result, field, detected[field], text_patterns):
            return False
    return True


def apply_field_boost(
    results: List[Any],
    query: str,
    boost_fields: Dict[str, float],
    known_values: Dict[str, List[str]],
) -> List[Any]:
    """Apply field-based boosting to search results.

    Detects field values (e.g., country names, organizations) mentioned in the
    query and boosts matching results. Fields with weight >= 1.0 act as hard
    filters, excluding results that don't match in metadata or text content.

    Score formula: score * (1 + sum_of_matching_weights)
    e.g. with country=0.5 and org=0.5, a result matching both gets score * 2.0,
    matching one gets score * 1.5, matching none stays at score * 1.0.
    """
    if not results or not boost_fields or not query.strip():
        return results

    detected = _detect_boost_fields(query, boost_fields, known_values)
    if not detected:
        return results

    text_patterns = _build_text_patterns(detected)
    exclusive_fields = {
        f for f, w in boost_fields.items() if w >= 1.0 and f in detected
    }

    filtered_results = []
    excluded_count = 0
    for result in results:
        multiplier = _compute_boost_multiplier(
            result, detected, boost_fields, text_patterns
        )
        if exclusive_fields and not _passes_exclusive_filter(
            result, exclusive_fields, detected, text_patterns
        ):
            excluded_count += 1
            continue
        if multiplier > 1.0:
            result.metadata["_field_boost_multiplier"] = multiplier
            result.metadata["_pre_field_boost_score"] = result.score
            if result.score >= 0:
                result.score = result.score * multiplier
            else:
                result.score = result.score + abs(result.score) * (multiplier - 1.0)
        filtered_results.append(result)

    filtered_results.sort(key=lambda r: r.score, reverse=True)

    boosted_fields = ", ".join(f"{f}={boost_fields[f]}" for f in detected.keys())
    detected_str = ", ".join(f"{f}={vals}" for f, vals in detected.items())
    exc_msg = f", excluded={excluded_count}" if excluded_count else ""
    logger.info(
        f"✓ Applied field boost ({boosted_fields}) "
        f"detected=[{detected_str}] to {len(filtered_results)} results{exc_msg}"
    )
    return filtered_results
