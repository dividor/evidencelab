import asyncio
import os
import time
from typing import Annotated, Any, Dict, List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from qdrant_client.http import models as qmodels

from pipeline.db import (
    get_default_filter_fields,
    get_src_field_mapping,
    get_taxonomy_filter_fields,
    resolve_data_source,
)
from pipeline.utilities.text_cleaning import clean_text
from ui.backend.auth.optional_user import optional_session, resolve_optional_user
from ui.backend.routes.highlight import infer_paragraphs_from_bboxes
from ui.backend.schemas import Facets, FacetValue, SearchResponse, SearchResult
from ui.backend.services.llm_choice import EMBEDDING, user_group_choice
from ui.backend.services.result_shape import ResultShape
from ui.backend.services.search import (
    get_search_facets,
    scroll_filtered_chunks,
    search_chunks,
    search_facet_values,
    search_titles,
)
from ui.backend.services.search_models import apply_field_boost
from ui.backend.utils.app_limits import get_rate_limits, get_search_max_limit, limiter
from ui.backend.utils.app_state import get_db_for_source, get_pg_for_source, logger
from ui.backend.utils.document_utils import (
    map_core_field_to_storage,
    normalize_document_payload,
)
from ui.backend.utils.errors import server_error, value_error_detail
from ui.backend.utils.facet_helpers import (
    build_facets_from_db,
    doc_ids_from_pg_field,
    doc_ids_from_pg_jsonb,
)
from ui.backend.utils.filter_helpers import (
    add_dynamic_filters,
    build_core_filters_from_params,
    build_needed_fields,
    collect_range_bounds,
    expand_multivalue_filters,
    normalize_language_filter,
    resolve_storage_field,
    split_filter_values,
)

RATE_LIMIT_SEARCH, RATE_LIMIT_DEFAULT, RATE_LIMIT_AI = get_rate_limits()
SEARCH_MAX_LIMIT = get_search_max_limit()
MAX_CONCURRENT_SEARCHES = int(os.environ.get("MAX_CONCURRENT_SEARCHES", "8"))
search_semaphore = asyncio.Semaphore(MAX_CONCURRENT_SEARCHES)
router = APIRouter()


# Sentinel doc_id that matches no document. Used when a document-level filter
# resolves to an empty set, so the filter yields zero results rather than being
# silently dropped (which would return everything).
_NO_MATCH_DOC_ID = "00000000-0000-0000-0000-000000000000"


def _intersect_doc_id_filter(core_filters: Dict[str, Any], doc_ids: List[str]) -> None:
    """AND a doc_id constraint into ``core_filters``, intersecting any existing one.

    Multiple document-level filters (e.g. region and language) each resolve to a
    set of doc_ids; intersecting them makes the filters combine with AND. An
    empty result collapses to ``_NO_MATCH_DOC_ID`` so no chunks are returned.
    """
    new_ids = {str(d) for d in doc_ids if d}
    existing = core_filters.get("doc_id")
    if existing is not None:
        existing_ids = {d for d in str(existing).split(",") if d}
        new_ids &= existing_ids
    core_filters["doc_id"] = ",".join(sorted(new_ids)) if new_ids else _NO_MATCH_DOC_ID


def _convert_language_to_doc_ids(core_filters: Dict[str, Any], pg) -> None:
    """Replace language filter with a doc_id filter (language is not on chunks).

    The resolved doc_ids are intersected with any existing doc_id constraint so
    document-level filters combine with AND, and a language that matches no
    document pins the sentinel id so the search returns nothing instead of
    silently dropping the filter.
    """
    lang = core_filters.pop("language", None)
    if not lang:
        return
    lang_code = normalize_language_filter(lang)
    if not lang_code:
        return
    doc_ids = pg.fetch_doc_ids_by_language(lang_code.split(","))
    _intersect_doc_id_filter(core_filters, doc_ids)


def _convert_region_to_doc_ids(core_filters: Dict[str, Any], pg) -> None:
    """Replace region filter with a doc_id filter (region is doc-level only).

    Region metadata lives only on documents, not chunks, so a region selection
    is resolved to its matching documents and applied as a doc_id constraint on
    the chunk search. The constraint is intersected with any existing doc_id
    filter (e.g. from a language filter) so document-level filters combine
    with AND.
    """
    region = core_filters.pop("region", None)
    if not region:
        return
    selection = ",".join(region) if isinstance(region, list) else region
    doc_ids = pg.fetch_doc_ids_by_region(selection)
    _intersect_doc_id_filter(core_filters, doc_ids)


def _resolve_pg_filter_fields(core_filters: Dict[str, Any], pg, source: str) -> None:
    """Resolve filter fields whose data lives in PostgreSQL — not the Qdrant
    document payload — to a ``doc_id`` constraint.

    Document search (used by Heatmapper's attribute mode) filters the Qdrant
    document collection, but several filterable fields are faceted from
    PostgreSQL: ``language`` (the ``sys_language`` column) and ``src_*`` fields
    (the ``src_doc_raw_metadata`` JSONB). Filtering those against the Qdrant
    payload returns wrong/zero counts, so resolve each to its matching doc_ids
    here — the same source the facet counts come from — and AND them together.
    ``region`` is resolved the same way as in chunk search: its payload value is
    a ``"; "``-joined string and region names contain commas, so only the
    PostgreSQL containment lookup handles multi-region documents and
    multi-select correctly. Qdrant-resident fields (document_type,
    published_year, organization, country, …) are left in ``core_filters`` as
    payload filters.
    """
    language = core_filters.pop("language", None)
    if language:
        _intersect_doc_id_filter(
            core_filters,
            doc_ids_from_pg_field(pg, "sys_language", str(language).split(",")),
        )

    _convert_region_to_doc_ids(core_filters, pg)
    _convert_src_fields_to_doc_ids(core_filters, pg, source)


