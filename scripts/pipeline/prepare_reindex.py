"""Prepare a restored data source for rebuilding its search index.

After deploy/aws/scripts/restore-data.sh has loaded another deployment's
database, the data source's documents are marked `indexed`, but this
deployment's Qdrant collections don't hold them, or hold vectors from another
embedding model. This script:

1. empties and recreates the data source's Qdrant collections, and
2. marks every `indexed` document `tagged`, which the pipeline indexes next,
   without parsing, summarising or tagging it again:

       python -m pipeline.orchestrator --data-source <name> --skip-download \\
           --skip-scan --skip-parse --skip-summarize --skip-tag

To add a named Cohere vector in place, use --add-model. Existing vectors and
payloads are preserved. Only chunks missing the selected vector are embedded.

    python -m scripts.pipeline.prepare_reindex --data-source wfp \
        --add-model aws_cohere_embed_v4_1536 [--dry-run]

Full rebuild usage:
    python scripts/pipeline/prepare_reindex.py --data-source wfp [--dry-run]

--dry-run counts the documents and changes nothing.
"""

import argparse
import time
from typing import Callable

from pipeline.db import DB_VECTORS
from pipeline.db.database import Database
from pipeline.utilities.embedding_service import EmbeddingService
from scripts.pipeline.add_embedding_vectors import add_embedding_vectors

FROM_STATUS = "indexed"
TO_STATUS = "tagged"


def prepare_reindex(
    data_source: str,
    dry_run: bool = False,
    database: Callable[..., Database] = Database,
) -> int:
    """Empty the data source's search index and mark its documents for indexing.

    Returns how many documents were (or, with DRY_RUN, would be) marked.
    """
    db = database(data_source=data_source)
    docs = db.pg.fetch_docs_by_status(status=FROM_STATUS)
    print(f"{len(docs)} documents are marked '{FROM_STATUS}' in {data_source}")
    if dry_run:
        print("Dry run: nothing changed")
        return len(docs)

    db.clear_all_data()
    print(
        f"Emptied the Qdrant collections {db.documents_collection} and {db.chunks_collection}"
    )
    for doc in docs:
        db.pg.merge_doc_sys_fields(
            doc_id=str(doc["id"]),
            sys_fields={"sys_status": TO_STATUS, "sys_last_updated": time.time()},
        )
    print(
        f"Marked {len(docs)} documents '{TO_STATUS}': the pipeline's next run indexes them"
    )
    return len(docs)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Empty a data source's search index and mark its documents for indexing."
    )
    parser.add_argument(
        "--data-source", required=True, help="its folder name, e.g. wfp"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="count only; change nothing"
    )
    parser.add_argument(
        "--add-model",
        choices=sorted(DB_VECTORS),
        help="Add missing Cohere vectors in place and preserve existing data.",
    )
    args = parser.parse_args()
    if args.add_model:
        cfg = DB_VECTORS[args.add_model]
        if not cfg["model_id"].startswith("cohere.embed"):
            parser.error("--add-model requires a Cohere embedding model")
        db = Database(data_source=args.data_source, existing_only=True)
        embedder = (
            None if args.dry_run else EmbeddingService().get_model(args.add_model)
        )
        add_embedding_vectors(
            db, args.add_model, cfg["size"], embedder, dry_run=args.dry_run
        )
        return
    prepare_reindex(args.data_source, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
