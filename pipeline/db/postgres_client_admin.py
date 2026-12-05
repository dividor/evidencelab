"""Admin helpers for Postgres sidecar tables."""

from __future__ import annotations

from typing import Iterable, List, Tuple

from psycopg2 import sql

# Indexes on the docs table, for stats and filtering: name suffix and the
# fixed column list each one covers. Search (pg_trgm) and JSONB indexes moved
# to Alembic migration 0003.
_DOCS_INDEXES: Tuple[Tuple[str, str], ...] = (
    ("org", "map_organization"),
    ("type", "map_document_type"),
    ("year", "map_published_year"),
    ("lang", "map_language"),
    ("status", "sys_status"),
    ("params", "map_organization, map_published_year, map_document_type"),
    ("ts", "sys_status_timestamp DESC"),
    # Composite indexes for stats aggregation
    ("org_status", "map_organization, sys_status"),
    ("type_status", "map_document_type, sys_status"),
    ("year_status", "map_published_year, sys_status"),
    ("lang_status", "map_language, sys_status"),
    ("format_status", "sys_file_format, sys_status"),
)


def _infer_column_type(key: str, value: object) -> sql.SQL:
    """The Postgres column type for a sys_* field, from its name and value."""
    if key.endswith("_timestamp"):
        return sql.SQL("TIMESTAMPTZ")
    if isinstance(value, bool):
        return sql.SQL("BOOLEAN")
    if isinstance(value, int):
        return sql.SQL("BIGINT")
    if isinstance(value, float):
        return sql.SQL("DOUBLE PRECISION")
    if isinstance(value, (dict, list)):
        return sql.SQL("JSONB")
    return sql.SQL("TEXT")


def _alter_add_columns(table: str, additions: Iterable[sql.Composable]) -> sql.Composed:
    """``ALTER TABLE <table> ADD COLUMN IF NOT EXISTS ..., ...``."""
    return sql.SQL("ALTER TABLE {} {}").format(
        sql.Identifier(table), sql.SQL(", ").join(additions)
    )


def _add_column(name: str, column_type: sql.SQL) -> sql.Composed:
    return sql.SQL("ADD COLUMN IF NOT EXISTS {} {}").format(
        sql.Identifier(name), column_type
    )