def _resolve_chunk_search_filters(
    core_filters: Dict[str, Any], db, pg, source: str
) -> None:
    """Resolve document-level filters for the chunk search, in place.

    Language, region and ``src_*`` fields are doc-level only (``src_*`` is only
    sparsely stamped onto chunks); each becomes a doc_id constraint so they
    intersect (AND) instead of dropping documents whose chunks lack the value.
    Multi-valued payload fields are then expanded to their "; "-joined forms.
    Every step queries PostgreSQL or Qdrant synchronously, so the routes call
    this through ``run_in_threadpool`` to keep the event loop free.
    """
    _convert_language_to_doc_ids(core_filters, pg)
    _convert_region_to_doc_ids(core_filters, pg)
    _convert_src_fields_to_doc_ids(core_filters, pg, source)
    expand_multivalue_filters(db, core_filters, source)


def _resolve_docsearch_filters(
    core_filters: Dict[str, Any], db, pg, source: str
) -> None:
    """Resolve document search filters, in place (blocking; see
    :func:`_resolve_chunk_search_filters`)."""
    _resolve_pg_filter_fields(core_filters, pg, source)
    expand_multivalue_filters(db, core_filters, source)


def _convert_src_fields_to_doc_ids(
    core_filters: Dict[str, Any], pg, source: str
) -> None:
    """Resolve ``src_*`` filters to a ``doc_id`` constraint.

    ``src_*`` field values live in the ``docs.src_doc_raw_metadata`` JSONB, not on
    chunks nor in the Qdrant document payload (they are only sparsely stamped onto
    chunks, so a chunk/payload filter silently drops most matching documents). Both
    chunk search (``/search``) and document search (``/docsearch``) must therefore
    resolve them to the matching doc_ids — the same source the facet counts come
    from — and AND them with any existing doc_id constraint.
    """
    src_field_mapping = get_src_field_mapping(source) or {}
    for core_field in list(core_filters.keys()):
        if not core_field.startswith("src_"):
            continue
        raw_key = src_field_mapping.get(core_field)
        if not raw_key:
            continue
        selection = core_filters.pop(core_field)
        values = (
            selection
            if isinstance(selection, list)
            else [v.strip() for v in selection.split(",") if v.strip()]
        )
        _intersect_doc_id_filter(
            core_filters, doc_ids_from_pg_jsonb(pg, raw_key, values)
        )


def _build_core_filters(
    organization: Optional[str],
    title: Optional[str],
    published_year: Optional[str],
    document_type: Optional[str],
    country: Optional[str],
    language: Optional[str],
) -> Dict[str, Any]:
    return {
        k: v
        for k, v in {
            "organization": organization,
            "title": title,
            "published_year": published_year,
            "document_type": document_type,
            "country": country,
            "language": normalize_language_filter(language),
        }.items()
        if v is not None
    }


def _parse_section_types(section_types: Optional[str]) -> Optional[List[str]]:
    if not section_types:
        return None
    items = [s.strip() for s in section_types.split(",") if s.strip()]
    return items or None


async def _run_search_chunks(
    query: str,
    *,
    limit: int,
    dense_weight: Optional[float],
    db,
    filters: Optional[Dict[str, Any]],
    rerank: bool,
    recency_boost: bool,
    recency_weight: float,
    recency_scale_days: int,
    section_types: Optional[List[str]],
    keyword_boost_short_queries: bool,
    min_chunk_size: int,
    dense_model: Optional[str],
    rerank_model: Optional[str],
    max_rerank_candidates: int = 0,
    wide_search: bool = False,
    wide_group_size: int = 5,
    wide_limit: int = 20,
):
    t0 = time.time()
    async with search_semaphore:
        results = await run_in_threadpool(
            search_chunks,
            query,
            limit=limit,
            dense_weight=dense_weight,
            db=db,
            filters=filters if filters else None,
            rerank=rerank,
            recency_boost=recency_boost,
            recency_weight=recency_weight,
            recency_scale_days=recency_scale_days,
            section_types=section_types,
            keyword_boost_short_queries=keyword_boost_short_queries,
            min_chunk_size=min_chunk_size,
            dense_model=dense_model,
            rerank_model=rerank_model,
            max_rerank_candidates=max_rerank_candidates,
            wide_search=wide_search,
            wide_group_size=wide_group_size,
            wide_limit=wide_limit,
        )
    t1 = time.time()
    logger.info(
        "[TIMING] search_chunks: %.3fs (section_types=%s)",
        t1 - t0,
        section_types,
    )
    return results


def _build_doc_cache(pg, results) -> Dict[str, Any]:
    # Collect unique document IDs from Qdrant results, then fetch full payloads from PG.
    doc_ids = list(
        set(
            str(result.payload.get("doc_id") or result.payload.get("sys_doc_id"))
            for result in results
            if result.payload.get("doc_id") or result.payload.get("sys_doc_id")
        )
    )
    if not doc_ids:
        return {}
    return pg.fetch_docs(doc_ids)


def _build_chunk_cache(pg, results) -> Dict[str, Any]:
    # Fetch chunk-level payloads (text, headings, bbox, elements) from PG.
    chunk_ids = list({str(result.id) for result in results if result.id is not None})
    if not chunk_ids:
        return {}
    return pg.fetch_chunks(chunk_ids)


def _normalize_heading_items(raw_items: Any) -> List[str]:
    if raw_items is None:
        return []
    if isinstance(raw_items, str):
        return [raw_items]
    if isinstance(raw_items, list):
        items: List[str] = []
        for item in raw_items:
            if isinstance(item, dict):
                text = (
                    item.get("text")
                    or item.get("title")
                    or item.get("heading")
                    or item.get("name")
                )
                if text:
                    items.append(str(text))
            else:
                items.append(str(item))
        return items
    return [str(raw_items)]


