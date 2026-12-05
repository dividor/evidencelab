#!/usr/bin/env python3
"""
Prune orphaned documents from PostgreSQL and Qdrant.

An orphaned document is one whose file no longer exists on disk (e.g. after
deduplication removed identical-duplicate PDFs). This script:

  1. Queries all doc_ids and their sys_filepath from Postgres
  2. Checks if the file exists on disk
  3. Deletes orphaned docs + their chunks from Postgres (CASCADE)
  4. Deletes orphaned doc points from Qdrant documents collection
  5. Deletes orphaned chunk points from Qdrant chunks collection

Dry-run by default -- pass ``--confirm`` to actually delete.

Usage:
    # Dry-run report
    python scripts/fixes/prune_orphaned_docs.py --source uneg

    # Actually delete
    python scripts/fixes/prune_orphaned_docs.py --source uneg --confirm
"""

import argparse
import os
import sys
import time

sys.path.append(os.path.join(os.path.dirname(__file__), "../../"))

from psycopg2 import sql  # noqa: E402

from pipeline.db import get_db  # noqa: E402
from pipeline.db.postgres_client import PostgresClient  # noqa: E402


def count_rows_query(table: str) -> sql.Composed:
    """``SELECT COUNT(*)`` over one table."""
    return sql.SQL("SELECT COUNT(*) FROM {}").format(sql.Identifier(table))


def doc_ids_in(count: int) -> sql.Composed:
    """``doc_id IN (%s, ...)`` with one placeholder per id."""
    return sql.SQL("doc_id IN ({})").format(
        sql.SQL(",").join([sql.Placeholder()] * count)
    )


def delete_by_doc_ids_query(table: str, count: int) -> sql.Composed:
    """Delete the rows of ``table`` whose doc_id is one of ``count`` ids."""
    return sql.SQL("DELETE FROM {} WHERE {}").format(
        sql.Identifier(table), doc_ids_in(count)
    )


def chunk_ids_for_docs_query(chunks_table: str, count: int) -> sql.Composed:
    """The chunk ids that belong to ``count`` documents."""
    return sql.SQL("SELECT chunk_id FROM {} WHERE {}").format(
        sql.Identifier(chunks_table), doc_ids_in(count)
    )


def docs_with_filepath_query(docs_table: str) -> sql.Composed:
    """Every document's id, title and stored file path."""
    return sql.SQL("""
        SELECT doc_id, map_title, sys_data->>'sys_filepath' as filepath
        FROM {}
    """).format(sql.Identifier(docs_table))


def doc_ids_query(docs_table: str) -> sql.Composed:
    """Every document id."""
    return sql.SQL("SELECT doc_id FROM {}").format(sql.Identifier(docs_table))


def delete_docs_and_chunks(pg, docs_table, chunks_table, doc_ids, batch_size=5000):
    """Delete documents and their chunks.

    The chunks table has no foreign key to the docs table, so nothing cascades:
    the chunks must be deleted explicitly or they are silently left behind.
    """
    docs_deleted = chunks_deleted = 0
    with pg._get_conn() as conn:
        with conn.cursor() as cur:
            for start in range(0, len(doc_ids), batch_size):
                batch = doc_ids[start : start + batch_size]
                cur.execute(delete_by_doc_ids_query(chunks_table, len(batch)), batch)
                chunks_deleted += cur.rowcount
                cur.execute(delete_by_doc_ids_query(docs_table, len(batch)), batch)
                docs_deleted += cur.rowcount
        conn.commit()
    return docs_deleted, chunks_deleted


def find_qdrant_orphans(db, collection, known_doc_ids, payload_key=None, page=10000):
    """Point ids in a collection whose document is not in Postgres.

    prune_orphans() works outward from Postgres, so it cannot see points for
    documents Postgres never had — vectors left by earlier ingestions. They
    still answer searches, so a query can return a document the application
    cannot display.
    """
    orphans = []
    offset = None
    while True:
        points, offset = db.client.scroll(
            collection_name=collection,
            limit=page,
            offset=offset,
            with_payload=[payload_key] if payload_key else False,
            with_vectors=False,
        )
        for point in points:
            if payload_key:
                doc_id = (point.payload or {}).get(payload_key)
            else:
                doc_id = point.id
            if str(doc_id) not in known_doc_ids:
                orphans.append(point.id)
        if offset is None:
            return orphans


