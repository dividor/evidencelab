"""How ScanProcessor updates a document it has seen before.

A re-scanned document can have new metadata or a new file. These helpers
merge its new fields into the search index, remove the fields its source no
longer has, and queue it for a fresh parse when its file changed.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from qdrant_client.http import models

logger = logging.getLogger(__name__)


def _split_cleared(payload: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Split a payload into the fields to set and the fields to remove (``None``)."""
    values = {key: value for key, value in payload.items() if value is not None}
    cleared = sorted(key for key, value in payload.items() if value is None)
    return values, cleared


class ScannerUpdateMixin:
    """Mixin for ScanProcessor: updates to documents already stored."""

    db: Any
    pg: Any

    def _merge_document_payload(self, doc_id: str, payload: Dict[str, Any]) -> None:
        """Merge scanned fields into an existing document point.

        A field given as ``None`` no longer has a value, so it is removed
        from the point rather than kept with its old value.
        """
        values, cleared = _split_cleared(payload)
        try:
            if values:
                self.db.client.set_payload(
                    collection_name=self.db.documents_collection,
                    payload=values,
                    points=[doc_id],
                    wait=False,
                )
            if cleared:
                self.db.client.delete_payload(
                    collection_name=self.db.documents_collection,
                    keys=cleared,
                    points=[doc_id],
                    wait=False,
                )
        except Exception as exc:
            logger.error("Failed to merge payload for %s: %s", doc_id, exc)

    def _previous_metadata(
        self, doc_id: str, existing: Optional[Dict[str, Any]]
    ) -> Optional[Dict[str, Any]]:
        """The source metadata stored for an existing document; ``None`` for a new one."""
        if existing is None:
            return None
        if not self.pg:
            return {}
        return self.pg.fetch_doc_raw_metadata(doc_id)

    def _apply_change_side_effects(self, doc_id: str, change_type: str) -> None:
        """React to a document whose file content changed.

        The scanner records the new checksum, but nothing downstream re-reads
        it: the document keeps its status and its stale chunks. Reset it to
        ``downloaded`` and clear the parsed output so the normal stage
        collection picks it up for a fresh parse.
        """
        if change_type not in ("file", "both"):
            return
        logger.info("  ♻️  Content changed, queueing re-parse: %s", doc_id)
        try:
            removed = self.db.delete_document_chunks(doc_id)
            if removed:
                logger.info("     removed %s stale chunks", removed)
        except Exception as exc:
            logger.error("Failed to delete chunks for %s: %s", doc_id, exc)
        if self.pg:
            try:
                self.pg.merge_doc_sys_fields(
                    doc_id=doc_id,
                    sys_fields={
                        "sys_status": "downloaded",
                        "sys_parsed_folder": None,
                        "sys_chunk_count": 0,
                        "sys_error_message": None,
                    },
                )
            except Exception as exc:
                logger.error("Failed to reset status for %s: %s", doc_id, exc)

    def _propagate_to_chunks(
        self, doc_id: str, qdrant_metadata: Dict[str, Any]
    ) -> None:
        """Push changed document fields onto the document's chunk payloads.

        The indexer denormalises ``src_*``, ``map_*``, ``tag_*`` and
        ``sys_language`` onto every chunk so search can filter without a join.
        A metadata-only change never reaches them otherwise, leaving search
        filters matching the old values. A field given as ``None`` no longer
        has a value, so it is removed from the chunks.
        """
        values, cleared = _split_cleared(
            {
                key: value
                for key, value in qdrant_metadata.items()
                if key.startswith(("src_", "map_"))
            }
        )
        if not values and not cleared:
            return
        chunks = models.Filter(
            must=[
                models.FieldCondition(
                    key="doc_id", match=models.MatchValue(value=doc_id)
                )
            ]
        )
        try:
            if values:
                self.db.client.set_payload(
                    collection_name=self.db.chunks_collection,
                    payload=values,
                    points=chunks,
                    wait=False,
                )
            if cleared:
                self.db.client.delete_payload(
                    collection_name=self.db.chunks_collection,
                    keys=cleared,
                    points=chunks,
                    wait=False,
                )
        except Exception as exc:
            logger.error("Failed to propagate fields to chunks of %s: %s", doc_id, exc)