def _build_heading_candidates(chunk_payload: Dict[str, Any]) -> List[str]:
    candidates = []
    items = _normalize_heading_items(chunk_payload.get("sys_headings"))
    if items:
        candidates.append(" > ".join([item for item in items if item]))
    return [candidate for candidate in candidates if candidate]


def _strip_heading_row(text: str, chunk_payload: Dict[str, Any]) -> str:
    if not text:
        return text
    lines = text.splitlines()
    first_line_index = None
    for i, line in enumerate(lines):
        if line.strip():
            first_line_index = i
            break
    if first_line_index is None:
        return text
    first_line = lines[first_line_index]
    normalized_line = first_line.strip().strip("-").strip()
    candidates = _build_heading_candidates(chunk_payload)
    normalized_line_lower = normalized_line.lower()
    matches_heading = any(
        normalized_line_lower == candidate.lower() for candidate in candidates
    )
    if not matches_heading:
        raw_line = first_line.strip()
        if raw_line.startswith("--") and raw_line.endswith("--") and " > " in raw_line:
            matches_heading = True
    if not matches_heading:
        return text
    lines.pop(first_line_index)
    if first_line_index < len(lines) and not lines[first_line_index].strip():
        lines.pop(first_line_index)
    return "\n".join(lines).lstrip("\n")


def _deduplicate_results(results: List[SearchResult]) -> List[SearchResult]:
    """
    Remove results with identical text across different documents.
    When duplicates are found, keep the one from the most recently published
    document (highest year). Ties broken by higher search score.
    """
    if not results:
        return results

    seen: dict[str, SearchResult] = {}
    for result in results:
        key = result.text.strip()
        existing = seen.get(key)
        if existing is None:
            seen[key] = result
        else:
            existing_year = int(existing.year or "0")
            result_year = int(result.year or "0")
            if result_year > existing_year or (
                result_year == existing_year and result.score > existing.score
            ):
                seen[key] = result

    deduped = list(seen.values())
    removed = len(results) - len(deduped)
    if removed > 0:
        logger.info(
            "[DEDUPLICATE] Removed %d duplicate results (%d -> %d)",
            removed,
            len(results),
            len(deduped),
        )
    return deduped


def _apply_auto_min_score_filter(results: List[SearchResult]) -> List[SearchResult]:
    """
    Filter results by calculating 30th percentile threshold.
    Results below this threshold are filtered out.
    """
    if not results:
        return results

    scores = [r.score for r in results if r.score is not None]
    if not scores:
        return results

    # Calculate 30th percentile
    sorted_scores = sorted(scores)
    percentile_index = int(len(sorted_scores) * 0.3)
    if percentile_index >= len(sorted_scores):
        percentile_index = len(sorted_scores) - 1
    threshold = sorted_scores[percentile_index]

    # Filter results
    filtered = [r for r in results if r.score is not None and r.score >= threshold]
    logger.info(
        "[AUTO_MIN_SCORE] 30th percentile threshold: %.6f, filtered %d/%d results",
        threshold,
        len(results) - len(filtered),
        len(results),
    )
    return filtered


def _build_search_results(
    results,
    doc_cache,
    chunk_cache,
    data_source: Optional[str],
    limit: int,
    min_chunk_size: int,
    shape: ResultShape,
):
    # Build SearchResult objects from Qdrant results joined with doc/chunk metadata.
    # Skips results whose doc is missing from cache or whose text is too short.
    # ``shape`` decides which document fields and chunk-level data each carries.
    filtered_results = []
    for result in results:
        doc_id_raw = result.payload.get("doc_id") or result.payload.get("sys_doc_id")
        doc_id: Optional[str] = str(doc_id_raw) if doc_id_raw is not None else None
        if doc_id not in doc_cache:
            continue
        assert doc_id is not None
        doc = doc_cache[doc_id]
        normalized_doc = normalize_document_payload(doc)

        chunk_payload = chunk_cache.get(str(result.id), {})
        chunk_text = clean_text(
            chunk_payload.get("sys_text") or result.payload.get("sys_text", "")
        )
        chunk_bboxes = chunk_payload.get("sys_bbox", [])
        formatted_text = infer_paragraphs_from_bboxes(
            chunk_text.replace("\n", "\n\n"), chunk_bboxes
        )
        display_text = _strip_heading_row(formatted_text, chunk_payload)
        if min_chunk_size > 0 and len(clean_text(display_text)) < min_chunk_size:
            continue

        filtered_results.append(
            SearchResult(
                id=str(result.id),
                chunk_id=str(result.id),
                doc_id=doc_id,
                document_title=clean_text(normalized_doc.get("title", "Unknown")),
                data_source=doc.get("data_source", data_source),
                text=display_text,
                page_num=(
                    chunk_payload.get("sys_page_num")
                    if chunk_payload.get("sys_page_num") is not None
                    else 0
                ),
                headings=chunk_payload.get("sys_headings") or [],
                section_type=(
                    chunk_payload.get("tag_section_type")
                    or result.payload.get("tag_section_type")
                ),
                score=result.score,
                item_types=chunk_payload.get("sys_item_types"),
                **shape.chunk_fields(
                    {
                        "chunk_elements": chunk_payload.get("sys_chunk_elements"),
                        "bbox": chunk_bboxes,
                        "elements": chunk_payload.get("sys_elements"),
                        "table_data": chunk_payload.get("sys_table_data"),
                        "tables": chunk_payload.get("sys_tables"),
                        "images": chunk_payload.get("sys_images"),
                    }
                ),
                title=clean_text(normalized_doc.get("title", "Unknown")),
                organization=normalized_doc.get("organization"),
                year=(
                    str(normalized_doc.get("published_year"))
                    if normalized_doc.get("published_year") is not None
                    else None
                ),
                language=normalized_doc.get("language"),
                metadata=shape.metadata(normalized_doc),
            )
        )

        if len(filtered_results) >= limit:
            break

    return filtered_results


