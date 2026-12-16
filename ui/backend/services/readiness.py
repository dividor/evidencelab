"""Whether a server can do its job: reach the database and search.

``/health`` only says that the process is running. ``/health/ready``, on the
API and on the MCP server, uses this module to try what every request needs.

The database check opens a new connection each time instead of borrowing one
from a pool. A pool hides the failure that matters most: after the database
password changes, the connections already open keep working while every new one
is refused. In December 2026 that broke sign-in on a production deployment for
two days while ``/health`` said "healthy".
"""

import asyncio
import logging
import time
from typing import Any, Callable, Dict, Optional, Tuple

import psycopg2

from pipeline.db.database import connect_to_qdrant
from pipeline.db.postgres_client_base import build_postgres_dsn

logger = logging.getLogger(__name__)

# Route 53 health checks, which watch this page, allow 2 seconds for an answer
# and count a later one as a failure. libpq's shortest connect timeout is 2.
CONNECT_TIMEOUT_SECONDS = 2

# Anyone can ask for the page without signing in, so an answer is reused for
# this long: however many ask, the database sees one connection per period.
REUSE_SECONDS = 10


def check_database() -> None:
    """Open a new database connection, and close it. Raises if refused."""
    connection = psycopg2.connect(
        build_postgres_dsn(), connect_timeout=CONNECT_TIMEOUT_SECONDS
    )
    connection.close()


def check_search() -> None:
    """Ask Qdrant for its collections, which also proves its key is accepted."""
    client = connect_to_qdrant(timeout=CONNECT_TIMEOUT_SECONDS)
    try:
        client.get_collections()
    finally:
        client.close()


class Readiness:
    """Runs the checks together, at most once per REUSE_SECONDS."""

    def __init__(self, checks: Dict[str, Callable[[], None]]) -> None:
        self._checks = checks
        self._lock = asyncio.Lock()
        self._results: Optional[Dict[str, bool]] = None
        self._checked_at = 0.0

    async def results(self) -> Dict[str, bool]:
        """Each check's name and whether it passed."""
        async with self._lock:
            age = time.monotonic() - self._checked_at
            if self._results is None or age >= REUSE_SECONDS:
                passed = await asyncio.gather(
                    *(self._passes(name) for name in self._checks)
                )
                self._results = dict(zip(self._checks, passed))
                self._checked_at = time.monotonic()
            return self._results

    async def _passes(self, name: str) -> bool:
        try:
            await asyncio.to_thread(self._checks[name])
        except Exception as exc:
            # The reason goes to the log only: the page is public.
            logger.error("Readiness check failed: %s: %s", name, exc)
            return False
        return True


_readiness = Readiness({"database": check_database, "search": check_search})


async def readiness_response() -> Tuple[int, Dict[str, Any]]:
    """The status code and body of ``/health/ready``."""
    results = await _readiness.results()
    ready = all(results.values())
    body = {
        "status": "ready" if ready else "not ready",
        "checks": {name: "ok" if ok else "failed" for name, ok in results.items()},
    }
    return (200 if ready else 503), body