class PostgresAdminMixin:
    """Administrative helpers for Postgres sidecar tables."""

    docs_table: str
    chunks_table: str
    _ensured_doc_sys_columns: set[str]
    _ensured_doc_map_columns: set[str]
    _ensured_chunk_sys_columns: set[str]

    def _get_conn(self):
        raise NotImplementedError

    def _execute_and_commit(self, query: sql.Composable) -> None:
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
            conn.commit()

    def fetch_existing_doc_ids(self) -> List[str]:
        query = sql.SQL("SELECT doc_id FROM {}").format(sql.Identifier(self.docs_table))
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                return [str(row[0]) for row in cur.fetchall()]

    def fetch_existing_chunk_ids(self) -> List[str]:
        query = sql.SQL("SELECT chunk_id FROM {}").format(
            sql.Identifier(self.chunks_table)
        )
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                return [str(row[0]) for row in cur.fetchall()]

    def truncate_tables(self) -> None:
        query = sql.SQL("TRUNCATE TABLE {}, {}").format(
            sql.Identifier(self.docs_table), sql.Identifier(self.chunks_table)
        )
        self._execute_and_commit(query)

    def _docs_index_statements(self) -> List[sql.Composed]:
        return [
            sql.SQL("CREATE INDEX IF NOT EXISTS {} ON {}({})").format(
                sql.Identifier(f"ix_{self.docs_table}_{suffix}"),
                sql.Identifier(self.docs_table),
                sql.SQL(columns),
            )
            for suffix, columns in _DOCS_INDEXES
        ]

    def ensure_sidecar_tables(self) -> None:
        docs = sql.Identifier(self.docs_table)
        chunks = sql.Identifier(self.chunks_table)
        create_docs = sql.SQL("""
            CREATE TABLE IF NOT EXISTS {docs} (
                doc_id TEXT PRIMARY KEY,
                src_doc_raw_metadata JSONB,
                map_title TEXT,
                map_organization TEXT,
                map_published_year TEXT,
                map_document_type TEXT,
                map_country TEXT,
                map_language TEXT,
                map_region TEXT,
                map_theme TEXT,
                map_pdf_url TEXT,
                map_report_url TEXT,
                sys_summary TEXT,
                sys_full_summary TEXT,
                sys_taxonomies JSONB,
                sys_status TEXT,
                sys_status_timestamp TIMESTAMPTZ,
                sys_file_format TEXT,
                sys_data JSONB,
                sys_qdrant_legacy JSONB
            )
        """).format(docs=docs)
        create_chunks = sql.SQL("""
            CREATE TABLE IF NOT EXISTS {chunks} (
                chunk_id TEXT PRIMARY KEY,
                doc_id TEXT REFERENCES {docs}(doc_id) ON DELETE CASCADE,
                sys_text TEXT,
                sys_page_num INTEGER,
                sys_headings JSONB,
                tag_section_type TEXT,
                sys_taxonomies JSONB,
                sys_data JSONB,
                sys_qdrant_legacy JSONB
            )
        """).format(chunks=chunks, docs=docs)
        create_index = sql.SQL("""
            CREATE INDEX IF NOT EXISTS {index}
            ON {chunks}(doc_id)
        """).format(
            index=sql.Identifier(f"ix_{self.chunks_table}_doc_id"), chunks=chunks
        )

        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
                cur.execute(create_docs)
                cur.execute(create_chunks)
                cur.execute(create_index)
            conn.commit()

        # Run column migrations BEFORE index creation (indexes may depend on columns)
        self.ensure_sys_file_format_column()
        self.ensure_sys_full_summary_column()
        self.ensure_sys_doc_taxonomies_column()
        self.ensure_sys_chunk_taxonomies_column()
        self.ensure_doc_raw_metadata_column()
        self.ensure_sys_status_columns()
        self.ensure_chunk_tag_section_type()
        self.ensure_ocr_columns()

        # Create indexes after columns exist
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                for idx_sql in self._docs_index_statements():
                    cur.execute(idx_sql)
            conn.commit()

    def ensure_sys_status_columns(self) -> None:
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS sys_status TEXT,
                ADD COLUMN IF NOT EXISTS sys_status_timestamp TIMESTAMPTZ
        """).format(sql.Identifier(self.docs_table))
        self._execute_and_commit(query)

    def ensure_chunk_tag_section_type(self) -> None:
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS tag_section_type TEXT
        """).format(sql.Identifier(self.chunks_table))
        self._execute_and_commit(query)

    def ensure_ocr_columns(self) -> None:
        """Add OCR-fallback columns if missing (tables created before migration 0020)."""
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS sys_parsed_folder TEXT,
                ADD COLUMN IF NOT EXISTS sys_ocr_applied BOOLEAN DEFAULT FALSE
        """).format(sql.Identifier(self.docs_table))
        self._execute_and_commit(query)

    def ensure_sys_file_format_column(self) -> None:
        """Add sys_file_format column if missing (for tables created before this column)."""
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS sys_file_format TEXT
        """).format(sql.Identifier(self.docs_table))
        self._execute_and_commit(query)

    def ensure_sys_full_summary_column(self) -> None:
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS sys_full_summary TEXT
        """).format(sql.Identifier(self.docs_table))
        self._execute_and_commit(query)

    def ensure_doc_raw_metadata_column(self) -> None:
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS src_doc_raw_metadata JSONB
        """).format(sql.Identifier(self.docs_table))
        self._execute_and_commit(query)

    def ensure_sys_doc_taxonomies_column(self) -> None:
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS sys_taxonomies JSONB
        """).format(sql.Identifier(self.docs_table))
        self._execute_and_commit(query)

    def ensure_sys_chunk_taxonomies_column(self) -> None:
        query = sql.SQL("""
            ALTER TABLE {}
                ADD COLUMN IF NOT EXISTS sys_taxonomies JSONB
        """).format(sql.Identifier(self.chunks_table))
        self._execute_and_commit(query)

    def ensure_sys_doc_columns(self, sys_fields: dict) -> None:
        if not sys_fields:
            return

        additions = []
        for key, value in sys_fields.items():
            if not key.startswith("sys_"):
                continue
            if key in {"sys_data", "sys_summary"}:
                continue
            if key in self._ensured_doc_sys_columns:
                continue
            additions.append(_add_column(key, _infer_column_type(key, value)))
            self._ensured_doc_sys_columns.add(key)

        if not additions:
            return

        self._execute_and_commit(_alter_add_columns(self.docs_table, additions))

    def ensure_map_doc_columns(self, map_fields: dict) -> None:
        """Auto-create missing map_* columns derived from config field_mapping."""
        if not map_fields:
            return

        additions = []
        for key in sorted(map_fields.keys()):
            if not key.startswith("map_"):
                continue
            if key in self._ensured_doc_map_columns:
                continue
            additions.append(_add_column(key, sql.SQL("TEXT")))
            self._ensured_doc_map_columns.add(key)

        if not additions:
            return

        self._execute_and_commit(_alter_add_columns(self.docs_table, additions))

    def ensure_sys_chunk_columns(self, sys_fields: dict) -> None:
        if not sys_fields:
            return

        additions = []
        for key, value in sys_fields.items():
            if not key.startswith("sys_"):
                continue
            if key == "sys_data":
                continue
            if key in self._ensured_chunk_sys_columns:
                continue
            additions.append(_add_column(key, _infer_column_type(key, value)))
            self._ensured_chunk_sys_columns.add(key)

        if not additions:
            return

        self._execute_and_commit(_alter_add_columns(self.chunks_table, additions))

    def ensure_qdrant_legacy_columns(self) -> None:
        for table in (self.docs_table, self.chunks_table):
            query = sql.SQL("""
                ALTER TABLE {}
                    ADD COLUMN IF NOT EXISTS sys_qdrant_legacy JSONB
            """).format(sql.Identifier(table))
            self._execute_and_commit(query)