def _filter_match(value: Any) -> Union[qmodels.MatchAny, qmodels.MatchValue]:
    """Qdrant match for a filter value: ``MatchAny`` when the value is a list or
    a comma-joined multi-select (values OR within a field), else ``MatchValue``.
    """
    if isinstance(value, (list, tuple, set)):
        return qmodels.MatchAny(any=[str(item) for item in value])
    multi_values = split_filter_values(value)
    if multi_values:
        return qmodels.MatchAny(any=multi_values)
    return qmodels.MatchValue(value=value)


def _build_facet_filter(core_filters: Dict[str, Any], data_source: Optional[str]):
    """Build a Qdrant filter from core filter fields for restricting facet counts."""
    facet_conditions: List[qmodels.Condition] = []

    for core_field, value in core_filters.items():
        if not value or core_field.endswith("_min") or core_field.endswith("_max"):
            continue
        storage_field = resolve_storage_field(core_field, data_source)
        if core_field == "published_year" and not isinstance(value, (list, tuple, set)):
            value = str(value)
        facet_conditions.append(
            qmodels.FieldCondition(key=storage_field, match=_filter_match(value))
        )

    for sf, bounds in collect_range_bounds(core_filters, data_source).items():
        facet_conditions.append(
            qmodels.FieldCondition(key=sf, range=qmodels.Range(**bounds))
        )

    return qmodels.Filter(must=facet_conditions) if facet_conditions else None


@router.get("/search/titles")
@limiter.limit(RATE_LIMIT_SEARCH)
def perform_title_search(
    request: Request,
    q: str = Query(..., min_length=1, description="Search query string"),
    limit: int = 50,
    dense_weight: Optional[float] = None,
    data_source: str = Query("uneg", description="Data source to search"),
    model: Optional[str] = Query(None, description="Embedding model to use"),
    # Accept filter params dynamically
    organization: Optional[str] = Query(None),
    published_year: Optional[str] = Query(None),
    country: Optional[str] = Query(None),
):
    """
    Search specifically for document titles using hybrid search.
    Returns matching document metadata.
    """
    # Declared sync on purpose: the body uses the synchronous Postgres and
    # Qdrant clients, so FastAPI runs it in the threadpool instead of
    # holding the event loop and stalling every other request.
    filters = {
        "organization": organization,
        "published_year": published_year,
        "country": country,
    }
    # Remove None values
    filters = {k: v for k, v in filters.items() if v is not None}

    try:
        # Get DB for source
        db = get_db_for_source(data_source)

        # Perform search using shared logic
        results = search_titles(
            query=q,
            limit=limit,
            dense_weight=dense_weight,
            db=db,
            filters=filters,
            dense_model=model,
        )

        # Format results
        response_data = []
        for hit in results:
            normalized_payload = normalize_document_payload(hit.payload or {})
            response_data.append(
                {
                    "doc_id": hit.payload.get("doc_id"),
                    "title": normalized_payload.get("title"),
                    "organization": normalized_payload.get("organization"),
                    "year": normalized_payload.get("published_year"),
                    "score": hit.score,
                }
            )

        return response_data

    except Exception as e:
        raise server_error(e, "Title Search failed", logger) from e


# Above this many comma-separated parts a title filter is matched part by part
# only, instead of trying every contiguous run of parts.
_MAX_TITLE_PARTS = 50


def _title_candidates(title_filter: str) -> List[str]:
    """Exact-title candidates encoded in a comma-joined title filter.

    The UI joins multi-select filter values with commas, but display titles
    themselves often contain commas (``"…, 2016-2021"``), so the filter cannot
    simply be split. Every contiguous run of the comma-split parts is rejoined
    (with and without the space after the comma) and offered as a candidate, so
    both ``"Title A,Title B"`` and a single ``"Region, 2016-2020"`` resolve to
    the titles the user picked.
    """
    parts = [part.strip() for part in title_filter.split(",") if part.strip()]
    candidates = {title_filter.strip(), *parts}
    if len(parts) <= _MAX_TITLE_PARTS:
        for start in range(len(parts)):
            for end in range(start + 2, len(parts) + 1):
                candidates.add(", ".join(parts[start:end]))
                candidates.add(",".join(parts[start:end]))
    return sorted(candidate for candidate in candidates if candidate)


def _resolve_title_doc_ids(pg, title_filter: str) -> List[str]:
    """doc_ids for a title filter: exact display titles (one or several, as
    picked in the UI) unioned with the partial substring match of the raw value
    that API callers rely on."""
    doc_ids = set(pg.fetch_doc_ids_by_exact_titles(_title_candidates(title_filter)))
    doc_ids.update(pg.fetch_doc_ids_by_title(title_filter))
    return sorted(doc_ids)


def _handle_title_filter(
    pg, core_filters: Dict[str, Any], q: str
) -> Optional[SearchResponse]:
    """Replace a title filter with a doc_id constraint (intersected with any
    existing one). Returns an empty response when no document matches."""
    title_filter = core_filters.get("title")
    if not title_filter:
        return None

    t_title_filter_start = time.time()
    title_doc_ids = _resolve_title_doc_ids(pg, title_filter)
    t_title_filter_end = time.time()
    logger.info(
        "[TIMING] title_doc_id_fetch: %.3fs (%s matches)",
        t_title_filter_end - t_title_filter_start,
        len(title_doc_ids),
    )
    if not title_doc_ids:
        return SearchResponse(
            results=[],
            total=0,
            query=q,
            filters={"title": [title_filter]},
        )
    core_filters.pop("title", None)
    _intersect_doc_id_filter(core_filters, title_doc_ids)
    return None


