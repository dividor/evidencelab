"""Processing helpers for pipeline orchestration."""

import logging
import multiprocessing
import time
from typing import Any, Dict, Optional, Tuple

from psycopg2 import sql

from pipeline.orchestrator.core_docs import (
    apply_filters,
    collect_docs_by_stage,
    dedupe_docs_by_id,
    get_partition_slice,
    sort_recent_first,
)
from pipeline.orchestrator.worker import (
    _generate_processing_log,
    init_worker,
    process_document_wrapper,
)
from pipeline.orchestrator.worker_memory_cap import (
    WorkerMemoryWatchdog,
    max_worker_memory_mb,
)
from pipeline.utilities.disk_space import (
    DiskSpaceExhausted,
    ensure_disk_space,
    result_reports_disk_full,
)

logger = logging.getLogger(__name__)


def run_processing(orchestrator, limit: Optional[int] = None) -> Dict[str, Any]:
    """
    Run per-document processing using ProcessPoolExecutor.
    """
    steps = _build_processing_steps(orchestrator)

    step_desc = " → ".join(steps)
    logger.info("STEP: Per-Document Processing (%s)", step_desc)
    if orchestrator.partition:
        logger.info("Partition: %s", orchestrator.partition)
    logger.info("=" * 60)

    docs_to_process = _collect_documents(orchestrator)

    if not docs_to_process:
        logger.info("No documents found for processing.")
        return {"processed": 0, "success": 0, "failed": 0}

    docs_to_process = dedupe_docs_by_id(docs_to_process)
    docs_to_process = apply_filters(
        docs_to_process, orchestrator.agency, orchestrator.report
    )
    if not docs_to_process:
        return {"processed": 0, "success": 0, "failed": 0}

    if orchestrator.recent_first:
        docs_to_process = sort_recent_first(docs_to_process)

    if orchestrator.partition:
        docs_to_process = get_partition_slice(
            docs_to_process, orchestrator.partition_num, orchestrator.partition_total
        )

    if limit:
        docs_to_process = docs_to_process[:limit]

    logger.info("Found %s documents to process", len(docs_to_process))

    stats = {"processed": 0, "success": 0, "failed": 0}

    if orchestrator.workers > 1:
        _process_docs_parallel(orchestrator, docs_to_process, stats)
    else:
        _process_docs_sequential(orchestrator, docs_to_process, stats)

    logger.info(
        "\n✅ Processing complete: %s/%s succeeded",
        stats["success"],
        stats["processed"],
    )
    return stats


def mark_as_stopped(orchestrator, doc_id: str, reason: str) -> None:
    """Mark a document as stopped in the DB due to worker crash/timeout."""
    try:
        if not hasattr(orchestrator.db, "update_document"):
            logger.warning(
                "Skipping stop update for doc %s (db has no update_document)", doc_id
            )
            return
        orchestrator.db.update_document(
            doc_id,
            {
                "sys_status": "stopped",
                "sys_error_message": reason,
                "sys_last_updated": time.time(),
            },
            wait=True,
        )
        logger.warning("⚠️ Marked doc %s as STOPPED: %s", doc_id, reason)
        try:
            doc = orchestrator.db.get_document(doc_id)
            if doc and doc.get("sys_parsed_folder"):
                _generate_processing_log(doc_id, doc.get("sys_parsed_folder"))
        except (OSError, RuntimeError, ValueError) as exc:
            logger.error("Failed to generate logs for stopped doc %s: %s", doc_id, exc)
    except (OSError, RuntimeError, ValueError) as exc:
        logger.error("Failed to mark doc %s as stopped: %s", doc_id, exc)


def _build_processing_steps(orchestrator) -> list[str]:
    steps = []
    if not orchestrator.skip_parse:
        steps.append("Parse")
    if not orchestrator.skip_summarize:
        steps.append("Summarize")
    if not orchestrator.skip_tag:
        steps.append("Tag")
    if not orchestrator.skip_index:
        steps.append("Index")
    return steps


def _resolve_metadata_id(db, metadata_id: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    """Look up a document by source metadata ID in Postgres.

    When ``--file-id`` is a source metadata ID (e.g. "34364658") rather than
    a database UUID, search ``src_doc_raw_metadata`` for a matching ``id``,
    ``node_id``, or ``doc_id`` field and return the resolved UUID + payload.
    """
    if not hasattr(db, "pg") or not db.pg:
        return None
    try:
        query = sql.SQL(
            "SELECT doc_id FROM {} "
            "WHERE src_doc_raw_metadata->>'id' = %s "
            "   OR src_doc_raw_metadata->>'node_id' = %s "
            "   OR src_doc_raw_metadata->>'doc_id' = %s "
            "LIMIT 1"
        ).format(sql.Identifier(db.pg.docs_table))
        with db.pg._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (metadata_id, metadata_id, metadata_id))
                row = cur.fetchone()
        if not row:
            return None
        doc_uuid = str(row[0])
        doc = db.get_document(doc_uuid)
        if doc:
            return doc_uuid, doc
    except Exception as exc:
        logger.warning("Failed to resolve metadata ID %s: %s", metadata_id, exc)
    return None


