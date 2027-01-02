"""The report the integration tests search, and how it is processed.

conftest.py's `pipeline_processed` fixture calls `process_test_report` once per
test run, before the first test that needs the report, whichever file it is in.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from dotenv import load_dotenv
from qdrant_client.http.models import FieldCondition, Filter, MatchValue

from pipeline.db import Database
from pipeline.processors.scanning.scanner import _make_relative_path
from tests.integration.purge_test_doc import purge_test_document_data

load_dotenv()

DATA_SOURCE = "uneg"  # Use main data source
REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_DATA_DIR = Path(__file__).parent / "data"
METADATA_FILE = TEST_DATA_DIR / "metadata.json"
TEST_DOCUMENT_TITLE = "Independent Country Programme Evaluation: Liberia - Main Report"
RUN_PIPELINE_ON_HOST = os.getenv("RUN_PIPELINE_ON_HOST", "0") == "1"
PIPELINE_TIMEOUT_SECONDS = 1200


def load_test_document() -> Dict[str, Any]:
    """Load the report's metadata, with the path the pipeline stores for it."""
    metadata = json.loads(METADATA_FILE.read_text())
    metadata["expected_sys_filepath"] = _make_relative_path(
        str(Path(metadata["file_path"]).resolve())
    )
    return metadata


def purge_test_report() -> None:
    """Remove every document and chunk with the report's title."""
    if os.getenv("SKIP_PURGE", "0") == "1":
        print("\n🧹 SKIP_PURGE=1 - keeping the test report already stored")
        return
    purge_test_document_data(
        data_source=DATA_SOURCE,
        title=TEST_DOCUMENT_TITLE,
        metadata_path=str(METADATA_FILE),
    )


def _chunk_filter(doc_id: Any) -> Filter:
    return Filter(
        must=[FieldCondition(key="doc_id", match=MatchValue(value=str(doc_id)))]
    )


def _stored_report(db: Database, metadata: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    return db.pg.fetch_doc_by_sys_filepath(metadata["expected_sys_filepath"])


def _pipeline_command() -> List[str]:
    """The pipeline in this container, or the host script when asked for."""
    if not RUN_PIPELINE_ON_HOST:
        return [sys.executable, "-m", "pipeline.orchestrator"]
    if Path("/.dockerenv").exists():
        pytest.fail(
            "RUN_PIPELINE_ON_HOST=1 requires running tests on the host, "
            "not inside Docker."
        )
    return [str(REPO_ROOT / "scripts/pipeline/run_pipeline_host.sh")]


def _run_pipeline(*arguments: str) -> None:
    command = _pipeline_command() + ["--data-source", DATA_SOURCE, *arguments]
    env = os.environ.copy()
    if not RUN_PIPELINE_ON_HOST:
        env["PYTHONPATH"] = str(REPO_ROOT)
        env["EMBEDDING_API_URL"] = ""
    print(f"\n🚀 Running the pipeline: {' '.join(arguments)}\n" + "=" * 70)
    start_time = time.time()
    result = subprocess.run(command, timeout=PIPELINE_TIMEOUT_SECONDS, env=env)
    elapsed = time.time() - start_time
    print("=" * 70)
    if result.returncode != 0:
        pytest.fail(
            f"Pipeline failed with return code {result.returncode} "
            f"after {elapsed:.1f}s"
        )
    print(f"\n✅ Pipeline completed in {elapsed:.1f}s")


def _reprocess(db: Database, doc_id: Any) -> None:
    """Process a stored report again in place, so it keeps its document ID."""
    db.client.delete(
        collection_name=f"chunks_{DATA_SOURCE}", points_selector=_chunk_filter(doc_id)
    )
    db.update_document(
        doc_id,
        {
            "sys_status": "downloaded",
            "sys_error_message": None,
            "is_duplicate": False,
        },
        wait=True,
    )
    _run_pipeline("--file-id", str(doc_id), "--skip-download", "--skip-scan")


def process_test_report(metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Run the report through the whole pipeline and return what was stored.

    SKIP_PIPELINE=1 uses the report already stored instead.
    """
    db = Database(data_source=DATA_SOURCE)
    stored = _stored_report(db, metadata)
    if os.getenv("SKIP_PIPELINE", "0") == "1":
        print("\n⏭️  SKIP_PIPELINE=1 - using the test report already stored")
    elif stored:
        _reprocess(db, stored["doc_id"])
    else:
        report_path = str(Path(metadata["file_path"]).resolve())
        _run_pipeline("--report", report_path, "--skip-download")

    doc = _stored_report(db, metadata)
    if not doc:
        pytest.fail(f"Document not found: {metadata['expected_sys_filepath']}")
    if doc.get("sys_status") not in ["parsed", "summarized", "indexing", "indexed"]:
        pytest.fail(
            f"Document status is '{doc.get('sys_status')}', expected at least 'parsed'"
        )
    chunk_count = db.client.count(
        collection_name=f"chunks_{DATA_SOURCE}",
        count_filter=_chunk_filter(doc["doc_id"]),
        exact=True,
    ).count
    if chunk_count == 0:
        pytest.fail("Test document has 0 chunks after processing")
    print(f"✅ Document {doc['doc_id']} processed: {chunk_count} chunks")
    return {
        "doc_id": doc["doc_id"],
        "title": doc.get("map_title", metadata["title"]),
        "status": doc.get("sys_status"),
        "chunk_count": chunk_count,
    }
