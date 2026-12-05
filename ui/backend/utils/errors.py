"""What the API tells a client when a request fails on the server.

Error text can carry SQL, file paths, host names or the state of the database
connection pool, so it stays in the server log. The client gets a fixed
message, unless ``API_DEBUG`` is on (local development only).
"""

from __future__ import annotations

import logging
import os

from fastapi import HTTPException

from pipeline.db.postgres_client_base import PostgresPoolTimeout

API_DEBUG = os.environ.get("API_DEBUG", "false").lower() in ("1", "true", "yes")

INTERNAL_ERROR_DETAIL = "Internal server error"
BUSY_DETAIL = "The service is busy. Please try again in a moment."
INVALID_REQUEST_DETAIL = "Invalid request parameters"
STREAM_FAILED_DETAIL = "The answer could not be finished. Please try again."
TRANSLATION_FAILED_DETAIL = "Translation failed. Please try again."

# ValueError messages that may be shown to clients: they only repeat what the
# client sent.
SAFE_VALUE_ERROR_PREFIXES = ("Invalid data_source:",)


def server_error(exc: Exception, what: str, log: logging.Logger) -> HTTPException:
    """Log EXC under WHAT and return the HTTPException a route raises for it.

    A request that waited too long for a database connection gets 503, so the
    client can tell "busy, try again" from a fault. An HTTPException is a
    deliberate answer (a data source the user may not use is 403) and is kept
    as it is. A ValueError that only repeats what the client sent, such as a
    data source that doesn't exist, is the client's mistake and gets 400, as
    it does when no route catches it. Anything else gets 500. The traceback
    goes to the log, never to the client.
    """
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, ValueError) and str(exc).startswith(SAFE_VALUE_ERROR_PREFIXES):
        log.warning("%s: %s", what, exc)
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, PostgresPoolTimeout):
        log.warning("%s: %s", what, exc)
        return HTTPException(status_code=503, detail=BUSY_DETAIL)
    log.error("%s: %s", what, exc, exc_info=exc)
    return HTTPException(
        status_code=500, detail=str(exc) if API_DEBUG else INTERNAL_ERROR_DETAIL
    )


def translation_failed(exc: Exception, log: logging.Logger) -> HTTPException:
    """Log a failed translation and return the 502 a route raises for it.

    The translation service (Google, LibreTranslate or the LLM) is a separate
    system that did not deliver, hence 502 Bad Gateway. The client gets a
    fixed, plain message; the provider's error and traceback go to the log.
    """
    log.error("Translation failed: %s", exc, exc_info=exc)
    return HTTPException(status_code=502, detail=TRANSLATION_FAILED_DETAIL)


def value_error_detail(exc: ValueError) -> str:
    """The message a client may see for a rejected value."""
    msg = str(exc)
    if API_DEBUG or msg.startswith(SAFE_VALUE_ERROR_PREFIXES):
        return msg
    return INVALID_REQUEST_DETAIL


def stream_error_message(exc: Exception, what: str, log: logging.Logger) -> str:
    """The text a streamed answer (an AI summary, the Assistant) sends the
    client when it fails part-way.

    Messages written for the user are kept: a deliberate HTTPException, the
    day's AI limit, and a summary problem the user can act on. Anything else
    is logged with its traceback under WHAT, and the client gets a fixed
    sentence, because provider and database errors can carry addresses, model
    deployments, the names of secrets or SQL.
    """
    from pipeline.processors.summarization.summary_text import SummaryUserError
    from ui.backend.services.ai_daily_limit import AiDailyLimitReached

    if isinstance(exc, HTTPException):
        return str(exc.detail)
    if isinstance(exc, (AiDailyLimitReached, SummaryUserError)):
        return str(exc)
    if isinstance(exc, PostgresPoolTimeout):
        log.warning("%s: %s", what, exc)
        return BUSY_DETAIL
    log.error("%s: %s", what, exc, exc_info=exc)
    return str(exc) if API_DEBUG else STREAM_FAILED_DETAIL