def _collect_documents(orchestrator) -> list:
    if orchestrator.doc_id:
        logger.info("Targeting specific document ID: %s", orchestrator.doc_id)
        doc = orchestrator.db.get_document(orchestrator.doc_id)
        if doc:
            doc["id"] = orchestrator.doc_id
            return [doc]

        # Fallback: if doc_id is a source metadata ID (not a UUID),
        # try to resolve it via Postgres src_doc_raw_metadata
        resolved = _resolve_metadata_id(orchestrator.db, orchestrator.doc_id)
        if resolved:
            doc_uuid, doc_payload = resolved
            logger.info("Resolved metadata ID %s → %s", orchestrator.doc_id, doc_uuid)
            orchestrator.doc_id = doc_uuid
            doc_payload["id"] = doc_uuid
            return [doc_payload]

        logger.error("Document %s not found in DB", orchestrator.doc_id)
        return []

    return collect_docs_by_stage(
        orchestrator.db,
        orchestrator.skip_index,
        orchestrator.skip_tag,
        orchestrator.skip_summarize,
        orchestrator.skip_parse,
        orchestrator.report,
        orchestrator.recent_first,
        ocr_fallback=getattr(orchestrator, "ocr_fallback", False),
    )


def _process_docs_parallel(orchestrator, docs_to_process: list, stats: Dict[str, int]):
    logger.info(
        "Using %s parallel workers (multiprocessing.Pool)", orchestrator.workers
    )
    ctx = multiprocessing.get_context("spawn")
    ensure_disk_space(orchestrator.data_dir, "before starting workers")

    with ctx.Pool(
        processes=orchestrator.workers,
        initializer=init_worker,
        initargs=(
            orchestrator.data_source,
            orchestrator.skip_parse,
            orchestrator.skip_summarize,
            orchestrator.skip_index,
            orchestrator.skip_tag,
            orchestrator.save_chunks,
            orchestrator.pipeline_config,
        ),
        maxtasksperchild=5,
    ) as pool:
        pending_results = {}
        for doc in docs_to_process:
            res = pool.apply_async(process_document_wrapper, (doc,))
            pending_results[doc.get("id")] = (res, doc)

        logger.info("Submitted %s tasks to pool...", len(pending_results))

        worker_timeout = orchestrator.pipeline_config.get("processing_timeout", 7200)

        # Documents whose worker was killed for exceeding the memory cap. The
        # pool never completes a killed task, so the collector must not wait
        # ``worker_timeout`` for one of these.
        killed: set = set()
        watchdog = WorkerMemoryWatchdog(
            max_worker_memory_mb(),
            on_breach=lambda pid, doc_id, mb: _fail_memory_capped_doc(
                orchestrator, killed, pid, doc_id, mb
            ),
        )
        watchdog.start()
        try:
            for doc_id, (res, doc) in pending_results.items():
                result = _collect_result(
                    orchestrator, doc_id, res, worker_timeout, stats, killed
                )
                # Raising inside the ``with ctx.Pool`` block terminates the pool,
                # abandoning the queued tasks instead of failing them one by one.
                _stop_if_disk_full(orchestrator, doc_id, result)
        finally:
            watchdog.stop()


def _fail_memory_capped_doc(
    orchestrator, killed: set, pid: int, doc_id: Optional[str], footprint_mb: int
) -> None:
    """Record a worker killed by the memory cap and fail its document."""
    if doc_id:
        killed.add(doc_id)
        _mark_failed(
            orchestrator,
            doc_id,
            f"Worker {pid} exceeded PIPELINE_MAX_WORKER_MEMORY_MB "
            f"({footprint_mb} MB > {max_worker_memory_mb()} MB) and was killed",
        )
    else:
        logger.error(
            "Worker %s was killed at %s MB but carried no document id in its title",
            pid,
            footprint_mb,
        )


def _mark_failed(orchestrator, doc_id: str, reason: str) -> None:
    """Mark a document parse_failed with an explicit reason."""
    if not hasattr(orchestrator.db, "update_document"):
        logger.warning(
            "Skipping failure update for doc %s (db has no update_document)", doc_id
        )
        return
    orchestrator.db.update_document(
        doc_id,
        {
            "sys_status": "parse_failed",
            "sys_error_message": reason,
            "sys_last_updated": time.time(),
        },
        wait=True,
    )
    logger.warning("⚠️ Marked doc %s as parse_failed: %s", doc_id, reason)


