"""A streamed answer that fails part-way tells the user what they can act on,
and nothing about the server's internals."""

import logging

import pytest
from fastapi import HTTPException

from pipeline.db.postgres_client_base import PostgresPoolTimeout
from pipeline.processors.summarization.summary_text import SummaryTooLargeError
from ui.backend.services.ai_daily_limit import LIMIT_MESSAGE, AiDailyLimitReached
from ui.backend.utils import errors
from ui.backend.utils.errors import (
    BUSY_DETAIL,
    STREAM_FAILED_DETAIL,
    stream_error_message,
)

pytestmark = pytest.mark.unit

LOG = logging.getLogger("test.stream")


def test_message_when_http_exception_then_its_detail():
    exc = HTTPException(status_code=429, detail="Too many requests")
    assert stream_error_message(exc, "summary", LOG) == "Too many requests"


def test_message_when_daily_ai_limit_then_limit_message():
    assert (
        stream_error_message(AiDailyLimitReached(60), "summary", LOG) == LIMIT_MESSAGE
    )


def test_message_when_summary_user_error_then_its_text():
    exc = SummaryTooLargeError("The selection is too long to summarise.")
    assert stream_error_message(exc, "summary", LOG) == (
        "The selection is too long to summarise."
    )


def test_message_when_pool_timeout_then_busy(caplog):
    with caplog.at_level(logging.WARNING, logger="test.stream"):
        message = stream_error_message(PostgresPoolTimeout("pool"), "assistant", LOG)
    assert message == BUSY_DETAIL
    assert "assistant" in caplog.text


def test_message_when_internal_error_then_fixed_text_and_logged(monkeypatch, caplog):
    monkeypatch.setattr(errors, "API_DEBUG", False)
    exc = RuntimeError("connect to https://internal-host:8443/deployments/x failed")
    with caplog.at_level(logging.ERROR, logger="test.stream"):
        message = stream_error_message(exc, "AI summary stream", LOG)
    assert message == STREAM_FAILED_DETAIL
    assert "internal-host" not in message
    assert "internal-host" in caplog.text
    assert caplog.records[-1].exc_info is not None


def test_message_when_debug_on_then_raw_text(monkeypatch):
    monkeypatch.setattr(errors, "API_DEBUG", True)
    exc = RuntimeError("raw provider text")
    assert stream_error_message(exc, "summary", LOG) == "raw provider text"
