"""Prepare search filters before a chunk or document search.

Some filter fields don't live on the chunks the search reads: language and
region are document-level, and ``src_*`` values sit in PostgreSQL. Each of
those becomes a ``doc_id`` constraint, intersected so the filters combine with
AND, and multi-value payload fields are expanded to their stored forms.
``/search``, ``/docsearch``, Heatmapper and Brief research all use these
helpers, so a filter means the same thing wherever it is applied.
"""

from typing import Any, Dict, List

from pipeline.db import get_src_field_mapping
from ui.backend.utils.facet_helpers import doc_ids_from_pg_field, doc_ids_from_pg_jsonb
from ui.backend.utils.filter_helpers import (
    expand_multivalue_filters,
    normalize_language_filter,
)

# Sentinel doc_id that matches no document. Used when a document-level filter
# resolves to an empty set, so the filter yields zero results rather than being
# silently dropped (which would return everything).
NO_MATCH_DOC_ID = "00000000-0000-0000-0000-000000000000"


def intersect_doc_id_filter(core_filters: Dict[str, Any], doc_ids: List[str]) -> None:
    """AND a doc_id constraint into ``core_filters``, intersecting any existing one.

    Multiple document-level filters (e.g. region and language) each resolve to a
    set of doc_ids; intersecting them makes the filters combine with AND. An
    empty result collapses to ``NO_MATCH_DOC_ID`` so no chunks are returned.
    """
    new_ids = {str(d) for d in doc_ids if d}
    existing = core_filters.get("doc_id")
    if existing is not None:
        existing_ids = {d for d in str(existing).split(",") if d}
        new_ids &= existing_ids
    core_filters["doc_id"] = ",".join(sorted(new_ids)) if new_ids else NO_MATCH_DOC_ID


def convert_language_to_doc_ids(core_filters: Dict[str, Any], pg) -> None:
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
    intersect_doc_id_filter(core_filters, doc_ids)


def convert_region_to_doc_ids(core_filters: Dict[str, Any], pg) -> None:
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
    intersect_doc_id_filter(core_filters, doc_ids)


def resolve_pg_filter_fields(core_filters: Dict[str, Any], pg, source: str) -> None:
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
        intersect_doc_id_filter(
            core_filters,
            doc_ids_from_pg_field(pg, "sys_language", str(language).split(",")),
        )

    convert_region_to_doc_ids(core_filters, pg)
    convert_src_fields_to_doc_ids(core_filters, pg, source)


def resolve_chunk_search_filters(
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
    convert_language_to_doc_ids(core_filters, pg)
    convert_region_to_doc_ids(core_filters, pg)
    convert_src_fields_to_doc_ids(core_filters, pg, source)
    expand_multivalue_filters(db, core_filters, source)


def resolve_docsearch_filters(
    core_filters: Dict[str, Any], db, pg, source: str
) -> None:
    """Resolve document search filters, in place (blocking; see
    :func:`resolve_chunk_search_filters`)."""
    resolve_pg_filter_fields(core_filters, pg, source)
    expand_multivalue_filters(db, core_filters, source)


def convert_src_fields_to_doc_ids(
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
        intersect_doc_id_filter(
            core_filters, doc_ids_from_pg_jsonb(pg, raw_key, values)
        )
