import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from qdrant_client.http import models as qmodels

import pipeline.utilities.tasks as pipeline_tasks
from pipeline.db import resolve_data_source
from pipeline.db.moderation import is_hidden
from pipeline.processors.summarization.summary_text import SUMMARY_USER_SET_FIELD
from pipeline.utilities.text_cleaning import clean_text
from ui.backend.auth.optional_user import resolve_optional_user
from ui.backend.schemas import DocumentMetadataUpdate, TocUpdate
from ui.backend.services import translation_service
from ui.backend.services.admin_audit import record_admin_change
from ui.backend.services.ai_daily_limit import AiDailyLimitReached
from ui.backend.services.data_source_grants import check_request_grant
from ui.backend.services.translation_providers import (
    TranslationConfigError,
    TranslationDisabledError,
    TranslationFailedError,
)
from ui.backend.utils.app_limits import get_rate_limits
from ui.backend.utils.app_state import (
    get_db_for_source,
    get_pg_for_source,
    logger,
    validate_data_source,
)
from ui.backend.utils.document_utils import normalize_document_payload
from ui.backend.utils.documents_sys_merge import merge_sys_data_for_doc
from ui.backend.utils.errors import server_error, translation_failed
from ui.backend.utils.filter_helpers import parse_filter_values

RATE_LIMIT_SEARCH, RATE_LIMIT_DEFAULT, RATE_LIMIT_AI = get_rate_limits()
celery_app = pipeline_tasks.app
router = APIRouter()


def _is_superuser(user: Any) -> bool:
    return bool(user) and bool(getattr(user, "is_superuser", False))


async def require_document_admin(user: Any = Depends(resolve_optional_user)) -> Any:
    """Allow only a signed-in administrator to change documents or run the pipeline.

    These routes edit or delete indexed data and expose server logs, so the
    API key alone is not enough: it is shipped to every browser when sign-in
    is on_passive or off. Without the user module there is no administrator,
    so the routes always refuse.
    """
    if user is None:
        raise HTTPException(status_code=401, detail="Sign-in required")
    if not _is_superuser(user):
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


_ADMIN_ONLY = [Depends(require_document_admin)]


def _hidden_or_missing(doc: Optional[Dict[str, Any]]) -> HTTPException:
    """A hidden document answers exactly like a missing one."""
    return HTTPException(status_code=404, detail="Document not found")


def _translation_unavailable(exc: Exception) -> HTTPException:
    """Map a disabled or misconfigured translation provider to a 501."""
    return HTTPException(status_code=501, detail=str(exc))


def _resolve_parsed_folder(doc: Dict[str, Any]) -> Optional[str]:
    parsed_folder = doc.get("sys_parsed_folder")
    if not parsed_folder:
        sys_data = doc.get("sys_data")
        if isinstance(sys_data, dict):
            parsed_folder = sys_data.get("sys_parsed_folder")
    if not parsed_folder:
        return None
    data_mount_path = os.getenv("DATA_MOUNT_PATH", "./data")
    if parsed_folder.startswith("data/"):
        parsed_folder = os.path.join(data_mount_path, parsed_folder[5:])
    return os.path.normpath(parsed_folder)


def _read_processing_log(log_file_path: str) -> Optional[str]:
    if not os.path.exists(log_file_path):
        return None
    with open(log_file_path, "r", encoding="utf-8") as handle:
        return handle.read()


def _resolve_log_dir(script_dir: str) -> str:
    log_dir = os.getenv("LOG_DIR")
    if log_dir:
        if not os.path.isabs(log_dir):
            log_dir = os.path.join(script_dir, log_dir)
    else:
        log_dir = os.path.join(script_dir, "logs")
    if not os.path.exists(log_dir) and os.path.exists("/app/logs"):
        log_dir = "/app/logs"
    return log_dir


