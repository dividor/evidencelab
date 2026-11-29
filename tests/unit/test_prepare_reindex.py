"""Tests for scripts/pipeline/prepare_reindex.py (re-index a restored data source)."""

from unittest.mock import MagicMock

import pytest

from scripts.pipeline import prepare_reindex as pr

pytestmark = pytest.mark.unit


def _database(docs):
    db = MagicMock()
    db.documents_collection = "documents_wfp"
    db.chunks_collection = "chunks_wfp"
    db.pg.fetch_docs_by_status.return_value = docs
    factory = MagicMock(return_value=db)
    return factory, db


class TestPrepareReindex:
    def test_prepare_reindex_when_dry_run_then_counts_and_changes_nothing(self):
        factory, db = _database([{"id": "a"}, {"id": "b"}])
        assert pr.prepare_reindex("wfp", dry_run=True, database=factory) == 2
        factory.assert_called_once_with(data_source="wfp")
        db.pg.fetch_docs_by_status.assert_called_once_with(status="indexed")
        db.clear_all_data.assert_not_called()
        db.pg.merge_doc_sys_fields.assert_not_called()

    def test_prepare_reindex_when_run_then_index_emptied_and_docs_marked_tagged(self):
        factory, db = _database([{"id": "a"}, {"id": 7}])
        assert pr.prepare_reindex("wfp", database=factory) == 2
        db.clear_all_data.assert_called_once_with()
        marked = [
            (c.kwargs["doc_id"], c.kwargs["sys_fields"]["sys_status"])
            for c in db.pg.merge_doc_sys_fields.call_args_list
        ]
        assert marked == [("a", "tagged"), ("7", "tagged")]
        assert all(
            "sys_last_updated" in c.kwargs["sys_fields"]
            for c in db.pg.merge_doc_sys_fields.call_args_list
        )

    def test_prepare_reindex_when_no_indexed_docs_then_index_still_emptied(self):
        factory, db = _database([])
        assert pr.prepare_reindex("wfp", database=factory) == 0
        db.clear_all_data.assert_called_once_with()
        db.pg.merge_doc_sys_fields.assert_not_called()


def test_add_model_keeps_existing_vectors_payloads_and_document_statuses(monkeypatch):
    import sys

    import numpy as np
    from qdrant_client import QdrantClient, models

    client = QdrantClient(":memory:")
    factory, db = _database([])
    db.client = client
    for name in [db.chunks_collection, db.documents_collection]:
        client.create_collection(
            name,
            vectors_config={"titan": models.VectorParams(size=2, distance="Cosine")},
        )
        client.upsert(
            name,
            [
                models.PointStruct(
                    id=1, vector={"titan": [1.0, 0.0]}, payload={"keep": "yes"}
                )
            ],
        )
    db.pg.fetch_chunks.return_value = {"1": {"sys_text": "synthetic evidence"}}
    service = MagicMock()
    model = service.return_value.get_model.return_value
    model.embed.return_value = [np.ones(1536, dtype=np.float32)]
    monkeypatch.setattr(pr, "Database", factory)
    monkeypatch.setattr(pr, "EmbeddingService", service)
    slot = "aws_cohere_embed_v4_1536"
    args = ["prepare_reindex", "--data-source", "wfp", "--add-model", slot]
    monkeypatch.setattr(sys, "argv", args + ["--dry-run"])
    pr.main()
    service.assert_not_called()
    assert slot not in client.get_collection(db.chunks_collection).config.params.vectors
    monkeypatch.setattr(sys, "argv", args)
    pr.main()
    pr.main()
    factory.assert_called_with(data_source="wfp", existing_only=True)
    model.embed.assert_called_once_with(["synthetic evidence"])
    for name in [db.chunks_collection, db.documents_collection]:
        (point,) = client.retrieve(name, ids=[1], with_vectors=True)
        assert point.payload == {"keep": "yes"}
        assert point.vector["titan"] == [1.0, 0.0]
    assert (
        len(
            client.retrieve(db.chunks_collection, ids=[1], with_vectors=True)[0].vector[
                slot
            ]
        )
        == 1536
    )
    db.clear_all_data.assert_not_called()
    db.pg.merge_doc_sys_fields.assert_not_called()