def _build_filters_response(
    core_filters: Dict[str, Any], title_filter: Optional[str]
) -> Dict[str, List[str]]:
    filters_response: Dict[str, List[str]] = {}
    for key, value in core_filters.items():
        if value is None:
            filters_response[key] = []
        elif isinstance(value, list):
            filters_response[key] = [str(item) for item in value]
        else:
            filters_response[key] = [value]
    if title_filter:
        filters_response["title"] = [title_filter]
    return filters_response


def _parse_boost_fields(raw: Optional[str]) -> Dict[str, float]:
    """Parse 'country:0.5,organization:0.3' into {field: weight}."""
    if not raw:
        return {}
    config: Dict[str, float] = {}
    for item in raw.split(","):
        item = item.strip()
        if not item:
            continue
        if ":" in item:
            name, wstr = item.split(":", 1)
            try:
                config[name.strip()] = float(wstr)
            except ValueError:
                config[name.strip()] = 0.5
        else:
            config[item] = 0.5
    return config


def _fetch_and_build_results(
    pg, results, data_source, limit, min_chunk_size, shape: ResultShape
):
    """Build doc/chunk caches and construct SearchResult list. Returns None if no docs."""
    t_doc = time.time()
    doc_cache = _build_doc_cache(pg, results)
    logger.info(
        "[TIMING] doc_cache_fetch: %.3fs (%s docs)", time.time() - t_doc, len(doc_cache)
    )
    if not doc_cache:
        return None
    t_chunk = time.time()
    chunk_cache = _build_chunk_cache(pg, results)
    logger.info(
        "[TIMING] chunk_cache_fetch: %.3fs (%s chunks)",
        time.time() - t_chunk,
        len(chunk_cache),
    )
    t_build = time.time()
    built = _build_search_results(
        results, doc_cache, chunk_cache, data_source, limit, min_chunk_size, shape
    )
    logger.info(
        "[TIMING] build_results: %.3fs (%s results)", time.time() - t_build, len(built)
    )
    return built


def _apply_post_retrieval_boosts(
    results: List,
    query: str,
    field_boost: bool,
    field_boost_fields: Optional[str],
    auto_min_score: bool,
    deduplicate: bool,
    db,
    source: Optional[str],
) -> List:
    """Apply field boost, auto min score, and deduplication."""
    boost_cfg = (
        _parse_boost_fields(field_boost_fields) if field_boost and query.strip() else {}
    )
    if boost_cfg:
        known = _gather_known_values(db, boost_cfg, source)
        results = apply_field_boost(results, query, boost_cfg, known)
    if auto_min_score:
        results = _apply_auto_min_score_filter(results)
    if deduplicate:
        results = _deduplicate_results(results)
    return results


def prepare_chunk_results(
    *,
    pg,
    db,
    results,
    data_source,
    source,
    limit,
    min_chunk_size,
    query,
    field_boost,
    field_boost_fields,
    auto_min_score,
    deduplicate,
    shape: ResultShape,
):
    """Build and rank the same display results for Search and Heatmapper.

    ``shape`` decides what each result carries (see ``ResultShape``); a caller
    that only counts and lists documents asks for the lean shape.
    """
    built = _fetch_and_build_results(
        pg, results, data_source, limit, min_chunk_size, shape
    )
    if built is None:
        return None
    return _apply_post_retrieval_boosts(
        built,
        query,
        field_boost,
        field_boost_fields,
        auto_min_score,
        deduplicate,
        db,
        source,
    )


def _split_facet_values(raw_counts) -> List[str]:
    """Expand raw facet counts into individual values, splitting comma-separated entries."""
    values: set = set()
    for rv in raw_counts:
        if rv is None or rv == "":
            continue
        s = str(rv)
        parts = [p.strip() for p in s.split(",")] if "," in s else [s]
        values.update(p for p in parts if p)
    return list(values)


def _gather_known_values(
    db, boost_fields: Dict[str, float], source: Optional[str]
) -> Dict[str, List[str]]:
    """Fetch known facet values for each boost field from the DB.

    These are used by apply_field_boost to detect field values in the query.
    """
    known: Dict[str, List[str]] = {}
    for core_field in boost_fields:
        storage_field = resolve_storage_field(core_field, source)
        raw_counts = db.facet_documents(
            key=storage_field,
            filter_conditions=None,
            limit=2000,
            exact=False,
        )
        known[core_field] = _split_facet_values(raw_counts)
    return known