def _run_analyze_logs(
    analyze_logs_script: str,
    log_dir: str,
    doc_id: str,
    parsed_folder: str,
) -> None:
    subprocess.run(
        [
            sys.executable,
            analyze_logs_script,
            log_dir,
            "--file-id",
            doc_id,
            "--parsed-folder",
            parsed_folder,
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )


def _processing_log_path(parsed_folder: str) -> str:
    return os.path.join(parsed_folder, "processing.log")


def _read_processing_log_safe(log_file_path: str) -> Optional[str]:
    return _read_processing_log(log_file_path)


def _generate_processing_log(
    analyze_logs_script: str,
    log_dir: str,
    doc_id: str,
    parsed_folder: str,
) -> None:
    _run_analyze_logs(analyze_logs_script, log_dir, doc_id, parsed_folder)
    if not os.path.exists(_processing_log_path(parsed_folder)) and doc_id.isdigit():
        logger.info("Trying integer version of doc_id: %s", int(doc_id))
        _run_analyze_logs(analyze_logs_script, log_dir, str(int(doc_id)), parsed_folder)


def _resolve_task_output(task_id: str) -> Optional[str]:
    res = celery_app.AsyncResult(task_id)
    if isinstance(res.info, dict) and "log" in res.info:
        return res.info["log"]
    if res.state == "FAILURE":
        return f"Error: {str(res.result)}"
    return None


def _enrich_active_tasks(active: Dict[str, List[Dict[str, Any]]]) -> None:
    for tasks in active.values():
        for task in tasks:
            try:
                task_id = task.get("id")
                if not task_id:
                    continue
                output = _resolve_task_output(task_id)
                if output:
                    task["output"] = output
            except Exception:
                pass


def _build_document_filters(
    organization: Optional[str],
    document_type: Optional[str],
    published_year: Optional[str],
    language: Optional[str],
    file_format: Optional[str],
    status: Optional[str],
    title: Optional[str],
    search: Optional[str],
    toc_approved: Optional[bool],
    sdg: Optional[str],
    cross_cutting_theme: Optional[str],
    ocr_applied: Optional[str] = None,
) -> Dict[str, Any]:
    def _split_or_single(val: str) -> Any:
        """Return the selected values as a list when several, else the one value.

        A comma inside a value arrives as ``\\,`` (see ``parse_filter_values``).
        """
        parts = parse_filter_values(val)
        return parts if len(parts) > 1 else (parts[0] if parts else val)

    filters: Dict[str, Any] = {}
    if organization:
        filters["organization"] = _split_or_single(organization)
    if document_type:
        filters["document_type"] = _split_or_single(document_type)
    if published_year:
        filters["published_year"] = _split_or_single(published_year)
    if toc_approved is not None:
        filters["toc_approved"] = toc_approved
    if sdg:
        filters["sdg"] = parse_filter_values(sdg)
    if cross_cutting_theme:
        filters["cross_cutting_theme"] = parse_filter_values(cross_cutting_theme)
    if language:
        filters["language"] = _split_or_single(language)
    if file_format:
        filters["file_format"] = _split_or_single(file_format)
    if status:
        filters["status"] = _split_or_single(status)
    if title:
        filters["title"] = _split_or_single(title)
    if search:
        filters["search"] = search
    if ocr_applied and isinstance(ocr_applied, str):
        filters["ocr_applied"] = ocr_applied.lower() == "yes"
    return filters


async def _translate_documents(
    documents: List[Dict[str, Any]],
    target_language: Optional[str],
    user: Any,
) -> None:
    if not target_language or target_language.lower() == "en":
        return
    model = await translation_service.model_for(user)
    user_id = getattr(user, "id", None)

    async def translate_doc(doc):
        doc_lang = doc.get("language", "en") or "en"
        if doc_lang.lower().startswith(target_language.lower()):
            return

        doc["_original_title"] = doc.get("title")
        doc["_original_summary"] = doc.get("full_summary")
        doc["_original_language"] = doc_lang
        doc["_translated"] = True

        if doc.get("title"):
            doc["title"] = await translation_service.translate_text(
                doc["title"], target_language, model=model, user_id=user_id
            )

        if doc.get("full_summary"):
            summary = doc["full_summary"]
            if len(summary) > 2000:
                parts = summary[:2000].rsplit(".", 1)
                to_translate = parts[0] + "."
                doc["full_summary"] = await translation_service.translate_text(
                    to_translate, target_language, model=model, user_id=user_id
                )
            else:
                doc["full_summary"] = await translation_service.translate_text(
                    summary, target_language, model=model, user_id=user_id
                )

    tasks = [translate_doc(doc) for doc in documents]
    await asyncio.gather(*tasks)


@router.get("/documents")
async def get_documents(
    organization: Optional[str] = Query(None, description="Filter by organization"),
    document_type: Optional[str] = Query(None, description="Filter by document type"),
    published_year: Optional[str] = Query(None, description="Filter by published year"),
    language: Optional[str] = Query(None, description="Filter by language"),
    file_format: Optional[str] = Query(
        None, description="Filter by file format (e.g., pdf, docx)"
    ),
    status: Optional[str] = Query(None, description="Filter by status"),
    title: Optional[str] = Query(None, description="Filter by title (partial match)"),
    search: Optional[str] = Query(
        None, description="Global search across title and summary"
    ),
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(20, ge=1, le=100, description="Number of items per page"),
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    target_language: Optional[str] = Query(
        None, description="Target language for translation (e.g., 'fr', 'es')"
    ),
    toc_approved: Optional[bool] = Query(
        None, description="Filter by TOC approval status"
    ),
    sdg: Optional[str] = Query(
        None, description="Filter by SDG (comma-separated for multiple, e.g. sdg1,sdg5)"
    ),
    cross_cutting_theme: Optional[str] = Query(
        None,
        description="Filter by cross-cutting theme (comma-separated for multiple)",
    ),
    ocr_applied: Optional[str] = Query(
        None, description="Filter by OCR applied (Yes/No)"
    ),
    sort_by: str = Query("year", description="Field to sort by"),
    order: str = Query("desc", description="Sort order (asc/desc)"),
    include_hidden: bool = Query(
        False,
        description="Include documents hidden by moderation (superusers only)",
    ),
    hidden: Optional[bool] = Query(
        None, description="Only hidden (true) documents (superusers only)"
    ),
    user: Any = Depends(resolve_optional_user),
):
    """
    Get documents with optional filtering and pagination.
    Returns list of documents with metadata and pagination info.
    Filters support partial matching (case-insensitive contains) for text fields
    and exact matching for keyword fields (via Qdrant indices).
    Taxonomy filters support multiselect via comma-separated values.
    """
    try:
        # Use Postgres instead of Qdrant for listing documents
        pg = get_pg_for_source(data_source)
        filters = _build_document_filters(
            organization,
            document_type,
            published_year,
            language,
            file_format,
            status,
            title,
            search,
            toc_approved,
            sdg,
            cross_cutting_theme,
            ocr_applied,
        )
        # Hidden (moderated) documents are only listed for administrators who
        # ask for them; everyone else never sees them.
        if _is_superuser(user) and (include_hidden or hidden):
            filters["include_hidden"] = True
            if hidden:
                filters["hidden"] = True

        # Run blocking Postgres call in a separate thread to avoid blocking the event loop
        result = await run_in_threadpool(
            pg.get_paginated_documents,
            page=page,
            page_size=page_size,
            filters=filters,
            sort_by=sort_by,
            sort_order=order,
        )

        # Normalize result format to match frontend expectations
        result["documents"] = [
            normalize_document_payload(doc) for doc in result["documents"]
        ]

        # Merge sys fields is likely not needed if Postgres already returns them,
        # but we check if normalize_document_payload handles it.
        # merge_sys_data_fields is designed for Qdrant results that need sys_data unpacked.
        # Postgres get_paginated_documents returns unpacked structure, so we might skip merge.
        # However, to be safe and consistent with previous logic if normalize
        # depends on specific keys:
        # The Postgres implementation returns a dict structure very similar to
        # what normalize expects.

        await _translate_documents(result["documents"], target_language, user)
        return result

    except (TranslationDisabledError, TranslationConfigError) as exc:
        raise _translation_unavailable(exc)
    except TranslationFailedError as exc:
        raise translation_failed(exc, logger) from exc
    except AiDailyLimitReached:
        raise
    except Exception as e:
        raise server_error(e, "Error getting documents", logger) from e


@router.get("/document/{doc_id}")
def get_document(
    doc_id: str,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
):
    """Get full document metadata"""
    # Declared sync on purpose: the body uses the synchronous Postgres and
    # Qdrant clients, so FastAPI runs it in the threadpool instead of
    # holding the event loop and stalling every other request.
    try:
        doc = None
        try:
            pg = get_pg_for_source(data_source)
            doc = pg.fetch_docs([doc_id]).get(str(doc_id))
            if doc:
                merge_sys_data_for_doc(doc)
        except Exception:
            doc = None
        if not doc:
            db = get_db_for_source(data_source)
            doc = db.get_document(doc_id) if db else None
        if not doc or is_hidden(doc):
            raise _hidden_or_missing(doc)
        doc = normalize_document_payload(doc)

        # Clean metadata fields
        for key in ["title", "abstract", "organization", "author"]:
            if key in doc and isinstance(doc[key], str):
                doc[key] = clean_text(doc[key])

        return doc
    except HTTPException:
        raise
    except Exception as e:
        raise server_error(e, "Document fetch error", logger) from e


@router.get("/document/{doc_id}/thumbnail")
async def get_document_thumbnail(
    doc_id: str,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
):
    """Get thumbnail image for a document"""
    try:
        # The document lookup is a synchronous Postgres call; the response
        # itself is streamed by FileResponse, so only the lookup is offloaded.
        full_path = await run_in_threadpool(_thumbnail_path_sync, doc_id, data_source)
        return FileResponse(full_path, media_type="image/png")

    except HTTPException:
        raise
    except Exception as e:
        raise server_error(e, "Error getting document thumbnail", logger) from e


def _thumbnail_path_sync(doc_id: str, data_source: Optional[str]) -> Path:
    """Resolve a document's thumbnail path; runs in a worker thread."""
    source = resolve_data_source(data_source)
    pg = get_pg_for_source(source)
    doc = pg.fetch_docs([doc_id]).get(str(doc_id))

    if not doc or is_hidden(doc):
        raise _hidden_or_missing(doc)

    # Try to get sys_parsed_folder from document (check multiple locations)
    parsed_folder = doc.get("sys_parsed_folder") or doc.get("sys_data", {}).get(
        "sys_parsed_folder"
    )

    # Fallback: construct path from document metadata
    if not parsed_folder:
        org = doc.get("map_organization")
        year = doc.get("map_published_year")
        if org and year and doc_id:
            parsed_folder = f"data/{source}/parsed/{org}/{year}/{doc_id}"

    if not parsed_folder:
        raise HTTPException(status_code=404, detail="Thumbnail path not found")

    # Construct thumbnail path
    thumbnail_path = f"{parsed_folder}/thumbnail.png"

    # Serve the thumbnail file
    app_root = Path(os.environ.get("APP_ROOT", "/app")).resolve()
    full_path = (app_root / thumbnail_path).resolve()

    if not full_path.exists():
        raise HTTPException(status_code=404, detail="Thumbnail not found")

    return full_path


@router.get("/document/{doc_id}/logs", dependencies=_ADMIN_ONLY)
def get_document_logs(
    doc_id: str,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
):
    """Get processing logs for a document"""
    # Declared sync on purpose: the body uses the synchronous Postgres and
    # Qdrant clients, so FastAPI runs it in the threadpool instead of
    # holding the event loop and stalling every other request.
    try:
        db = get_db_for_source(data_source)
        doc = db.get_document(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")

        parsed_folder = _resolve_parsed_folder(doc)
        if not parsed_folder:
            return {"logs": "", "error": "No parsed folder found for this document"}

        log_file_path = _processing_log_path(parsed_folder)
        logs_content = _read_processing_log_safe(log_file_path)
        if logs_content is not None:
            return {"logs": logs_content, "source": "file"}

        script_dir = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        analyze_logs_script = os.path.join(
            script_dir, "scripts", "utils", "analyze_logs.py"
        )
        log_dir = _resolve_log_dir(script_dir)

        _generate_processing_log(analyze_logs_script, log_dir, doc_id, parsed_folder)
        logs_content = _read_processing_log_safe(log_file_path)
        if logs_content is not None:
            return {"logs": logs_content, "source": "generated"}

        logger.warning(
            "No logs found for doc_id=%s (tried both string and int formats)", doc_id
        )
        return {"logs": "", "error": "No logs found for this document."}
    except Exception as e:
        logger.error(f"Error getting logs: {e}")
        return {"logs": "", "error": f"Error getting logs: {str(e)}"}


@router.put("/document/{doc_id}/toc")
def update_document_toc(
    doc_id: str,
    toc_update: TocUpdate,
    request: Request,
    background: BackgroundTasks,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    admin: Any = Depends(require_document_admin),
):
    """Update the toc_classified field for a document"""
    # Declared sync on purpose: the body uses the synchronous Postgres and
    # Qdrant clients, so FastAPI runs it in the threadpool instead of
    # holding the event loop and stalling every other request.
    try:
        db = get_db_for_source(data_source)
        doc = db.get_document(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")

        # Update the toc_classified field and set user_edited flag
        doc["sys_toc_classified"] = toc_update.toc_classified
        doc["sys_user_edited_section_types"] = True
        db.update_document(doc_id, doc)
        background.add_task(
            record_admin_change,
            "document_toc_edited",
            admin,
            request,
            doc_id=doc_id,
            data_source=data_source,
        )

        logger.info(f"Updated TOC for document {doc_id} (user edited)")
        return {"success": True, "message": "TOC updated successfully"}
    except Exception as e:
        raise server_error(e, "TOC update error", logger) from e


@router.patch("/documents/{doc_id}")
def update_document_metadata(
    doc_id: str,
    update: DocumentMetadataUpdate,
    request: Request,
    background: BackgroundTasks,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    admin: Any = Depends(require_document_admin),
):
    """
    Update arbitrary document metadata fields.
    Currently supported: toc_approved
    """
    # Declared sync on purpose: the body uses the synchronous Postgres and
    # Qdrant clients, so FastAPI runs it in the threadpool instead of
    # holding the event loop and stalling every other request.
    try:
        db = get_db_for_source(data_source)
        doc = db.get_document(doc_id)
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")

        # Apply updates
        updates_made = False
        if update.toc_approved is not None:
            doc["sys_toc_approved"] = update.toc_approved
            updates_made = True

        if updates_made:
            if hasattr(db, "update_document"):
                db.update_document(doc_id, {"sys_toc_approved": update.toc_approved})
            else:
                pg = get_pg_for_source(data_source)
                pg.merge_doc_sys_fields(
                    doc_id=str(doc_id),
                    sys_fields={"sys_toc_approved": update.toc_approved},
                )
            doc = normalize_document_payload(doc)
            background.add_task(
                record_admin_change,
                "document_edited",
                admin,
                request,
                doc_id=doc_id,
                data_source=data_source,
                changes=update.model_dump(exclude_unset=True),
            )
            logger.info(
                f"Updated metadata for document {doc_id}: {update.dict(exclude_unset=True)}"
            )
            return {
                "success": True,
                "message": "Document updated successfully",
                "doc": doc,
            }
        else:
            return {"success": True, "message": "No changes requested"}

    except Exception as e:
        raise server_error(e, "Document update error", logger) from e


@router.get("/documents/{doc_id}/chunks")
async def get_document_chunks(
    doc_id: str,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    target_language: Optional[str] = Query(
        None, description="Target language for translation (e.g., 'fr', 'es')"
    ),
    user: Any = Depends(resolve_optional_user),
):
    """Get all chunks for a specific document"""
    try:
        # The Qdrant scroll (up to 10,000 chunks), the Postgres lookups and the
        # formatting loop are all synchronous; inline they hold the event loop
        # for the whole request. Translation below is genuinely async, so it
        # stays on the loop.
        formatted_chunks, needs_translation = await run_in_threadpool(
            _document_chunks_sync, doc_id, data_source, target_language
        )

        if needs_translation:
            model = await translation_service.model_for(user)
            user_id = getattr(user, "id", None)

            async def translate_chunk(chunk):
                """Translate a chunk's text into the target language."""
                if chunk.get("text"):
                    chunk["_original_text"] = chunk["text"]
                    chunk["_translated"] = True
                    chunk["text"] = await translation_service.translate_text(
                        chunk["text"], target_language, model=model, user_id=user_id
                    )

            # Translate in parallel
            tasks = [translate_chunk(chunk) for chunk in formatted_chunks]
            await asyncio.gather(*tasks)

        return {"chunks": formatted_chunks, "total": len(formatted_chunks)}

    except HTTPException:
        raise
    except (TranslationDisabledError, TranslationConfigError) as exc:
        raise _translation_unavailable(exc)
    except TranslationFailedError as exc:
        raise translation_failed(exc, logger) from exc
    except AiDailyLimitReached:
        raise
    except Exception as e:
        raise server_error(e, "Chunks fetch error", logger) from e


def _document_chunks_sync(
    doc_id: str, data_source: Optional[str], target_language: Optional[str]
) -> tuple[list[dict], bool]:
    """Fetch and format a document's chunks; runs in a worker thread.

    Returns the formatted chunks and whether they still need translating.
    """
    db = get_db_for_source(data_source)
    pg = get_pg_for_source(data_source)
    if is_hidden(pg.fetch_docs([doc_id]).get(str(doc_id))):
        raise _hidden_or_missing(None)

    # Query chunks from Qdrant for this document
    results, _ = db.client.scroll(
        collection_name=db.chunks_collection,
        scroll_filter=qmodels.Filter(
            must=[
                qmodels.FieldCondition(
                    key="doc_id", match=qmodels.MatchValue(value=doc_id)
                )
            ]
        ),
        limit=10000,  # Get all chunks for the document
        with_payload=True,
    )

    chunk_cache = pg.fetch_chunks([str(point.id) for point in results])

    formatted_chunks = []
    for point in results:
        payload = point.payload
        chunk_payload = chunk_cache.get(str(point.id), {})
        formatted_chunks.append(
            {
                "chunk_id": str(point.id),
                "doc_id": payload.get("doc_id"),
                "text": clean_text(
                    chunk_payload.get("sys_text") or payload.get("sys_text", "")
                ),
                "page_num": chunk_payload.get("sys_page_num"),
                "headings": chunk_payload.get("sys_headings", []),
                "bbox": chunk_payload.get("sys_bbox", []),
                "section_type": payload.get("tag_section_type"),
                "score": 1.0,
            }
        )

    needs_translation = False
    if target_language and target_language.lower() != "en":
        # Check document language first to avoid unnecessary translation
        doc = pg.fetch_docs([doc_id]).get(str(doc_id))
        doc = normalize_document_payload(doc) if doc else None
        doc_lang = (doc.get("language") if doc else "en") or "en"
        needs_translation = not doc_lang.lower().startswith(target_language.lower())

    return formatted_chunks, needs_translation


@router.post("/documents/{doc_id}/reprocess-toc")
async def reprocess_document_toc(
    doc_id: str,
    request: Request,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    admin: Any = Depends(require_document_admin),
):
    """Reprocess TOC classification for a document and update chunk tags.

    NOTE: This does NOT change the document status - it only updates
    toc_classified and chunk section_type tags.
    """
    resolved_source = validate_data_source(data_source)
    try:
        task_module = sys.modules.get("pipeline.utilities.tasks", pipeline_tasks)
        # Enqueue the background task
        task = task_module.reprocess_document_toc.delay(
            doc_id=doc_id, data_source=resolved_source
        )
        logger.info(
            f"Triggered background TOC reprocess for doc {doc_id}, task_id={task.id}"
        )
        await record_admin_change(
            "document_toc_reprocess_started",
            admin,
            request,
            doc_id=doc_id,
            data_source=resolved_source,
            task_id=task.id,
        )

        return {
            "success": True,
            "message": "Background processing started",
            "task_id": str(task.id),
        }

    except Exception as e:
        raise server_error(e, "TOC reprocess error", logger) from e


@router.get("/queue/status", dependencies=_ADMIN_ONLY)
async def get_queue_status():
    """
    Get the status of the Celery queue (active, reserved, scheduled).
    """
    try:
        # Use the global celery_app instance directly
        # The import inside the function was causing an ImportError/circular dependency
        # because we are potentially in the main module or it's not importable this way.
        # Assuming celery_app is defined globally in this file (it usually is for FastAPI + Celery).

        # If celery_app is not global, we should check where it is initialized.
        # But generally in single-file or main.py setups, it's global.

        i = celery_app.control.inspect()

        # Timeout slightly in case workers are busy
        active = i.active() or {}
        reserved = i.reserved() or {}
        scheduled = i.scheduled() or {}

        _enrich_active_tasks(active)

        return {"active": active, "reserved": reserved, "scheduled": scheduled}
    except Exception as e:
        logger.error(f"Queue status error: {e}")
        return {"error": str(e), "active": {}, "reserved": {}, "scheduled": {}}


QUEUE_UNAVAILABLE = (
    "The processing queue can't be reached, so the document was not queued. "
    "Nothing about it has changed. Try again later."
)


def _queue_reprocess(
    db: Any,
    stored: Dict[str, Any],
    doc_id: str,
    filepath: str,
    source: str,
    replace_summary: bool,
) -> Any:
    """Mark the document queued and hand it to the pipeline worker.

    Its passages stay as they are: the indexer deletes them itself just
    before it writes the new ones, so the document stays searchable while it
    waits, and keeps them if the job never runs or fails before indexing. If
    the job can't be queued, the document gets back the status it had and the
    caller gets 503.
    """
    reset: Dict[str, Any] = {"sys_status": "queued", "sys_error_message": None}
    if replace_summary:
        reset[SUMMARY_USER_SET_FIELD] = False
    previous = {key: stored.get(key) for key in reset}
    db.update_document(doc_id, reset)

    # The Celery worker runs in the pipeline container.
    task_module = sys.modules.get("pipeline.utilities.tasks", pipeline_tasks)
    try:
        return task_module.reprocess_document.delay(doc_id, filepath, source)
    except Exception as exc:
        db.update_document(doc_id, previous)
        logger.exception("Reprocessing %s could not be queued", doc_id)
        raise HTTPException(status_code=503, detail=QUEUE_UNAVAILABLE) from exc


@router.post("/documents/{doc_id}/reprocess")
def reprocess_document(
    doc_id: str,
    request: Request,
    background: BackgroundTasks,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
    admin: Any = Depends(require_document_admin),
    replace_summary: bool = Query(
        False,
        description=(
            "Replace a summary written or edited in the app with a new pipeline "
            "summary; by default reprocessing keeps it"
        ),
    ),
):
    """
    Reprocess a document through the full pipeline (parse, summarize, tag, index).

    Marks the document queued and hands it to the pipeline worker. Its
    passages are not touched here (see _queue_reprocess).
    """
    # Declared sync on purpose: the body uses the synchronous Postgres and
    # Qdrant clients, so FastAPI runs it in the threadpool instead of
    # holding the event loop and stalling every other request.
    source = resolve_data_source(data_source)
    db = get_db_for_source(source)
    stored = db.get_document(doc_id)
    if not stored:
        raise HTTPException(status_code=404, detail="Document not found")
    doc = normalize_document_payload(stored)

    filepath = doc.get("filepath")
    if not filepath:
        raise HTTPException(status_code=400, detail="Document has no filepath")

    task = _queue_reprocess(db, stored, doc_id, filepath, source, replace_summary)
    background.add_task(
        record_admin_change,
        "document_reprocess_started",
        admin,
        request,
        doc_id=doc_id,
        data_source=source,
        replace_summary=replace_summary,
        task_id=task.id,
    )

    return {
        "success": True,
        "message": "Reprocessing queued",
        "doc_id": doc_id,
        "task_id": task.id,
    }


@router.get("/pdf/{doc_id}")
async def serve_pdf(
    doc_id: str,
    data_source: Optional[str] = Query(
        None, description="Data source (e.g., 'uneg', 'gcf')"
    ),
):
    """Serve PDF file for viewing"""
    try:
        # Resolve the path off the loop (synchronous Postgres), then let
        # FileResponse stream the file: reading a whole PDF into memory on the
        # event loop stalled every other request and spiked memory.
        pdf_path = await run_in_threadpool(_pdf_path_sync, doc_id, data_source)
        return FileResponse(
            pdf_path,
            media_type="application/pdf",
            headers={"Content-Disposition": "inline"},
        )
    except HTTPException:
        raise
    except Exception as e:
        raise server_error(e, "PDF serve error", logger) from e


def _pdf_path_sync(doc_id: str, data_source: Optional[str]) -> Path:
    """Resolve a document's PDF path; runs in a worker thread."""
    doc = None
    try:
        pg = get_pg_for_source(data_source)
        doc = pg.fetch_docs([doc_id]).get(str(doc_id))
        if doc:
            sys_data = doc.get("sys_data")
            if isinstance(sys_data, dict) and "sys_filepath" in sys_data:
                doc.setdefault("sys_filepath", sys_data.get("sys_filepath"))
    except Exception:
        doc = None
    if not doc:
        db = get_db_for_source(data_source)
        doc = db.get_document(doc_id) if db else None
    doc = normalize_document_payload(doc) if doc else doc
    if not doc or is_hidden(doc):
        raise _hidden_or_missing(doc)

    filepath = doc.get("filepath") or doc.get("sys_filepath")
    if not filepath:
        raise HTTPException(
            status_code=404, detail="PDF filepath not found in metadata"
        )

    # Convert relative path to absolute path
    pdf_path = Path(filepath)
    if not pdf_path.is_absolute():
        # Assume paths are relative to /app (Docker container working directory)
        pdf_path = Path("/app") / filepath

    if not pdf_path.exists():
        # The resolved path is server-internal; do not echo it back.
        raise HTTPException(status_code=404, detail="PDF file not found")

    return pdf_path


# Allowed file extensions for static file serving
ALLOWED_FILE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}


def _for_log(value: object) -> str:
    """``value`` as one line of log text, its line breaks written as ``\\r``
    and ``\\n``, so a value from a request can't start a fake log entry."""
    return str(value).replace("\r", "\\r").replace("\n", "\\n")


def _path_under_data(file_path: str) -> tuple[Path, Path]:
    """The real path of a requested file, and the same path from ``data/``.

    ``file_path`` comes from the address, so it is untrusted. Every step that
    reads it is here: it is decoded, put in its final form (``realpath``
    follows symbolic links and removes ``.`` and ``..``) and then refused
    unless that final path is inside the data folder. Nothing touches the file
    before that check.
    """
    # Security: URL decode the path to catch encoded traversal attempts
    # Double decode to catch double-encoding attacks (%252e%252e -> %2e%2e -> ..)
    decoded_path = unquote(unquote(file_path))

    # Reject null bytes which can be used for path truncation attacks
    if "\x00" in decoded_path or "\x00" in file_path:
        logger.warning("Null byte injection attempt blocked: %s", _for_log(file_path))
        raise HTTPException(status_code=400, detail="Invalid file path")

    # Check for path traversal sequences in decoded path
    if ".." in decoded_path:
        logger.warning("Path traversal attempt blocked: %s", _for_log(file_path))
        raise HTTPException(status_code=403, detail="Access denied")

    # Convert absolute path to relative if needed
    # Images may be stored with DATA_MOUNT_PATH prefix, need to convert to data/ prefix
    data_mount_path = os.environ.get("DATA_MOUNT_PATH") or "/mnt/files/evaluation-db"
    # Strip leading slash from both for comparison (since file_path comes from URL)
    data_mount_normalized = data_mount_path.lstrip("/")
    if data_mount_normalized and decoded_path.startswith(data_mount_normalized):
        # Replace mount path with 'data'
        decoded_path = "data" + decoded_path[len(data_mount_normalized) :]

    # Files are relative to APP_ROOT (defaults to /app)
    app_root = os.environ.get("APP_ROOT", "/app")
    data_folder = os.path.realpath(os.path.join(app_root, "data"))
    try:
        full_path = os.path.realpath(os.path.join(app_root, decoded_path))
    except (ValueError, OSError) as e:
        logger.warning(
            "Invalid path resolution: %s - %s", _for_log(file_path), _for_log(e)
        )
        raise HTTPException(status_code=400, detail="Invalid file path")

    # The separator matters: without it, a sibling folder named data-old
    # would count as inside data.
    if not full_path.startswith(data_folder + os.sep):
        logger.warning(
            "Path traversal attempt blocked (outside data dir): %s",
            _for_log(file_path),
        )
        raise HTTPException(status_code=403, detail="Access denied")

    return Path(full_path), Path(full_path).relative_to(data_folder)


@router.get("/file/{file_path:path}")
async def serve_file(file_path: str):
    """
    Serve static files (images, etc.) from the data directory.
    Used for table images and other extracted content.
    """
    try:
        full_path, relative = _path_under_data(file_path)

        # The first folder under data/ is the data source's storage name
        # (data_subdir): a signed-in user sees only their groups' images.
        check_request_grant(relative.parts[0])

        # Verify file extension is allowed
        if full_path.suffix.lower() not in ALLOWED_FILE_EXTENSIONS:
            logger.warning("Disallowed file type requested: %s", _for_log(file_path))
            raise HTTPException(status_code=403, detail="File type not allowed")

        if not full_path.exists():
            raise HTTPException(status_code=404, detail=f"File not found: {file_path}")

        # Determine media type based on extension
        suffix = full_path.suffix.lower()
        media_types = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".webp": "image/webp",
            ".svg": "image/svg+xml",
        }
        media_type = media_types.get(suffix, "application/octet-stream")

        # SVG files can contain embedded scripts and must not be rendered inline
        # by the browser — force download to prevent stored XSS via injected SVG.
        headers = {}
        if suffix == ".svg":
            headers["Content-Disposition"] = f'attachment; filename="{full_path.name}"'
            headers["X-Content-Type-Options"] = "nosniff"

        return FileResponse(str(full_path), media_type=media_type, headers=headers)
    except HTTPException:
        raise
    except Exception as e:
        raise server_error(e, "File serve error", logger) from e
