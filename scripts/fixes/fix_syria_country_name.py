#!/usr/bin/env python3
"""
Rename country token 'Syria' to 'Syrian Arab Republic' across the country
metadata fields in PostgreSQL and Qdrant.

Country values are stored as ``'; '``-separated lists (e.g.
``'Türkiye; Syria'``). This script tokenises each value, replaces an
exact token ``'Syria'`` with ``'Syrian Arab Republic'``, and rejoins.
Existing ``'Syrian Arab Republic'`` values are left untouched (idempotent).

Scope (verified against docs_wfp / chunks_wfp on 2026-05-04):

  PostgreSQL:
    - docs_wfp.map_country                       (text column)
    - docs_wfp.src_doc_raw_metadata->>'Country'  (JSONB string)

  Qdrant:
    - documents_<source>.map_country  (payload string)
    - chunks_<source>.map_country     (payload string)

Out of scope — these intentionally NOT touched:
  - chunks_<source> Postgres tables: have no country column / key.
    'Syria' substring matches in chunks JSONB are body-text mentions,
    not country metadata, and must not be rewritten.
  - Any other field in any other collection / table.

Usage:
    # Default — dry-run, no writes:
    python scripts/fixes/fix_syria_country_name.py --data-source wfp

    # Apply the fix for real:
    python scripts/fixes/fix_syria_country_name.py --data-source wfp --apply
"""

import argparse
import json
import logging
import os
import sys
import time
from typing import Dict, List, Tuple

from dotenv import load_dotenv
from psycopg2 import sql
from qdrant_client import QdrantClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

OLD_TOKEN = "Syria"
NEW_TOKEN = "Syrian Arab Republic"
SEPARATOR = "; "


def rewrite_country(value):
    """Replace the exact token ``Syria`` with ``Syrian Arab Republic``.

    Accepts either:
      - a ``'; '``-separated string (e.g. ``'Türkiye; Syria'``); tokens
        are split, exact-match rewritten, and rejoined.
      - a list of strings (some Qdrant payloads store countries as a list);
        each element is rewritten if it equals ``'Syria'``.

    Returns the input unchanged if no rewrite is needed (idempotent).
    Other types (``None``, dicts, numbers) pass through unchanged.
    """
    if isinstance(value, str):
        if not value:
            return value
        tokens = value.split(SEPARATOR)
        rewritten = [NEW_TOKEN if tok.strip() == OLD_TOKEN else tok for tok in tokens]
        new = SEPARATOR.join(rewritten)
        return new if new != value else value
    if isinstance(value, list):
        rewritten = [
            NEW_TOKEN if isinstance(item, str) and item.strip() == OLD_TOKEN else item
            for item in value
        ]
        return rewritten if rewritten != value else value
    return value


def needs_rewrite(value) -> bool:
    return value is not None and rewrite_country(value) != value


# ---------------------------------------------------------------------------
# PostgreSQL
# ---------------------------------------------------------------------------


def docs_table_name(data_source: str) -> str:
    """The docs table for a data source.

    Lowercased because the table name is quoted in the SQL now, and Postgres
    folded the old unquoted name to lowercase.
    """
    return f"docs_{data_source.lower()}"


def map_country_rows_query(table: str) -> sql.Composed:
    """Rows whose map_country matches a LIKE pattern (the one parameter)."""
    return sql.SQL(
        "SELECT doc_id, map_country FROM {} "
        "WHERE map_country IS NOT NULL AND map_country LIKE %s"
    ).format(sql.Identifier(table))


def update_map_country_query(table: str) -> sql.Composed:
    """Set map_country; parameters are (new, doc_id, old)."""
    return sql.SQL(
        "UPDATE {} SET map_country = %s WHERE doc_id = %s AND map_country = %s"
    ).format(sql.Identifier(table))


def raw_country_rows_query(table: str) -> sql.Composed:
    """Rows whose raw metadata Country matches a LIKE pattern (the one parameter)."""
    return sql.SQL(
        "SELECT doc_id, src_doc_raw_metadata->>'Country' "
        "FROM {} "
        "WHERE src_doc_raw_metadata->>'Country' LIKE %s"
    ).format(sql.Identifier(table))