@router.get("/search", response_model=SearchResponse)
@limiter.limit(RATE_LIMIT_SEARCH)
async def search(
    request: Request,
    q: str = Query("", description="Search query (empty for filter-only counting)"),
    limit: int = Query(50, ge=1, le=SEARCH_MAX_LIMIT, description="Maximum results"),
    # Core field names (mapped to source fields internally)
    organization: Optional[str] = Query(None, description="Filter by organization"),
    title: Optional[str] = Query(None, description="Filter by title (partial match)"),
    published_year: Optional[str] = Query(None, description="Filter by published year"),
    document_type: Optional[str] = Query(None, description="Filter by document type"),
    country: Optional[str] = Query(None, description="Filter by country"),
    language: Optional[str] = Query(None, description="Filter by language"),
    dense_weight: Optional[float] = Query(
        None, ge=0.0, le=1.0, description="Dense search weight (0=keyword, 1=semantic)"
    ),
    rerank: bool = Query(False, description="Enable cross-encoder reranking"),
    # Recency boost parameters
    recency_boost: bool = Query(
        False, description="Enable recency boosting based on publication date"
    ),
    recency_weight: float = Query(
        0.15, ge=0.0, le=1.0, description="Weight for recency (0=none, 1=max)"
    ),
    recency_scale_days: int = Query(
        365, ge=30, le=3650, description="Decay scale in days (default 365 = 1 year)"
    ),
    # Content settings
    section_types: Optional[str] = Query(
        None,
        description="Comma-separated section types to filter by (e.g., 'findings,recommendations')",
    ),
    keyword_boost_short_queries: bool = Query(
        True, description="Automatically use keyword boost for short queries (≤2 words)"
    ),
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    min_chunk_size: int = Query(
        0, description="Minimum character length for chunks (default 0 = no filter)"
    ),
    model: Optional[str] = Query(
        None, description="Name of dense embedding model to use"
    ),
    rerank_model: Optional[str] = Query(
        None, description="Name of reranker model to use"
    ),
    rerank_model_page_size: Optional[int] = Query(
        None, description="Max candidates to send to reranker (0 or None = all)"
    ),
    wide_search: bool = Query(
        False,
        description=(
            "Wide search: spread results across documents (wide_limit documents, "
            "at most wide_group_size chunks each) instead of a flat top-N"
        ),
    ),
    wide_group_size: int = Query(
        5, ge=1, le=50, description="Wide search: max results per document"
    ),
    wide_limit: int = Query(
        20, ge=1, le=1000, description="Wide search: number of documents to return"
    ),
    auto_min_score: bool = Query(
        False, description="Automatically filter bottom 30% of results by score"
    ),
    deduplicate: bool = Query(
        True,
        description="Deduplicate results with identical text "
        "across documents, keeping the most recently published",
    ),
    field_boost: bool = Query(
        True,
        description="Boost results matching field values "
        "(e.g. country, organization) mentioned in the query",
    ),
    field_boost_fields: Optional[str] = Query(
        None,
        description="Comma-separated core field names to boost (e.g. 'country,organization'). "
        "Each field gets a 0.5 weight multiplier.",
    ),
    lean: bool = Query(
        False,
        description=(
            "Lean results for callers that never open a result: no chunk "
            "elements, tables, images or bounding boxes, and no document "
            "summary or classified contents in metadata"
        ),
    ),
    user: Annotated[Any, Depends(resolve_optional_user)] = None,
    session: Annotated[Any, Depends(optional_session)] = None,
):
    """
    Perform semantic search over document chunks.
    Returns chunks with document metadata joined.
    Optionally accepts dense_weight to control hybrid search balance.
    Filter parameters use core field names which are mapped to source fields.
    """

    t_start = time.time()
    source = resolve_data_source(data_source if isinstance(data_source, str) else None)
    model = await user_group_choice(session, user, EMBEDDING) or model
    db = get_db_for_source(source)
    pg = get_pg_for_source(source)
    shape = ResultShape.for_source(source, lean=lean)

    try:
        core_filters = _build_core_filters(
            organization,
            title,
            published_year,
            document_type,
            country,
            language,
        )
        add_dynamic_filters(core_filters, request.query_params, source)
        await run_in_threadpool(
            _resolve_chunk_search_filters,
            core_filters=core_filters,
            db=db,
            pg=pg,
            source=source,
        )

        title_filter = core_filters.get("title")
        early_response = await run_in_threadpool(
            _handle_title_filter, pg=pg, core_filters=core_filters, q=q
        )
        if early_response:
            return early_response

        section_types_list = _parse_section_types(section_types)

        if not q.strip():
            # Empty query: scroll with filters only (no embedding needed)
            results = await run_in_threadpool(
                scroll_filtered_chunks,
                filters=core_filters or None,
                limit=limit,
                data_source=source,
                section_types=section_types_list,
            )
        else:
            results = await _run_search_chunks(
                q,
                limit=limit,
                dense_weight=dense_weight,
                db=db,
                filters=core_filters or None,
                rerank=rerank,
                recency_boost=recency_boost,
                recency_weight=recency_weight,
                recency_scale_days=recency_scale_days,
                section_types=section_types_list,
                keyword_boost_short_queries=keyword_boost_short_queries,
                min_chunk_size=min_chunk_size,
                dense_model=model,
                rerank_model=rerank_model,
                max_rerank_candidates=rerank_model_page_size or 0,
                wide_search=wide_search,
                wide_group_size=wide_group_size,
                wide_limit=wide_limit,
            )

        t2 = time.time()
        effective_limit = wide_limit * wide_group_size if wide_search else limit
        filtered_results = await run_in_threadpool(
            prepare_chunk_results,
            pg=pg,
            db=db,
            results=results,
            data_source=data_source,
            source=source,
            limit=effective_limit,
            min_chunk_size=min_chunk_size,
            query=q,
            field_boost=field_boost,
            field_boost_fields=field_boost_fields,
            auto_min_score=auto_min_score,
            deduplicate=deduplicate,
            shape=shape,
        )
        if filtered_results is None:
            return SearchResponse(results=[], total=0, query=q, filters={})

        t3 = time.time()
        logger.info("[TIMING] post_build: %.3fs", t3 - t2)
        logger.info("[TIMING] TOTAL /search: %.3fs", t3 - t_start)

        filters_response = _build_filters_response(core_filters, title_filter)
        return SearchResponse(
            results=filtered_results,
            total=len(filtered_results),
            query=q,
            filters=filters_response,
        )

    except Exception as e:
        raise server_error(e, "Search error", logger) from e


def _get_indexed_doc_ids(pg, source: str) -> List[str]:
    """Fetch indexed document IDs from Postgres."""
    return pg.fetch_indexed_doc_ids()