def _wait_for_result(res, doc_id: str, worker_timeout: int, killed: set) -> bool:
    """Wait for ``res`` in short slices. True when ready; False when its worker
    was killed by the memory cap. Raises TimeoutError after ``worker_timeout``."""
    deadline = time.time() + worker_timeout
    while True:
        if res.ready():
            return True
        if doc_id in killed:
            return False
        if time.time() >= deadline:
            raise TimeoutError(f"no result for {doc_id} within {worker_timeout}s")
        res.wait(min(5.0, max(0.0, deadline - time.time())))


def _collect_result(
    orchestrator,
    doc_id: str,
    res,
    worker_timeout: int,
    stats: Dict[str, int],
    killed: Optional[set] = None,
):
    """Wait for one worker result, record it in ``stats``, and return it (or None)."""
    try:
        if not _wait_for_result(
            res, doc_id, worker_timeout, killed if killed is not None else set()
        ):
            # Already marked parse_failed by the memory watchdog; nothing to wait for.
            stats["processed"] += 1
            stats["failed"] += 1
            return None
        result = res.get(timeout=0)
    except (multiprocessing.context.TimeoutError, TimeoutError):
        logger.error(
            "❌ Worker timed out or hung processing doc %s (possible OOM)", doc_id
        )
        mark_as_stopped(orchestrator, doc_id, "Worker Timeout/OOM")
        stats["failed"] += 1
        return None
    except (OSError, RuntimeError, ValueError) as exc:
        logger.error("❌ Worker crashed processing doc %s: %s", doc_id, exc)
        mark_as_stopped(orchestrator, doc_id, f"Worker Crash: {exc}")
        stats["failed"] += 1
        return None
    except Exception as exc:
        logger.error(
            "❌ Worker failed processing doc %s: %s: %s",
            doc_id,
            type(exc).__name__,
            exc,
        )
        mark_as_stopped(
            orchestrator, doc_id, f"Worker Error: {type(exc).__name__}: {exc}"
        )
        stats["failed"] += 1
        return None

    _record_result(orchestrator, doc_id, result, stats)
    return result


def _record_result(
    orchestrator, doc_id: str, result: Dict[str, Any], stats: Dict[str, int]
) -> None:
    stats["processed"] += 1
    if "error" in result:
        stats["failed"] += 1
        mark_as_stopped(
            orchestrator,
            doc_id,
            f"Worker Error: {result.get('error', 'Unknown error')}",
        )
    elif result.get("stages"):
        if all(s.get("success", False) for s in result["stages"].values()):
            stats["success"] += 1
        else:
            stats["failed"] += 1


def _stop_if_disk_full(orchestrator, doc_id: str, result) -> None:
    """Stop the feed when the data disk is full: a worker ENOSPC is definitive,
    and otherwise the free-space floor is checked after every document."""
    if result_reports_disk_full(result):
        raise DiskSpaceExhausted(
            f"Document {doc_id} failed with 'No space left on device' on the data "
            f"disk at {orchestrator.data_dir!r}. Stopping the run so the remaining "
            "queue is not failed the same way. Free space, then reset interrupted "
            "documents with scripts/pipeline/reset_failed_statuses.py --include-stuck."
        )
    ensure_disk_space(orchestrator.data_dir, f"after document {doc_id}")


def _process_docs_sequential(
    orchestrator, docs_to_process: list, stats: Dict[str, int]
):
    logger.info("Running sequentially (1 worker)")
    logger.info(
        "Worker memory cap (PIPELINE_MAX_WORKER_MEMORY_MB) applies to parallel runs "
        "only; a sequential run processes documents in this process."
    )
    init_worker(
        orchestrator.data_source,
        orchestrator.skip_parse,
        orchestrator.skip_summarize,
        orchestrator.skip_index,
        orchestrator.skip_tag,
        orchestrator.save_chunks,
        orchestrator.pipeline_config,
    )

    for doc in docs_to_process:
        ensure_disk_space(orchestrator.data_dir, f"before document {doc.get('id')}")
        result = None
        try:
            result = process_document_wrapper(doc)
            stats["processed"] += 1
            if "error" in result:
                stats["failed"] += 1
                mark_as_stopped(
                    orchestrator,
                    doc.get("id"),
                    f"Worker Error: {result.get('error', 'Unknown error')}",
                )
            elif result["stages"]:
                if all(s.get("success", False) for s in result["stages"].values()):
                    stats["success"] += 1
                else:
                    stats["failed"] += 1
        except (OSError, RuntimeError, ValueError) as exc:
            logger.error("Error processing %s: %s", doc.get("title"), exc)
            stats["processed"] += 1
            stats["failed"] += 1
            mark_as_stopped(orchestrator, doc.get("id"), f"Worker Crash: {exc}")
        _stop_if_disk_full(orchestrator, doc.get("id"), result)