def prune_orphans(data_source: str, confirm: bool = False):
    print(f"\n{'=' * 70}")
    print(f"  Pruning orphaned documents: {data_source}")
    print(f"{'=' * 70}")

    pg = PostgresClient(data_source)
    docs_table = pg.docs_table
    chunks_table = pg.chunks_table

    # ── 1. Find orphaned docs ───────────────────────────────────────────
    print("\nScanning for orphaned documents ...")
    with pg._get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(count_rows_query(docs_table))
            total_docs_before = cur.fetchone()[0]

            cur.execute(count_rows_query(chunks_table))
            total_chunks_before = cur.fetchone()[0]

            cur.execute(docs_with_filepath_query(docs_table))
            all_docs = cur.fetchall()

    print(f"  Total docs in DB:   {total_docs_before:,}")
    print(f"  Total chunks in DB: {total_chunks_before:,}")

    orphaned_doc_ids = []
    orphaned_titles = []

    for doc_id, title, filepath in all_docs:
        if not filepath:
            orphaned_doc_ids.append(doc_id)
            orphaned_titles.append(title)
            continue
        if os.path.exists(filepath):
            continue
        # Try common path remappings
        alt = filepath.replace("/mnt/data/", "data/").replace(
            "/mnt/files/evaluation-db/", "data/"
        )
        if not os.path.exists(alt):
            orphaned_doc_ids.append(doc_id)
            orphaned_titles.append(title)

    if not orphaned_doc_ids:
        print("  No orphaned documents found.")
        return 0

    print(f"  Orphaned docs (file missing): {len(orphaned_doc_ids):,}")

    # ── 2. Count chunks that will be removed ────────────────────────────
    with pg._get_conn() as conn:
        with conn.cursor() as cur:
            # Count chunks belonging to orphaned docs
            batch_size = 5000
            orphan_chunk_count = 0
            orphan_chunk_ids = []
            for i in range(0, len(orphaned_doc_ids), batch_size):
                batch = orphaned_doc_ids[i : i + batch_size]
                cur.execute(chunk_ids_for_docs_query(chunks_table, len(batch)), batch)
                chunk_ids = [row[0] for row in cur.fetchall()]
                orphan_chunk_ids.extend(chunk_ids)
                orphan_chunk_count += len(chunk_ids)

    print(f"  Orphaned chunks:              {orphan_chunk_count:,}")

    # ── 3. Show sample orphans ──────────────────────────────────────────
    print("\n  Sample orphaned documents (first 10):")
    for i in range(min(10, len(orphaned_doc_ids))):
        title_short = (orphaned_titles[i] or "?")[:60]
        print(f"    {orphaned_doc_ids[i][:20]}...  {title_short}")

    # Categorize
    report2 = sum(1 for t in orphaned_titles if t and "report 2" in t.lower())
    print("\n  Breakdown:")
    print(f"    'Report 2' dupes: {report2:,}")
    print(f"    Other:            {len(orphaned_doc_ids) - report2:,}")

    if not confirm:
        print(
            f"\n  DRY RUN -- use --confirm to delete {len(orphaned_doc_ids):,} docs "
            f"and {orphan_chunk_count:,} chunks."
        )
        return len(orphaned_doc_ids)

    # ── 4. Delete chunks from Qdrant ────────────────────────────────────
    print(f"\n  Deleting {orphan_chunk_count:,} chunks from Qdrant ...")
    db = get_db(data_source)
    batch_size = 5000
    qdrant_chunks_deleted = 0
    t0 = time.time()

    for i in range(0, len(orphan_chunk_ids), batch_size):
        batch = orphan_chunk_ids[i : i + batch_size]
        try:
            db.client.delete(
                collection_name=db.chunks_collection,
                points_selector=batch,
                wait=True,
            )
            qdrant_chunks_deleted += len(batch)
        except Exception as e:
            print(f"    Qdrant chunks batch error at offset {i}: {e}")
        if qdrant_chunks_deleted % 10000 < batch_size:
            print(
                f"    Qdrant chunks: {qdrant_chunks_deleted:,}/{orphan_chunk_count:,} ..."
            )

    print(
        f"  Qdrant chunks: deleted {qdrant_chunks_deleted:,} in {time.time() - t0:.1f}s"
    )

    # ── 5. Delete docs from Qdrant ──────────────────────────────────────
    print(f"\n  Deleting {len(orphaned_doc_ids):,} docs from Qdrant ...")
    qdrant_docs_deleted = 0
    t0 = time.time()

    for i in range(0, len(orphaned_doc_ids), batch_size):
        batch = orphaned_doc_ids[i : i + batch_size]
        try:
            db.client.delete(
                collection_name=db.documents_collection,
                points_selector=batch,
                wait=True,
            )
            qdrant_docs_deleted += len(batch)
        except Exception as e:
            print(f"    Qdrant docs batch error at offset {i}: {e}")
        if qdrant_docs_deleted % 10000 < batch_size:
            print(
                f"    Qdrant docs: {qdrant_docs_deleted:,}/{len(orphaned_doc_ids):,} ..."
            )

    print(f"  Qdrant docs: deleted {qdrant_docs_deleted:,} in {time.time() - t0:.1f}s")

    # ── 6. Delete from Postgres ─────────────────────────────────────────
    # There is no foreign key between the chunks and docs tables, so deleting a
    # document leaves its chunks behind. This once left 84,590 orphaned chunk
    # rows while the script reported removing none.
    print(
        f"\n  Deleting {len(orphaned_doc_ids):,} docs and their chunks from Postgres ..."
    )
    pg_deleted, pg_chunks_deleted = delete_docs_and_chunks(
        pg, docs_table, chunks_table, orphaned_doc_ids, batch_size
    )
    print(f"  Postgres: deleted {pg_deleted:,} docs and {pg_chunks_deleted:,} chunks")

    # ── 7. Points Qdrant holds for documents Postgres never had ─────────
    # Everything above works outward from Postgres. Vectors left by earlier
    # ingestions have no record at all, so nothing above can see them, yet they
    # still answer searches.
    print("\n  Scanning Qdrant for points with no document in Postgres ...")
    with pg._get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(doc_ids_query(docs_table))
            known = {str(row[0]) for row in cur.fetchall()}

    for collection, payload_key in (
        (db.documents_collection, None),
        (db.chunks_collection, "doc_id"),
    ):
        stray = find_qdrant_orphans(db, collection, known, payload_key)
        if not stray:
            print(f"    {collection}: none")
            continue
        print(f"    {collection}: {len(stray):,} stray points, deleting ...")
        for start in range(0, len(stray), batch_size):
            db.client.delete(
                collection_name=collection,
                points_selector=stray[start : start + batch_size],
                wait=True,
            )

    # ── 8. Verify ───────────────────────────────────────────────────────
    print("\n  Verifying ...")
    with pg._get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(count_rows_query(docs_table))
            docs_after = cur.fetchone()[0]
            cur.execute(count_rows_query(chunks_table))
            chunks_after = cur.fetchone()[0]

    qdrant_docs_after = db.client.count(collection_name=db.documents_collection).count
    qdrant_chunks_after = db.client.count(collection_name=db.chunks_collection).count

    print(
        f"  Postgres docs:   {total_docs_before:,} -> {docs_after:,} "
        f"(removed {total_docs_before - docs_after:,})"
    )
    print(
        f"  Postgres chunks: {total_chunks_before:,} -> {chunks_after:,} "
        f"(removed {total_chunks_before - chunks_after:,})"
    )
    print(f"  Qdrant docs:     {qdrant_docs_after:,}")
    print(f"  Qdrant chunks:   {qdrant_chunks_after:,}")

    return len(orphaned_doc_ids)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Prune orphaned documents from PostgreSQL and Qdrant"
    )
    parser.add_argument(
        "--source",
        default="uneg",
        help="Data source (default: uneg)",
    )
    parser.add_argument(
        "--confirm",
        action="store_true",
        help="Actually delete orphans (default is dry-run).",
    )
    args = parser.parse_args()

    try:
        count = prune_orphans(args.source, confirm=args.confirm)
    except Exception as e:
        print(f"Error: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)

    print(f"\n{'=' * 70}")
    action = "Deleted" if args.confirm else "Found"
    print(f"  {action} {count:,} orphaned documents.")
    print(f"{'=' * 70}\n")