def _build_metadata_filter_condition(
    core_field: str, value: Any, storage_field: str
) -> qmodels.Filter:
    """Build a Qdrant filter condition for a single metadata field.

    A multi-select (list, or the UI's comma-joined string) becomes ``MatchAny``
    so the selected values OR within the field, exactly as in chunk search;
    a single value is an exact ``MatchValue``. ``title`` never reaches here:
    it is resolved to a doc_id constraint by ``_handle_title_filter``.
    """
    return qmodels.Filter(
        must=[qmodels.FieldCondition(key=storage_field, match=_filter_match(value))]
    )


def _build_docsearch_filters(
    q: str, core_filters: Dict[str, Any], indexed_doc_ids: List[str], db
) -> Optional[qmodels.Filter]:
    """Build combined Qdrant filter conditions for document search.

    Doc-level fields that live only in PostgreSQL (language, region) are
    resolved upstream to a ``doc_id`` constraint in ``core_filters``. They are
    NOT on the Qdrant document payload, so they are applied here as an
    intersection on the document id set (a ``HasIdCondition``) rather than as a
    payload filter — otherwise filtering by them would match nothing.
    """
    filter_conditions: List[qmodels.Condition] = []

    if q.strip():
        search_conditions = db._search_conditions(q.strip())
        if search_conditions:
            filter_conditions.append(qmodels.Filter(should=search_conditions))

    # Intersect the indexed document set with any resolved doc_id constraint
    # (from language/region). Pop it so it is not also applied as a payload
    # filter below.
    allowed_ids = set(indexed_doc_ids)
    doc_id_constraint = core_filters.pop("doc_id", None)
    if doc_id_constraint is not None:
        requested = {i for i in str(doc_id_constraint).split(",") if i}
        allowed_ids &= requested

    for core_field, value in core_filters.items():
        if not value:
            continue
        storage_field = map_core_field_to_storage(core_field)
        if not storage_field:
            continue
        filter_conditions.append(
            _build_metadata_filter_condition(core_field, value, storage_field)
        )

    filter_conditions.append(
        qmodels.Filter(  # type: ignore[arg-type]
            should=[qmodels.HasIdCondition(has_id=sorted(allowed_ids))]
        )
    )

    return qmodels.Filter(must=filter_conditions) if filter_conditions else None


def _format_document_result(
    point, sys_fields_map: Dict[str, Any], source: str
) -> Optional[SearchResult]:
    """Format a single document point into a SearchResult."""
    if not point.payload:
        return None

    doc_data = {"doc_id": str(point.id), **point.payload}
    sys_fields = sys_fields_map.get(str(point.id), {})
    doc_data.update(sys_fields)
    normalized_doc = normalize_document_payload(doc_data)

    full_summary = normalized_doc.get("sys_full_summary", "")
    return SearchResult(
        chunk_id=str(point.id),
        doc_id=str(point.id),
        text=(
            full_summary[:500] if full_summary else ""
        ),  # Truncated for backwards compatibility
        page_num=1,
        headings=[],
        score=0.0,
        title=normalized_doc.get("title", ""),
        organization=normalized_doc.get("organization"),
        year=normalized_doc.get("published_year"),
        language=normalized_doc.get("language"),
        pdf_url=normalized_doc.get("pdf_url"),
        report_url=normalized_doc.get("report_url"),
        metadata=normalized_doc.get("metadata", {}),
        sys_parsed_folder=normalized_doc.get("sys_parsed_folder"),
        sys_filepath=normalized_doc.get("sys_filepath"),
        sys_full_summary=full_summary,  # Full summary without truncation
        data_source=source,
    )


DOCSEARCH_DEFAULT_LIMIT = 50000


def find_document_points(*, q, limit, core_filters, source, db, pg):
    """Select indexed document hits using the same filters as /docsearch."""
    indexed_doc_ids = _get_indexed_doc_ids(pg, source)
    if not indexed_doc_ids:
        return [], None, SearchResponse(results=[], total=0, query=q, filters={})
    _resolve_docsearch_filters(core_filters, db, pg, source)
    title_filter = core_filters.get("title")
    early_response = _handle_title_filter(pg=pg, core_filters=core_filters, q=q)
    if early_response:
        return [], title_filter, early_response
    combined_filter = _build_docsearch_filters(q, core_filters, indexed_doc_ids, db)
    if combined_filter is None:
        return (
            [],
            title_filter,
            SearchResponse(results=[], total=0, query=q, filters={}),
        )
    results = db._scroll_documents(query_filter=combined_filter, end_idx=limit)
    return results[:limit], title_filter, None


