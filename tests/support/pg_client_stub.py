"""A real PostgresClient whose database connection is a mock.

The client's own query-building code runs unchanged; only the connection
is replaced, so tests can read back each statement the client sent and
render it with ``tests.support.sql_render``.
"""

from __future__ import annotations

from typing import Any, List, Optional, Tuple
from unittest.mock import MagicMock

from pipeline.db.postgres_client import PostgresClient
from tests.support.sql_render import render, squash


def make_pg_client(source: str = "uneg") -> Tuple[PostgresClient, MagicMock]:
    """A PostgresClient for ``source`` whose cursor is a MagicMock."""
    client = PostgresClient.__new__(PostgresClient)
    client.data_source = source
    client.docs_table = f"docs_{source}"
    client.chunks_table = f"chunks_{source}"
    client._ensured_doc_sys_columns = set()
    client._ensured_doc_map_columns = set()
    client._ensured_chunk_sys_columns = set()

    cursor = MagicMock()
    cursor.fetchall.return_value = []
    cursor.fetchone.return_value = (0,)
    conn = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cursor
    get_conn = MagicMock()
    get_conn.return_value.__enter__.return_value = conn
    client._get_conn = get_conn
    return client, cursor


def executed(cursor: MagicMock, render_conn: Any) -> List[Tuple[str, Optional[Any]]]:
    """Each statement the cursor ran, as (SQL text, parameters)."""
    statements = []
    for call in cursor.execute.call_args_list:
        query = call.args[0]
        text = squash(query) if isinstance(query, str) else render(query, render_conn)
        params = call.args[1] if len(call.args) > 1 else None
        statements.append((text, params))
    return statements
