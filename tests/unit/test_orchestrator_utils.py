from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import pipeline.orchestrator.worker as orchestrator


def _memory_available_gb(gb: int):
    return SimpleNamespace(available=gb * 1024 * 1024 * 1024)


def test_process_document_wrapper_returns_error_without_db(monkeypatch):
    monkeypatch.setattr(orchestrator, "_worker_context", {})
    monkeypatch.setattr(
        orchestrator.psutil, "virtual_memory", lambda: _memory_available_gb(4)
    )

    result = orchestrator.process_document_wrapper({"id": "doc-1", "title": "Title"})

    assert result == {"error": "Worker not initialized"}


def test_process_document_wrapper_times_out_on_low_memory(monkeypatch):
    monkeypatch.setattr(orchestrator, "_worker_context", {"db": MagicMock()})
    monkeypatch.setattr(
        orchestrator.psutil, "virtual_memory", lambda: _memory_available_gb(0)
    )
    monkeypatch.setattr(orchestrator.random, "uniform", lambda *_: 0)
    monkeypatch.setattr(orchestrator.time, "sleep", lambda *_: None)

    times = iter([0, 3601])
    monkeypatch.setattr(orchestrator.time, "time", lambda: next(times))

    result = orchestrator.process_document_wrapper({"id": "doc-2", "title": "Title"})

    assert result == {"error": "OOM Protection: Timeout waiting for memory"}


def test_process_document_wrapper_returns_basic_result(monkeypatch):
    monkeypatch.setattr(orchestrator, "_worker_context", {"db": MagicMock()})
    monkeypatch.setattr(
        orchestrator.psutil, "virtual_memory", lambda: _memory_available_gb(4)
    )

    result = orchestrator.process_document_wrapper({"id": "doc-3", "map_title": "Doc"})

    assert result["doc_id"] == "doc-3"
    assert result["title"] == "Doc"
    assert result["stages"] == {}


def test_generate_processing_log_skips_missing_folder(monkeypatch):
    monkeypatch.setattr(
        orchestrator.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("subprocess.run should not be called"),
    )

    orchestrator._generate_processing_log("doc-4", None)


def _failed_index(message, error="Failed to delete existing chunks"):
    return {
        "success": False,
        "updates": {"sys_status": "index_failed", "sys_error_message": message},
        "error": error,
    }


def test_index_failure_when_logged_then_includes_the_cause(monkeypatch, caplog):
    monkeypatch.setattr(orchestrator, "_worker_context", {})
    indexer = MagicMock()
    indexer.process_document.return_value = _failed_index(
        "Failed to delete existing chunks: Server disconnected without sending a response."
    )
    db = MagicMock()
    db.get_document.return_value = None
    doc = {"id": "doc-3", "sys_status": "tagged"}

    with caplog.at_level("ERROR", logger=orchestrator.logger.name):
        orchestrator._run_index_stage(
            indexer, None, db, doc, {"title": "Title", "stages": {}}
        )

    assert "Server disconnected without sending a response" in caplog.text
    assert "Index failed" in caplog.text


def test_failure_detail_when_no_message_stored_then_the_short_reason():
    assert (
        orchestrator._failure_detail({"error": "Parse timed out"}) == "Parse timed out"
    )
