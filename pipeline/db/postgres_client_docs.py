"""Document queries for Postgres sidecar."""

from __future__ import annotations

import time
from datetime import datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from psycopg2 import sql
from psycopg2.extras import Json

from pipeline.db.moderation import HIDDEN_FIELD, HIDDEN_REASON_FIELD, HIDDEN_SQL_CLAUSE


def _normalize_sys_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: _normalize_sys_value(val) for key, val in value.items()}
    if isinstance(value, list):
        return [_normalize_sys_value(val) for val in value]
    if isinstance(value, tuple):
        return [_normalize_sys_value(val) for val in value]
    return value


def _resolve_sys_status(
    sys_fields: Dict[str, Any],
    existing: Dict[str, Any],
    extract_status_timestamp: Callable[[Dict[str, Any]], Optional[datetime]],
) -> Tuple[Dict[str, Any], Optional[datetime], bool]:
    merged = dict(existing)
    merged.update(sys_fields)
    update_status_timestamp = (
        "sys_status_timestamp" in sys_fields or "sys_stages" in sys_fields
    )
    resolved_timestamp = None
    if "sys_status_timestamp" in sys_fields:
        resolved_timestamp = merged.get("sys_status_timestamp")
    elif "sys_stages" in sys_fields:
        resolved_timestamp = extract_status_timestamp(merged)
        if resolved_timestamp is not None and "sys_status_timestamp" not in merged:
            merged["sys_status_timestamp"] = resolved_timestamp
    return merged, resolved_timestamp, update_status_timestamp


def _collect_extra_sys_columns(sys_fields: Dict[str, Any]) -> List[str]:
    return [
        key
        for key in sys_fields.keys()
        if key.startswith("sys_")
        and key
        not in {
            "sys_status",
            "sys_status_timestamp",
            "sys_data",
            "sys_summary",
            "sys_taxonomies",
        }
    ]


def _append_sys_field_value(
    values: List[Any],
    key: str,
    value: Any,
    normalize_timestamp: Callable[[Any], Optional[datetime]],
) -> None:
    if isinstance(value, (dict, list)):
        values.append(Json(value))
    elif key.endswith("_timestamp"):
        values.append(normalize_timestamp(value))
    else:
        values.append(value)


def _build_doc_columns(
    map_fields: Dict[str, Any],
    extra_sys_columns: List[str],
    include_qdrant_legacy: bool,
) -> List[str]:
    columns = [
        "doc_id",
        "src_doc_raw_metadata",
        "sys_summary",
        "sys_taxonomies",
        "sys_status",
        "sys_status_timestamp",
        "sys_data",
    ] + sorted(map_fields.keys())
    columns += sorted(extra_sys_columns)
    if include_qdrant_legacy:
        columns.append("sys_qdrant_legacy")
    return columns


def _column_list(names: List[str]) -> sql.Composed:
    """``a, b, c`` with each column name quoted as an identifier."""
    return sql.SQL(", ").join(sql.Identifier(name) for name in names)


def _param_assignments(names: List[str]) -> sql.Composed:
    """``a = %s, b = %s``: each column set from a query parameter."""
    return sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(name)) for name in names
    )


# What a document upsert does to a row that already exists, for the columns that
# later pipeline stages and editors write. Every other column takes the new value.
# The row is ``t``. Replacing these would throw away a processed document's
# tags, its record of the parse, summarize, tag and index stages, and the stored
# fields in sys_data (summary, table of contents, page count and the rest).
_UPSERT_KEEPS = {
    # Kept unless the upsert brings a value of its own.
    "sys_summary": "{col} = COALESCE(EXCLUDED.{col}, t.{col})",
    "sys_taxonomies": "{col} = COALESCE(EXCLUDED.{col}, t.{col})",
    # One stage replaced at a time; the other stages are kept.
    "sys_stages": (
        "{col} = CASE WHEN EXCLUDED.{col} IS NULL THEN t.{col} "
        "ELSE COALESCE(t.{col}, '{{}}'::jsonb) || EXCLUDED.{col} END"
    ),
    # Merged key by key, and its sys_stages entry stage by stage.
    "sys_data": (
        "{col} = COALESCE(t.{col}, '{{}}'::jsonb) || COALESCE(EXCLUDED.{col}, '{{}}'::jsonb)"
        " || CASE WHEN EXCLUDED.{col} ? 'sys_stages' THEN jsonb_build_object("
        "'sys_stages', COALESCE(t.{col} -> 'sys_stages', '{{}}'::jsonb)"
        " || (EXCLUDED.{col} -> 'sys_stages')) ELSE '{{}}'::jsonb END"
    ),
}


def _upsert_assignments(names: List[str]) -> sql.Composed:
    """The SET list of a document upsert: ``a = EXCLUDED.a``, except ``_UPSERT_KEEPS``."""
    return sql.SQL(", ").join(
        sql.SQL(_UPSERT_KEEPS.get(name, "{col} = EXCLUDED.{col}")).format(
            col=sql.Identifier(name)
        )
        for name in names
    )