def update_raw_country_query(table: str) -> sql.Composed:
    """Set the raw metadata Country; parameters are (json_value, doc_id, old)."""
    return sql.SQL(
        "UPDATE {} "
        "SET src_doc_raw_metadata = "
        "  jsonb_set(src_doc_raw_metadata, '{{Country}}', %s::jsonb) "
        "WHERE doc_id = %s "
        "AND src_doc_raw_metadata->>'Country' = %s"
    ).format(sql.Identifier(table))


def fix_postgres(conn, data_source: str, apply: bool) -> Dict[str, int]:
    """Fix docs_<source>.map_country and src_doc_raw_metadata->>'Country'.

    Returns a dict of {phase: count_of_rows_changed}.
    """
    table = docs_table_name(data_source)
    stats = {"map_country_rows": 0, "raw_metadata_rows": 0}

    with conn.cursor() as cur:
        # Pass 1: map_country column
        cur.execute(map_country_rows_query(table), (f"%{OLD_TOKEN}%",))
        rows = cur.fetchall()
        column_changes: List[Tuple[str, str, str]] = []
        for doc_id, val in rows:
            if needs_rewrite(val):
                column_changes.append((doc_id, val, rewrite_country(val)))
        logger.info(
            "[PG] %s.map_country: %d rows match '%%%s%%', %d need rewrite",
            table,
            len(rows),
            OLD_TOKEN,
            len(column_changes),
        )
        for doc_id, old, new in column_changes:
            logger.info("  doc=%s  %r -> %r", doc_id, old, new)
        stats["map_country_rows"] = len(column_changes)
        if apply and column_changes:
            for doc_id, old, new in column_changes:
                cur.execute(update_map_country_query(table), (new, doc_id, old))
                if cur.rowcount != 1:
                    raise RuntimeError(
                        f"Expected to update exactly 1 row for doc_id={doc_id}, "
                        f"got {cur.rowcount}"
                    )

        # Pass 2: src_doc_raw_metadata->>'Country' JSONB
        cur.execute(raw_country_rows_query(table), (f"%{OLD_TOKEN}%",))
        rows = cur.fetchall()
        jsonb_changes: List[Tuple[str, str, str]] = []
        for doc_id, val in rows:
            if needs_rewrite(val):
                jsonb_changes.append((doc_id, val, rewrite_country(val)))
        logger.info(
            "[PG] %s.src_doc_raw_metadata->>'Country': %d rows match, %d need rewrite",
            table,
            len(rows),
            len(jsonb_changes),
        )
        for doc_id, old, new in jsonb_changes:
            logger.info("  doc=%s  %r -> %r", doc_id, old, new)
        stats["raw_metadata_rows"] = len(jsonb_changes)
        if apply and jsonb_changes:
            for doc_id, old, new in jsonb_changes:
                # jsonb_set with explicit JSON-encoded string value, scoped by
                # both doc_id and the current value to avoid stomping on
                # anything that changed in the meantime.
                cur.execute(
                    update_raw_country_query(table), (json.dumps(new), doc_id, old)
                )
                if cur.rowcount != 1:
                    raise RuntimeError(
                        f"Expected to update exactly 1 raw_metadata row for "
                        f"doc_id={doc_id}, got {cur.rowcount}"
                    )

    if apply:
        conn.commit()
    return stats


# ---------------------------------------------------------------------------
# Qdrant
# ---------------------------------------------------------------------------


def _scroll_country_points(
    client: QdrantClient, collection: str, batch: int = 200
) -> List[Tuple[str, str]]:
    """Yield (point_id, map_country) for every point with a non-null country."""
    out: List[Tuple[str, str]] = []
    offset = None
    while True:
        points, next_offset = client.scroll(
            collection_name=collection,
            limit=batch,
            with_payload=["map_country"],
            offset=offset,
        )
        for p in points:
            country = p.payload.get("map_country") if p.payload else None
            if country:
                out.append((p.id, country))
        offset = next_offset
        if offset is None:
            break
    return out


