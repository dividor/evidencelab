"""Turn psycopg2 SQL objects into text in unit tests, with no database.

psycopg2 quotes identifiers (``sql.Identifier``) through libpq, and libpq
needs a connection object to do it. Unit tests have no database server, so
``unconnected_pg_connection`` starts a connection to a local socket that
listens but never answers. libpq then holds a connection object that is
still waiting for the server, which is enough for the driver's own quoting
code to run. Nothing leaves the machine.

Values belong in query parameters, not in the SQL text, so the helpers here
never need ``sql.Literal``: psycopg2 can only render a literal once the
server has said which text encoding it uses.
"""

from __future__ import annotations

import socket
from contextlib import contextmanager
from typing import Any, Iterator

import psycopg2
from psycopg2 import sql


@contextmanager
def unconnected_pg_connection() -> Iterator[Any]:
    """Yield a psycopg2 connection whose server never answers."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    host, port = listener.getsockname()
    conn = psycopg2.connect(
        host=host,
        port=port,
        dbname="render_only",
        sslmode="disable",
        async_=True,
    )
    try:
        yield conn
    finally:
        conn.close()
        listener.close()


def squash(text: str) -> str:
    """Collapse every run of whitespace to one space, so layout doesn't count."""
    return " ".join(text.split())


def render(query: sql.Composable, conn: Any) -> str:
    """The SQL text psycopg2 sends for ``query``, with whitespace collapsed."""
    return squash(query.as_string(conn))