def _placeholders(count: int) -> sql.Composed:
    """``%s, %s, ...``: one parameter placeholder per value."""
    return sql.SQL(", ").join(sql.Placeholder() * count)


class PostgresDocMixin:
    """Document queries for Postgres sidecar."""

    docs_table: str
    # Set alongside docs_table on the composed client; a document's chunks are
    # needed to tell a genuinely indexed document from one that indexed nothing.
    chunks_table: str

    def _get_conn(self):
        raise NotImplementedError

    def _normalize_timestamp(
        self, value: Optional[datetime | str]
    ) -> Optional[datetime]:
        raise NotImplementedError

    def _extract_status_timestamp(
        self, sys_fields: Dict[str, Any]
    ) -> Optional[datetime]:
        raise NotImplementedError

    def ensure_sys_doc_columns(self, sys_fields: Dict[str, Any]) -> None:
        raise NotImplementedError

    def ensure_map_doc_columns(self, map_fields: Dict[str, Any]) -> None:
        raise NotImplementedError

    def ensure_sys_doc_taxonomies_column(self) -> None:
        raise NotImplementedError

    def ensure_qdrant_legacy_columns(self) -> None:
        raise NotImplementedError

    def upsert_doc(
        self,
        *,
        doc_id: str,
        src_doc_raw_metadata: Optional[Dict[str, Any]],
        map_fields: Dict[str, Any],
        sys_summary: Optional[str],
        sys_taxonomies: Optional[Dict[str, Any]] = None,
        sys_fields: Dict[str, Any],
        sys_qdrant_legacy: Optional[Dict[str, Any]] = None,
        sys_status: Optional[str] = None,
        sys_status_timestamp: Optional[datetime | str] = None,
    ) -> None:
        if map_fields:
            self.ensure_map_doc_columns(map_fields)
        if sys_fields:
            self.ensure_sys_doc_columns(sys_fields)
        if sys_qdrant_legacy is not None:
            self.ensure_qdrant_legacy_columns()
        resolved_status = sys_status or sys_fields.get("sys_status")
        resolved_timestamp = (
            sys_status_timestamp
            or sys_fields.get("sys_status_timestamp")
            or self._extract_status_timestamp(sys_fields)
        )
        if resolved_timestamp and "sys_status_timestamp" not in sys_fields:
            sys_fields["sys_status_timestamp"] = (
                resolved_timestamp.isoformat()
                if isinstance(resolved_timestamp, datetime)
                else resolved_timestamp
            )
        extra_sys_columns = _collect_extra_sys_columns(sys_fields)
        columns = _build_doc_columns(
            map_fields,
            extra_sys_columns,
            include_qdrant_legacy=sys_qdrant_legacy is not None,
        )
        values = [
            doc_id,
            Json(src_doc_raw_metadata) if src_doc_raw_metadata is not None else None,
            sys_summary,
            Json(sys_taxonomies) if sys_taxonomies else None,
            resolved_status,
            self._normalize_timestamp(resolved_timestamp),
            Json(sys_fields) if sys_fields else None,
        ] + [
            "; ".join(v) if isinstance(v := map_fields.get(key), list) else v
            for key in sorted(map_fields.keys())
        ]
        for key in sorted(extra_sys_columns):
            _append_sys_field_value(
                values,
                key,
                sys_fields.get(key),
                self._normalize_timestamp,
            )
        if sys_qdrant_legacy is not None:
            values.append(Json(sys_qdrant_legacy))

        # An existing row takes the new values, but keeps what later stages
        # wrote unless it is given again (_UPSERT_KEEPS). A map_* column given
        # as None is cleared: the source no longer has that value.
        query = sql.SQL("""
            INSERT INTO {table} AS t ({columns})
            VALUES ({values})
            ON CONFLICT (doc_id) DO UPDATE
            SET {assignments}
        """).format(
            table=sql.Identifier(self.docs_table),
            columns=_column_list(columns),
            values=_placeholders(len(columns)),
            assignments=_upsert_assignments(columns[1:]),
        )

        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, values)
            conn.commit()

    def merge_doc_sys_fields(
        self,
        *,
        doc_id: str,
        sys_fields: Dict[str, Any],
        sys_summary: Optional[str] = None,
        sys_taxonomies: Optional[Dict[str, Any]] = None,
    ) -> None:
        if sys_fields:
            self.ensure_sys_doc_columns(sys_fields)
        if sys_taxonomies:
            self.ensure_sys_doc_taxonomies_column()
        if "sys_status" in sys_fields and "sys_last_updated" not in sys_fields:
            sys_fields["sys_last_updated"] = time.time()
        if "sys_status_timestamp" in sys_fields:
            sys_fields["sys_status_timestamp"] = self._normalize_timestamp(
                sys_fields.get("sys_status_timestamp")
            )
        existing = self.fetch_doc_sys_fields([doc_id]).get(str(doc_id), {})
        merged, resolved_timestamp, update_status_timestamp = _resolve_sys_status(
            sys_fields, existing, self._extract_status_timestamp
        )

        merged = _normalize_sys_value(merged)

        set_columns = ["sys_data"]
        values: List[Any] = [Json(merged)]
        if sys_summary is not None:
            set_columns.append("sys_summary")
            values.append(sys_summary)
        if sys_taxonomies is not None:
            set_columns.append("sys_taxonomies")
            values.append(Json(sys_taxonomies))
        if "sys_status" in sys_fields:
            set_columns.append("sys_status")
            values.append(sys_fields.get("sys_status"))
        if update_status_timestamp:
            set_columns.append("sys_status_timestamp")
            values.append(self._normalize_timestamp(resolved_timestamp))
        for key, value in sys_fields.items():
            if not key.startswith("sys_"):
                continue
            if key in {
                "sys_status",
                "sys_status_timestamp",
                "sys_data",
                "sys_summary",
                "sys_taxonomies",
            }:
                continue
            set_columns.append(key)
            _append_sys_field_value(
                values,
                key,
                value,
                self._normalize_timestamp,
            )

        values.append(doc_id)
        query = sql.SQL("""
            UPDATE {table}
            SET {assignments}
            WHERE doc_id = %s
        """).format(
            table=sql.Identifier(self.docs_table),
            assignments=_param_assignments(set_columns),
        )

        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, values)
            conn.commit()

    def fetch_docs(self, doc_ids: Iterable[str]) -> Dict[str, Dict[str, Any]]:
        ids = [str(doc_id) for doc_id in doc_ids if doc_id is not None]
        if not ids:
            return {}
        query = sql.SQL("""
            SELECT
                doc_id,
                src_doc_raw_metadata,
                sys_summary,
                sys_full_summary,
                sys_taxonomies,
                sys_status,
                sys_status_timestamp,
                sys_data,
                map_title,
                map_organization,
                map_published_year,
                map_document_type,
                map_country,
                map_language,
                map_region,
                map_theme,
                map_pdf_url,
                map_report_url,
                sys_parsed_folder,
                sys_filepath,
                sys_language
            FROM {table}
            WHERE doc_id IN ({placeholders})
        """).format(
            table=sql.Identifier(self.docs_table), placeholders=_placeholders(len(ids))
        )
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, ids)
                rows = cur.fetchall()
        results: Dict[str, Dict[str, Any]] = {}
        for row in rows:
            (
                doc_id,
                src_doc_raw_metadata,
                sys_summary,
                sys_full_summary,
                sys_taxonomies,
                sys_status,
                sys_status_timestamp,
                sys_data,
                map_title,
                map_organization,
                map_published_year,
                map_document_type,
                map_country,
                map_language,
                map_region,
                map_theme,
                map_pdf_url,
                map_report_url,
                sys_parsed_folder,
                sys_filepath,
                sys_language,
            ) = row
            sys_toc = None
            sys_toc_classified = None
            if isinstance(sys_data, dict):
                sys_toc = sys_data.get("sys_toc")
                sys_toc_classified = sys_data.get("sys_toc_classified")
            payload = {
                "id": doc_id,
                "src_doc_raw_metadata": src_doc_raw_metadata,
                "sys_summary": sys_summary,
                "sys_full_summary": sys_full_summary,
                "sys_taxonomies": sys_taxonomies,
                "sys_status": sys_status,
                "sys_status_timestamp": sys_status_timestamp,
                "sys_data": sys_data,
                "sys_toc": sys_toc,
                "sys_toc_classified": sys_toc_classified,
                "map_title": map_title,
                "map_organization": map_organization,
                "map_published_year": map_published_year,
                "map_document_type": map_document_type,
                "map_country": map_country,
                "map_language": map_language,
                "map_region": map_region,
                "map_theme": map_theme,
                "map_pdf_url": map_pdf_url,
                "map_report_url": map_report_url,
                "sys_parsed_folder": sys_parsed_folder,
                "sys_filepath": sys_filepath,
                "sys_language": sys_language,
            }
            results[str(doc_id)] = payload
        return results

    def fetch_doc_sys_fields(
        self, doc_ids: Optional[Iterable[str]] = None
    ) -> Dict[str, Dict[str, Any]]:
        params: List[Any] = []
        where_clause: sql.Composable = sql.SQL("")
        if doc_ids:
            ids = [str(doc_id) for doc_id in doc_ids if doc_id is not None]
            if ids:
                where_clause = sql.SQL("WHERE doc_id IN ({})").format(
                    _placeholders(len(ids))
                )
                params = list(ids)
        query = sql.SQL("""
            SELECT doc_id, sys_data
            FROM {table}
            {where_clause}
        """).format(table=sql.Identifier(self.docs_table), where_clause=where_clause)
        results: Dict[str, Dict[str, Any]] = {}
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                for doc_id, sys_data in cur.fetchall():
                    results[str(doc_id)] = sys_data or {}
        return results

    def fetch_doc_raw_metadata(self, doc_id: str) -> Dict[str, Any]:
        """The source metadata stored for one document, or ``{}`` if it has none."""
        query = sql.SQL(
            "SELECT src_doc_raw_metadata FROM {table} WHERE doc_id = %s"
        ).format(table=sql.Identifier(self.docs_table))
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, [str(doc_id)])
                row = cur.fetchone()
        return (row[0] if row else None) or {}

    def fetch_doc_ids_indexed_without_chunks(self) -> List[str]:
        """Return ids of documents marked indexed that have no chunk rows.

        Such a document is a silent failure: it answers no search and every
        later run skips it, because its status says the work is done.
        """
        query = sql.SQL("""
            SELECT d.doc_id
            FROM {docs} d
            WHERE d.sys_status = 'indexed'
              AND NOT EXISTS (
                  SELECT 1 FROM {chunks} c WHERE c.doc_id = d.doc_id
              )
        """).format(
            docs=sql.Identifier(self.docs_table),
            chunks=sql.Identifier(self.chunks_table),
        )
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                return [str(row[0]) for row in cur.fetchall()]

    def fetch_docs_by_status(
        self, status: str, year: int | None = None
    ) -> List[Dict[str, Any]]:
        params: List[Any] = [status]
        year_clause = sql.SQL("")
        if year is not None:
            year_clause = sql.SQL("AND map_published_year = %s")
            params.append(str(year))
        query = sql.SQL("""
            SELECT doc_id, sys_data, map_title, map_organization, map_published_year,
                   map_document_type, map_country, map_language, map_region, map_theme,
                   map_pdf_url, map_report_url, sys_status, sys_parsed_folder
            FROM {table}
            WHERE sys_status = %s
            {year_clause}
        """).format(table=sql.Identifier(self.docs_table), year_clause=year_clause)
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, params)
                rows = cur.fetchall()
        results = []
        for row in rows:
            (
                doc_id,
                sys_data,
                map_title,
                map_organization,
                map_published_year,
                map_document_type,
                map_country,
                map_language,
                map_region,
                map_theme,
                map_pdf_url,
                map_report_url,
                sys_status,
                sys_parsed_folder_col,
            ) = row
            sys_filepath = None
            sys_parsed_folder = sys_parsed_folder_col
            if isinstance(sys_data, dict):
                sys_filepath = sys_data.get("sys_filepath")
                if not sys_parsed_folder:
                    sys_parsed_folder = sys_data.get("sys_parsed_folder")

            results.append(
                {
                    "id": doc_id,
                    "sys_data": sys_data,
                    "sys_filepath": sys_filepath,
                    "sys_parsed_folder": sys_parsed_folder,
                    "map_title": map_title,
                    "map_organization": map_organization,
                    "map_published_year": map_published_year,
                    "map_document_type": map_document_type,
                    "map_country": map_country,
                    "map_language": map_language,
                    "map_region": map_region,
                    "map_theme": map_theme,
                    "map_pdf_url": map_pdf_url,
                    "map_report_url": map_report_url,
                    "sys_status": sys_status,
                }
            )
        return results

    def delete_docs_by_title(self, title: str) -> List[str]:
        query = sql.SQL("""
            DELETE FROM {}
            WHERE map_title = %s
            RETURNING doc_id
        """).format(sql.Identifier(self.docs_table))
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (title,))
                deleted_ids = [str(row[0]) for row in cur.fetchall()]
            conn.commit()
        return deleted_ids

    def fetch_doc_ids_by_language(
        self, lang_codes: List[str], limit: int = 5000
    ) -> List[str]:
        """Fetch doc_ids matching any of the given ISO 639-1 language codes."""
        if not lang_codes:
            return []
        query = sql.SQL("""
            SELECT doc_id
            FROM {table}
            WHERE sys_language IN ({placeholders})
            LIMIT %s
        """).format(
            table=sql.Identifier(self.docs_table),
            placeholders=_placeholders(len(lang_codes)),
        )
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, list(lang_codes) + [limit])
                rows = cur.fetchall()
        return [str(row[0]) for row in rows]

    def fetch_doc_ids_by_region(
        self, region_names: List[str], limit: int = 5000
    ) -> List[str]:
        """Fetch doc_ids of documents in any of the given regions.

        Region is a document-level field (it is not stored on chunks), held as a
        ``"; "``-joined string of one or more regions, e.g.
        ``"Asia and the Pacific; Eastern and Southern Africa"``. A document
        matches when one of its region names equals one of ``region_names``
        (ignoring case and surrounding spaces). Region names may contain commas
        (``"Middle East, Northern Africa, and Eastern Europe"``); the request
        parser keeps them whole.

        Args:
            region_names: Selected region names (values OR together).
            limit: Maximum number of doc_ids to return.

        Returns:
            List of matching doc_id strings.
        """
        wanted = [name.strip().lower() for name in region_names if name.strip()]
        if not wanted:
            return []
        query = sql.SQL("""
            SELECT doc_id
            FROM {}
            WHERE map_region IS NOT NULL
              AND EXISTS (
                  SELECT 1
                  FROM unnest(string_to_array(map_region, '; ')) AS region_segment
                  WHERE lower(btrim(region_segment)) = ANY(%s)
              )
            LIMIT %s
        """).format(sql.Identifier(self.docs_table))
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, [wanted, limit])
                rows = cur.fetchall()
        return [str(row[0]) for row in rows]

    def fetch_doc_ids_by_title(self, title: str, limit: int = 5000) -> List[str]:
        query = sql.SQL("""
            SELECT doc_id
            FROM {}
            WHERE map_title ILIKE %s
            LIMIT %s
        """).format(sql.Identifier(self.docs_table))
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (f"%{title}%", limit))
                rows = cur.fetchall()
        return [str(row[0]) for row in rows]

    def fetch_doc_ids_by_exact_titles(
        self, titles: List[str], limit: int = 5000
    ) -> List[str]:
        """Fetch doc_ids whose display title exactly matches any given title.

        Matching is case-insensitive but otherwise exact (no substring), so a
        supplied title resolves only to the document(s) shown under that exact
        title in the UI. Titles are the raw ``map_title`` display values, not the
        sanitized on-disk filename form.

        Args:
            titles: Exact display titles as they appear in the UI.
            limit: Maximum number of doc_ids to return.

        Returns:
            List of matching doc_id strings (empty if none match).
        """
        normalized = [t.strip().lower() for t in titles if t and t.strip()]
        if not normalized:
            return []
        query = sql.SQL("""
            SELECT doc_id
            FROM {}
            WHERE LOWER(map_title) = ANY(%s)
            LIMIT %s
        """).format(sql.Identifier(self.docs_table))
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (normalized, limit))
                rows = cur.fetchall()
        return [str(row[0]) for row in rows]

    def fetch_indexed_doc_ids(self) -> List[str]:
        """Fetch all indexed document IDs."""
        query = sql.SQL("""
            SELECT doc_id
            FROM {}
            WHERE sys_status = 'indexed'
        """).format(sql.Identifier(self.docs_table))
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
        return [str(row[0]) for row in rows]

    def fetch_all_docs(self) -> List[Dict[str, Any]]:
        query = sql.SQL("""
            SELECT
                doc_id,
                src_doc_raw_metadata,
                sys_summary,
                sys_taxonomies,
                sys_status,
                sys_status_timestamp,
                sys_data,
                map_title,
                map_organization,
                map_published_year,
                map_document_type,
                map_country,
                map_language,
                map_region,
                map_theme,
                map_pdf_url,
                map_report_url
            FROM {}
        """).format(sql.Identifier(self.docs_table))
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query)
                rows = cur.fetchall()
        results: List[Dict[str, Any]] = []
        for row in rows:
            (
                doc_id,
                src_doc_raw_metadata,
                sys_summary,
                sys_taxonomies,
                sys_status,
                sys_status_timestamp,
                sys_data,
                map_title,
                map_organization,
                map_published_year,
                map_document_type,
                map_country,
                map_language,
                map_region,
                map_theme,
                map_pdf_url,
                map_report_url,
            ) = row
            sys_filepath = None
            sys_parsed_folder = None
            if isinstance(sys_data, dict):
                sys_filepath = sys_data.get("sys_filepath")
                sys_parsed_folder = sys_data.get("sys_parsed_folder")
            results.append(
                {
                    "id": doc_id,
                    "src_doc_raw_metadata": src_doc_raw_metadata,
                    "sys_summary": sys_summary,
                    "sys_taxonomies": sys_taxonomies,
                    "sys_status": sys_status,
                    "sys_status_timestamp": sys_status_timestamp,
                    "sys_data": sys_data,
                    "sys_filepath": sys_filepath,
                    "sys_parsed_folder": sys_parsed_folder,
                    "map_title": map_title,
                    "map_organization": map_organization,
                    "map_published_year": map_published_year,
                    "map_document_type": map_document_type,
                    "map_country": map_country,
                    "map_language": map_language,
                    "map_region": map_region,
                    "map_theme": map_theme,
                    "map_pdf_url": map_pdf_url,
                    "map_report_url": map_report_url,
                }
            )
        return results

    def fetch_years_for_status(self, status: str) -> List[str]:
        query = sql.SQL("""
            SELECT DISTINCT map_published_year
            FROM {}
            WHERE sys_status = %s
              AND map_published_year IS NOT NULL
              AND map_published_year <> ''
        """).format(sql.Identifier(self.docs_table))
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (status,))
                rows = cur.fetchall()
        return [str(row[0]) for row in rows if row and row[0] is not None]

    def fetch_docs_by_file_checksum(
        self, checksum: str, limit: int = 10
    ) -> List[Dict[str, Any]]:
        columns = [
            "doc_id",
            "src_doc_raw_metadata",
            "sys_summary",
            "sys_taxonomies",
            "sys_data",
            "map_title",
            "map_organization",
            "map_published_year",
            "map_document_type",
            "map_country",
            "map_language",
            "map_region",
            "map_theme",
            "map_pdf_url",
            "map_report_url",
        ]
        query = sql.SQL("""
            SELECT {columns}
            FROM {table}
            WHERE sys_data ->> 'sys_file_checksum' = %s
            LIMIT %s
        """).format(
            columns=_column_list(columns), table=sql.Identifier(self.docs_table)
        )
        rows: List[tuple] = []
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (checksum, limit))
                rows = cur.fetchall()
        results = []
        for row in rows:
            (
                doc_id,
                src_doc_raw_metadata,
                sys_summary,
                sys_taxonomies,
                sys_data,
                map_title,
                map_organization,
                map_published_year,
                map_document_type,
                map_country,
                map_language,
                map_region,
                map_theme,
                map_pdf_url,
                map_report_url,
            ) = row
            results.append(
                {
                    "id": doc_id,
                    "src_doc_raw_metadata": src_doc_raw_metadata,
                    "sys_summary": sys_summary,
                    "sys_taxonomies": sys_taxonomies,
                    "sys_data": sys_data,
                    "map_title": map_title,
                    "map_organization": map_organization,
                    "map_published_year": map_published_year,
                    "map_document_type": map_document_type,
                    "map_country": map_country,
                    "map_language": map_language,
                    "map_region": map_region,
                    "map_theme": map_theme,
                    "map_pdf_url": map_pdf_url,
                    "map_report_url": map_report_url,
                }
            )
        return results

    def fetch_doc_by_sys_filepath(self, sys_filepath: str) -> Optional[Dict[str, Any]]:

        query = sql.SQL("""
            SELECT
                doc_id, src_doc_raw_metadata, sys_summary, sys_taxonomies, sys_data,
                map_title, map_organization, map_published_year, map_document_type,
                map_country, map_language, map_region, map_theme, map_pdf_url,
                map_report_url
            FROM {}
            WHERE sys_data ->> 'sys_filepath' = %s
            LIMIT 1
        """).format(sql.Identifier(self.docs_table))
        row = None
        with self._get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(query, (sys_filepath,))
                row = cur.fetchone()
        if not row:
            return None
        (
            doc_id,
            src_doc_raw_metadata,
            sys_summary,
            sys_taxonomies,
            sys_data,
            map_title,
            map_organization,
            map_published_year,
            map_document_type,
            map_country,
            map_language,
            map_region,
            map_theme,
            map_pdf_url,
            map_report_url,
        ) = row
        sys_status: Optional[str] = None
        sys_chunk_count: Optional[str] = None
        sys_filepath_val: Optional[str] = None
        sys_parsed_folder: Optional[str] = None
        if isinstance(sys_data, dict):
            sys_status = sys_data.get("sys_status")
            sys_chunk_count = sys_data.get("sys_chunk_count")
            sys_filepath_val = sys_data.get("sys_filepath")
            sys_parsed_folder = sys_data.get("sys_parsed_folder")
        return {
            "id": doc_id,
            "doc_id": doc_id,
            "src_doc_raw_metadata": src_doc_raw_metadata,
            "sys_summary": sys_summary,
            "sys_taxonomies": sys_taxonomies,
            "sys_data": sys_data,
            "sys_status": sys_status,
            "sys_chunk_count": sys_chunk_count,
            "sys_filepath": sys_filepath_val,
            "sys_parsed_folder": sys_parsed_folder,
            "map_report_url": map_report_url,
        }

    def get_paginated_documents(
        self,
        page: int = 1,
        page_size: int = 20,
        filters: Optional[Dict[str, Any]] = None,
        sort_by: str = "year",
        sort_order: str = "desc",
    ) -> Dict[str, Any]:
        """
        Get documents with pagination, filtering and sorting.
        Mimics the behavior of Database.get_paginated_documents but using Postgres.
        """
        if filters is None:
            filters = {}

        # Mappings for filter fields to DB columns
        filter_map = {
            "organization": "map_organization",
            "document_type": "map_document_type",
            "published_year": "map_published_year",
            "language": "map_language",
            "file_format": "sys_data ->> 'sys_file_format'",
            "status": "sys_status",
            "ocr_applied": "sys_ocr_applied",
            "sdg": "sys_taxonomies ->> 'sdg'",
            "date": "sys_status_timestamp",
        }

        return self._get_paginated_documents_impl(
            page, page_size, filters, filter_map, sort_by, sort_order
        )

    _ALLOWED_TAXONOMY_KEYS = frozenset({"sdg", "cross_cutting_theme"})

    @staticmethod
    def _taxonomy_clause(key: str, value: Any, params: List[Any]) -> Optional[str]:
        """Build a WHERE clause for taxonomy (JSONB) filters.

        Uses jsonb_path_exists with the ``vars`` argument so that
        taxonomy codes are passed as query parameters, not interpolated
        into the SQL string.  ``key`` is validated against a strict
        whitelist to prevent injection via the JSONB path.
        """
        if key not in PostgresDocMixin._ALLOWED_TAXONOMY_KEYS:
            return None

        codes = value if isinstance(value, list) else [value]
        if not codes:
            return None

        # jsonb_path_exists(col, '$.sdg[*].code ? (@ == $v)',
        #                   jsonb_build_object('v', %s))
        path = f"$.{key}[*].code ? (@ == $v)"
        conditions = []
        for code in codes:
            conditions.append(
                f"jsonb_path_exists(sys_taxonomies, "
                f"'{path}', jsonb_build_object('v', %s::text))"
            )
            params.append(str(code))
        return f"({' OR '.join(conditions)})"

    @staticmethod
    def _column_clause(col: str, value: Any, params: List[Any]) -> str:
        """Build a WHERE clause for a standard column, supporting lists."""
        if isinstance(value, list):
            placeholders = ", ".join(["%s"] * len(value))
            params.extend(value)
            return f"{col} IN ({placeholders})"
        params.append(value)
        return f"{col} = %s"

    @staticmethod
    def _toc_approved_clause(value: Any) -> str:
        if str(value).lower() == "true":
            return "(sys_data ->> 'sys_toc_approved')::boolean IS TRUE"
        cond = "(sys_data ->> 'sys_toc_approved')::boolean IS NOT TRUE"
        return f"({cond} OR sys_data ->> 'sys_toc_approved' IS NULL)"

    @staticmethod
    def _ocr_applied_clause(value: Any, col: str) -> str:
        if value:
            return f"{col} IS TRUE"
        return f"({col} IS NOT TRUE OR {col} IS NULL)"

    def _special_clause(
        self, key: str, value: Any, params: List[Any], filter_map: Dict[str, str]
    ) -> Optional[str]:
        """Clauses for filter keys that are not plain column comparisons.

        Returns ``None`` when ``key`` is an ordinary column filter (handled
        by ``_column_clause``) or unknown.
        """
        if key == "title":
            titles = value if isinstance(value, list) else [value]
            params.extend(f"%{title}%" for title in titles)
            return "(" + " OR ".join(["map_title ILIKE %s"] * len(titles)) + ")"
        if key == "search":
            params.extend([f"%{value}%", f"%{value}%"])
            return "(map_title ILIKE %s OR sys_summary ILIKE %s)"
        if key == "toc_approved":
            return self._toc_approved_clause(value)
        if key == "hidden":
            return f"(sys_data ->> '{HIDDEN_FIELD}')::boolean IS TRUE"
        if key == "ocr_applied":
            return self._ocr_applied_clause(
                value, filter_map.get(key, "sys_ocr_applied")
            )
        if key in ("sdg", "cross_cutting_theme"):
            return self._taxonomy_clause(key, value, params) or None
        return None

    _SPECIAL_FILTER_KEYS = frozenset(
        {
            "title",
            "search",
            "toc_approved",
            "hidden",
            "ocr_applied",
            "sdg",
            "cross_cutting_theme",
        }
    )

    def _build_filter_clauses(
        self, filters: Dict[str, Any], filter_map: Dict[str, str]
    ) -> Tuple[List[str], List[Any]]:
        where_clauses: List[str] = []
        params: List[Any] = []

        # Hidden (moderated) documents are left out unless the caller, an
        # administrator, asks for them explicitly.
        if not filters.get("include_hidden"):
            where_clauses.append(HIDDEN_SQL_CLAUSE)

        for key, value in filters.items():
            if not value or key == "include_hidden":
                continue
            if key in self._SPECIAL_FILTER_KEYS:
                clause = self._special_clause(key, value, params, filter_map)
            elif key in filter_map:
                clause = self._column_clause(filter_map[key], value, params)
            else:
                clause = None
            if clause:
                where_clauses.append(clause)

        return where_clauses, params

    def _get_paginated_documents_impl(
        self,
        page: int,
        page_size: int,
        filters: Dict[str, Any],
        filter_map: Dict[str, str],
        sort_by: str,
        sort_order: str,
    ) -> Dict[str, Any]:

        where_clauses, params = self._build_filter_clauses(filters, filter_map)

        # Each clause is built only from the fixed fragments above (filter_map
        # values, sort_map, the clause helpers) and %s placeholders; the
        # filter values themselves travel as parameters.
        where_sql: sql.Composable = sql.SQL("")
        if where_clauses:
            where_sql = sql.SQL("WHERE ") + sql.SQL(" AND ").join(
                sql.SQL(clause) for clause in where_clauses
            )

        # Sort mapping — all values are hardcoded SQL fragments, never user input
        sort_map = {
            "year": "map_published_year",
            "title": "map_title",
            "last_updated": (
                "COALESCE(to_timestamp(sys_last_updated), "
                "sys_status_timestamp, '1970-01-01'::timestamp)"
            ),
            "sdg": "COALESCE(sys_taxonomies->'sdg'->0->>'code', 'zzz')",
            "cross_cutting_theme": (
                "COALESCE(sys_taxonomies->'cross_cutting_theme'" "->0->>'code', 'zzz')"
            ),
        }
        sort_col = sort_map.get(sort_by, "map_published_year")

        # Handle sort order
        order_direction = "DESC" if sort_order.lower() == "desc" else "ASC"

        table = sql.Identifier(self.docs_table)

        # Count query
        count_query = sql.SQL("SELECT COUNT(*) FROM {table} {where_sql}").format(
            table=table, where_sql=where_sql
        )

        # Data query
        offset = (page - 1) * page_size
        query = sql.SQL("""
            SELECT
                doc_id,
                src_doc_raw_metadata,
                sys_summary,
                sys_full_summary,
                sys_taxonomies,
                sys_status,
                sys_status_timestamp,
                sys_data,
                sys_file_format,
                sys_file_size_mb,
                sys_page_count,
                sys_language,
                sys_stages,
                sys_last_updated,
                sys_error_message,
                map_title,
                map_organization,
                map_published_year,
                map_document_type,
                map_country,
                map_language,
                map_region,
                map_theme,
                map_pdf_url,
                map_report_url,
                sys_ocr_applied
            FROM {table}
            {where_sql}
            ORDER BY {sort_col} {order_direction}
            LIMIT %s OFFSET %s
        """).format(
            table=table,
            where_sql=where_sql,
            sort_col=sql.SQL(sort_col),
            order_direction=sql.SQL(order_direction),
        )

        total = 0
        documents = []

        with self._get_conn() as conn:
            with conn.cursor() as cur:
                # Get total count
                cur.execute(count_query, params)
                total = cur.fetchone()[0]

                # Get page data
                cur.execute(query, params + [page_size, offset])
                rows = cur.fetchall()

                for row in rows:
                    (
                        doc_id,
                        src_doc_raw_metadata,
                        sys_summary,
                        sys_full_summary,
                        sys_taxonomies,
                        sys_status,
                        sys_status_timestamp,
                        sys_data,
                        sys_file_format,
                        sys_file_size_mb,
                        sys_page_count,
                        sys_language,
                        sys_stages,
                        sys_last_updated,
                        sys_error_message,
                        map_title,
                        map_organization,
                        map_published_year,
                        map_document_type,
                        map_country,
                        map_language,
                        map_region,
                        map_theme,
                        map_pdf_url,
                        map_report_url,
                        sys_ocr_applied,
                    ) = row

                    sys_toc = None
                    sys_toc_classified = None
                    sys_toc_approved = None
                    sys_filepath = None
                    sys_hidden = None
                    sys_hidden_reason = None
                    if isinstance(sys_data, dict):
                        sys_toc = sys_data.get("sys_toc")
                        sys_toc_classified = sys_data.get("sys_toc_classified")
                        sys_toc_approved = sys_data.get("sys_toc_approved")
                        sys_filepath = sys_data.get("sys_filepath")
                        sys_hidden = sys_data.get(HIDDEN_FIELD)
                        sys_hidden_reason = sys_data.get(HIDDEN_REASON_FIELD)

                    documents.append(
                        {
                            "id": doc_id,
                            "doc_id": doc_id,
                            "src_doc_raw_metadata": src_doc_raw_metadata,
                            "sys_summary": sys_summary,
                            "sys_full_summary": sys_full_summary,
                            "sys_taxonomies": sys_taxonomies,
                            "sys_status": sys_status,
                            "sys_status_timestamp": sys_status_timestamp,
                            "sys_data": sys_data,
                            "sys_file_format": sys_file_format,
                            "sys_file_size_mb": sys_file_size_mb,
                            "sys_page_count": sys_page_count,
                            "sys_language": sys_language,
                            "sys_stages": sys_stages,
                            "sys_last_updated": sys_last_updated,
                            "sys_error_message": sys_error_message,
                            "sys_toc": sys_toc,
                            "sys_toc_classified": sys_toc_classified,
                            "sys_toc_approved": sys_toc_approved,
                            "sys_filepath": sys_filepath,
                            "sys_hidden": sys_hidden,
                            "sys_hidden_reason": sys_hidden_reason,
                            "map_title": map_title,
                            "map_organization": map_organization,
                            "map_published_year": map_published_year,
                            "map_document_type": map_document_type,
                            "map_country": map_country,
                            "map_language": map_language,
                            "map_region": map_region,
                            "map_theme": map_theme,
                            "map_pdf_url": map_pdf_url,
                            "map_report_url": map_report_url,
                            "sys_ocr_applied": sys_ocr_applied,
                        }
                    )

        total_pages = (total + page_size - 1) // page_size

        return {
            "documents": documents,
            "total": total,
            "page": page,
            "page_size": page_size,
            "total_pages": total_pages,
        }