def fix_qdrant_collection(client: QdrantClient, collection: str, apply: bool) -> int:
    """Fix map_country in a Qdrant collection. Returns count of points changed."""
    logger.info("[Qdrant] Scanning collection: %s", collection)
    all_pts = _scroll_country_points(client, collection)
    changes: List[Tuple[str, str, str]] = [
        (pid, val, rewrite_country(val)) for pid, val in all_pts if needs_rewrite(val)
    ]
    logger.info(
        "[Qdrant] %s: %d points scanned, %d need rewrite",
        collection,
        len(all_pts),
        len(changes),
    )
    for pid, old, new in changes[:20]:
        logger.info("  point=%s  %r -> %r", pid, old, new)
    if len(changes) > 20:
        logger.info("  …and %d more (omitted)", len(changes) - 20)
    if not apply:
        return len(changes)

    for pid, _old, new in changes:
        for attempt in range(5):
            try:
                client.set_payload(
                    collection_name=collection,
                    payload={"map_country": new},
                    points=[pid],
                    wait=False,
                )
                break
            except Exception as exc:
                wait = 2**attempt
                logger.warning(
                    "Retry %d for %s point %s: %s (sleep %ds)",
                    attempt + 1,
                    collection,
                    pid,
                    exc,
                    wait,
                )
                time.sleep(wait)
        else:
            raise RuntimeError(f"Failed to update {collection} point {pid}")
    return len(changes)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def _qdrant_client() -> QdrantClient:
    host = os.getenv("QDRANT_HOST", "http://localhost:6333")
    # Auto-resolve Docker hostname to localhost for host execution
    host = host.replace("://qdrant:", "://localhost:")
    return QdrantClient(url=host, api_key=os.getenv("QDRANT_API_KEY"))


def _postgres_conn():
    import psycopg2  # local import — keeps the import lazy

    try:
        from pipeline.db.postgres_client_base import build_postgres_dsn

        dsn = build_postgres_dsn()
    except ImportError:
        dsn = (
            f"host={os.environ.get('POSTGRES_HOST', 'localhost')} "
            f"port={os.environ.get('POSTGRES_PORT', '5432')} "
            f"user={os.environ.get('POSTGRES_USER', 'evidencelab')} "
            f"password={os.environ.get('POSTGRES_PASSWORD', 'evidencelab')} "
            f"dbname={os.environ.get('POSTGRES_DB', 'evidencelab')}"
        )
    return psycopg2.connect(dsn)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Rename country 'Syria' to 'Syrian Arab Republic' in metadata."
    )
    parser.add_argument(
        "--data-source",
        default="wfp",
        help="Data source name (default: wfp). Affects table and collection names.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply the changes. Default is dry-run — nothing is written.",
    )
    parser.add_argument(
        "--skip-postgres",
        action="store_true",
        help="Skip PostgreSQL updates.",
    )
    parser.add_argument(
        "--skip-qdrant",
        action="store_true",
        help="Skip Qdrant updates.",
    )
    args = parser.parse_args()

    env_path = os.path.join(os.path.dirname(__file__), "../../.env")
    load_dotenv(env_path)

    mode = "APPLY" if args.apply else "DRY-RUN"
    logger.info("=" * 60)
    logger.info(" Syria → Syrian Arab Republic country rename  [%s]", mode)
    logger.info(" data_source=%s", args.data_source)
    logger.info("=" * 60)

    pg_stats = {"map_country_rows": 0, "raw_metadata_rows": 0}
    if not args.skip_postgres:
        conn = _postgres_conn()
        try:
            pg_stats = fix_postgres(conn, args.data_source, apply=args.apply)
        finally:
            conn.close()

    qdrant_docs = qdrant_chunks = 0
    if not args.skip_qdrant:
        client = _qdrant_client()
        qdrant_docs = fix_qdrant_collection(
            client, f"documents_{args.data_source}", apply=args.apply
        )
        qdrant_chunks = fix_qdrant_collection(
            client, f"chunks_{args.data_source}", apply=args.apply
        )

    label = "applied" if args.apply else "would change"
    logger.info("-" * 60)
    logger.info(" Summary  [%s]", mode)
    logger.info(
        "   PG  docs.map_country rows %s:           %d",
        label,
        pg_stats["map_country_rows"],
    )
    logger.info(
        "   PG  docs.raw_metadata.Country rows %s:  %d",
        label,
        pg_stats["raw_metadata_rows"],
    )
    logger.info(
        "   Qdrant documents_%s points %s:         %d",
        args.data_source,
        label,
        qdrant_docs,
    )
    logger.info(
        "   Qdrant chunks_%s    points %s:         %d",
        args.data_source,
        label,
        qdrant_chunks,
    )
    if not args.apply:
        logger.info(" Re-run with --apply to actually write the changes.")
    logger.info("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