@router.get("/docsearch", response_model=SearchResponse)
@limiter.limit(RATE_LIMIT_SEARCH)
async def docsearch(
    request: Request,
    q: str = Query(
        "",
        description="Search query for document title/summary (empty for filter-only)",
    ),
    limit: int = Query(DOCSEARCH_DEFAULT_LIMIT, description="Maximum results"),
    # Core field names (mapped to source fields internally)
    organization: Optional[str] = Query(None, description="Filter by organization"),
    title: Optional[str] = Query(None, description="Filter by title (partial match)"),
    published_year: Optional[str] = Query(None, description="Filter by published year"),
    document_type: Optional[str] = Query(None, description="Filter by document type"),
    country: Optional[str] = Query(None, description="Filter by country"),
    language: Optional[str] = Query(None, description="Filter by language"),
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
):
    """
    Perform document-level search (searches title and summary, not chunks).
    Returns documents matching the query and filters.
    Used by heatmap when no query is specified and rows are not 'queries'.
    """
    t_start = time.time()
    source = resolve_data_source(data_source if isinstance(data_source, str) else None)
    db = get_db_for_source(source)
    pg = get_pg_for_source(source)

    try:
        core_filters = _build_core_filters(
            organization, title, published_year, document_type, country, language
        )
        add_dynamic_filters(core_filters, request.query_params, source)
        results, title_filter, early_response = await run_in_threadpool(
            find_document_points,
            q=q,
            limit=limit,
            core_filters=core_filters,
            source=source,
            db=db,
            pg=pg,
        )
        if early_response:
            return early_response

        doc_ids = [str(point.id) for point in results if point.id]
        sys_fields_map = (
            await run_in_threadpool(pg.fetch_docs, doc_ids=doc_ids) if doc_ids else {}
        )

        documents = [
            result
            for point in results
            if (result := _format_document_result(point, sys_fields_map, source))
            is not None
        ]

        t_end = time.time()
        logger.info(
            "[TIMING] TOTAL /docsearch: %.3fs (%d docs)",
            t_end - t_start,
            len(documents),
        )

        filters_response = _build_filters_response(core_filters, title_filter)
        return SearchResponse(
            results=documents, total=len(documents), query=q, filters=filters_response
        )

    except Exception as e:
        raise server_error(e, "Document search error", logger) from e


@router.get("/search/facet-values")
@limiter.limit(RATE_LIMIT_DEFAULT)
async def search_facet_values_endpoint(
    request: Request,
    field: str = Query(..., description="Field to search for (e.g., 'organization')"),
    q: str = Query(..., description="Search query for values"),
    limit: int = Query(
        100, ge=1, le=SEARCH_MAX_LIMIT, description="Max documents to scan"
    ),
    data_source: Optional[str] = Query(None, description="Data source"),
    dense_weight: Optional[float] = Query(None, description="Dense search weight"),
):
    """
    Search for unique values of a specific field (e.g. organization) matching a query.
    Used for server-side filtering in the facet UI.
    """
    try:
        source = resolve_data_source(data_source)

        # Use simple dense search (or native Facet API) to find values
        results = search_facet_values(
            field=field,
            query=q,
            limit=limit,
            dense_weight=dense_weight,
            data_source=source,
        )
        return results
    except Exception as e:
        raise server_error(e, "Facet search error", logger) from e


def read_filter_facets(*, source, db, pg, fields, core_filters) -> Facets:
    """Read the corpus-wide facet values used by the web and MCP heatmaps."""
    facet_filter = _build_facet_filter(core_filters, source)
    values, ranges = build_facets_from_db(
        db,
        fields,
        facet_filter,
        resolve_storage_field,
        pg=pg,
        src_field_mapping=get_src_field_mapping(source),
    )
    return Facets(facets=values, filter_fields=fields, range_fields=ranges)


@router.get("/facets", response_model=Facets)
@limiter.limit(RATE_LIMIT_DEFAULT)
async def get_facets(
    request: Request,
    organization: Optional[str] = None,
    title: Optional[str] = None,
    published_year: Optional[str] = None,
    document_type: Optional[str] = None,
    country: Optional[str] = None,
    language: Optional[str] = None,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    q: Optional[str] = Query(
        None, description="Search query to filter facets by search results"
    ),
):
    """
    Get facet counts for all filterable fields.
    Used to populate filter UI.
    Includes all documents (not just indexed ones) to match the Documents table view.
    Accepts filter parameters (core field names) to return facets based on current selections.
    """
    try:
        source = resolve_data_source(data_source)
        db = get_db_for_source(source)
        pg = get_pg_for_source(source)
        filter_fields_config = get_default_filter_fields(source)
        taxonomy_fields = get_taxonomy_filter_fields(source)
        filter_fields_config = {**filter_fields_config, **taxonomy_fields}
        src_field_mapping = get_src_field_mapping(source)

        core_filters = build_core_filters_from_params(
            organization,
            title,
            published_year,
            document_type,
            country,
            language,
        )
        add_dynamic_filters(core_filters, request.query_params, source)
        # Country/theme/… payloads may be "; "-joined; match the joined values too.
        await run_in_threadpool(
            expand_multivalue_filters,
            db=db,
            core_filters=core_filters,
            data_source=source,
        )
        title_filter = core_filters.get("title")
        if title_filter and q:
            title_doc_ids = pg.fetch_doc_ids_by_title(title_filter)
            if not title_doc_ids:
                return Facets(
                    facets={},
                    filter_fields=filter_fields_config,
                    range_fields={},
                )
            core_filters.pop("title", None)
            core_filters["doc_id"] = title_doc_ids

        if q:
            facets_data_raw = get_search_facets(
                query=q,
                filters=core_filters,
                data_source=source,
            )
            facets_data = {
                field: [
                    FacetValue(value=str(item["value"]), count=item["count"])
                    for item in values
                ]
                for field, values in facets_data_raw.items()
            }
            # Range fields are data-global (not query-dependent), so we still
            # need to compute them for the search-filtered facets path.
            facet_filter = _build_facet_filter(core_filters, source)
            _, range_fields = build_facets_from_db(
                db,
                filter_fields_config,
                facet_filter,
                resolve_storage_field,
                pg=pg,
                src_field_mapping=src_field_mapping,
            )
            return Facets(
                facets=facets_data,
                filter_fields=filter_fields_config,
                range_fields=range_fields,
            )

        build_needed_fields(filter_fields_config, source)
        return await run_in_threadpool(
            read_filter_facets,
            source=source,
            db=db,
            pg=pg,
            fields=filter_fields_config,
            core_filters=core_filters,
        )

    except ValueError as e:
        logger.error(f"Facets validation error: {e}")
        raise HTTPException(status_code=422, detail=value_error_detail(e)) from e
    except Exception as e:
        raise server_error(e, "Facets error", logger) from e
