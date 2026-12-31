"""Saving a re-scanned document, against the real database.

Stores a document as the scanner does, adds what the later pipeline stages
write (a summary, tags, stored fields and stage records), then saves it again
as the scanner does when the document's source metadata has changed. The
second save must keep everything the later stages wrote and clear the source
field the new metadata no longer has. The document is deleted afterwards.

Requires the Docker stack (Postgres).
"""

import uuid
from types import SimpleNamespace
from typing import Any, Dict

import pytest
from psycopg2 import sql

from pipeline.db.postgres_client import PostgresClient

pytestmark = [pytest.mark.integration]

DATA_SOURCE = "uneg"
SUMMARY = "Written by the pipeline."
TAGS = {"sdg": ["SDG 2"], "cross_cutting_theme": ["Gender"]}
LATER_STAGES = {
    "parse": {"success": True, "at": "2026-01-02T00:00:00"},
    "tag": {"success": True, "at": "2026-01-03T00:00:00"},
}


def _scanner_save(pg: PostgresClient, doc, country, scanned_at: str) -> None:
    """Save the document the way the scanner's _upsert_doc_payload does."""
    pg.upsert_doc(
        doc_id=doc.id,
        src_doc_raw_metadata={"title": doc.title, "country": country},
        map_fields={"map_title": doc.title, "map_country": country},
        sys_summary=None,
        sys_fields={
            "sys_filepath": f"/data/{DATA_SOURCE}/{doc.id}.pdf",
            "sys_status": "indexed",
            "sys_metadata_checksum": scanned_at,
            "sys_stages": {"download": {"success": True, "at": scanned_at}},
        },
    )


def _stored(pg: PostgresClient, doc_id: str) -> Dict[str, Any]:
    query = sql.SQL(
        "SELECT sys_summary, sys_taxonomies, sys_data, sys_stages, map_country,"
        " map_title, sys_page_count FROM {table} WHERE doc_id = %s"
    ).format(table=sql.Identifier(pg.docs_table))
    with pg._get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(query, [doc_id])
            names = [column.name for column in cur.description]
            return dict(zip(names, cur.fetchone()))


@pytest.fixture
def processed_document():
    """A scanned document that the later stages have processed."""
    pg = PostgresClient(DATA_SOURCE)
    # The tables and columns the pipeline sets up before its first scan.
    pg.ensure_sidecar_tables()
    doc_id = str(uuid.uuid4())
    doc = SimpleNamespace(id=doc_id, title=f"Rescan integration test {doc_id[:8]}")
    _scanner_save(pg, doc, "Global", "first scan")
    stages = {"download": {"success": True, "at": "first scan"}, **LATER_STAGES}
    pg.merge_doc_sys_fields(
        doc_id=doc_id,
        sys_fields={"sys_page_count": 12, "sys_stages": stages},
        sys_summary=SUMMARY,
        sys_taxonomies=TAGS,
    )
    try:
        yield SimpleNamespace(pg=pg, doc=doc)
    finally:
        pg.delete_docs_by_title(doc.title)


def test_rescan_when_metadata_changed_then_processed_fields_kept(processed_document):
    pg, doc = processed_document.pg, processed_document.doc

    _scanner_save(pg, doc, "Kenya", "second scan")

    row = _stored(pg, doc.id)
    assert row["sys_summary"] == SUMMARY
    assert row["sys_taxonomies"] == TAGS
    assert row["sys_page_count"] == 12, "a column the save didn't name is kept"
    assert row["sys_data"]["sys_page_count"] == 12, "other sys_data keys are kept"
    assert row["sys_data"]["sys_metadata_checksum"] == "second scan"
    for stages in (row["sys_stages"], row["sys_data"]["sys_stages"]):
        assert stages["download"]["at"] == "second scan", "the scan's stage is new"
        for name, record in LATER_STAGES.items():
            assert stages[name] == record, f"{name} stage record is kept"
    assert row["map_country"] == "Kenya"


def test_rescan_when_source_drops_a_value_then_column_cleared(processed_document):
    pg, doc = processed_document.pg, processed_document.doc

    _scanner_save(pg, doc, None, "second scan")

    row = _stored(pg, doc.id)
    assert row["map_country"] is None
    assert row["map_title"] == doc.title
    assert row["sys_taxonomies"] == TAGS
