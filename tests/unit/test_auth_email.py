"""Unit tests for the email sending utility."""

import logging
from unittest.mock import AsyncMock, patch

import pytest

from ui.backend.auth.email import password_reset_email_html, send_email


class TestSendEmail:
    """Tests for the send_email utility function."""

    @pytest.mark.asyncio
    async def test_skips_when_smtp_host_not_configured(self):
        """When SMTP_HOST is empty, send_email should silently skip."""
        with patch("ui.backend.auth.email.SMTP_HOST", ""):
            # Should not raise
            await send_email("user@test.com", "Test", "<p>Hello</p>")

    @pytest.mark.asyncio
    async def test_skipped_email_when_logged_then_its_link_is_not(self, caplog):
        """The link in a reset email opens the account, so it never reaches the
        log; the log still says which email was skipped and why."""
        link = "https://example.org?reset-password=the-token"
        body = password_reset_email_html(link)
        with (
            patch("ui.backend.auth.email.SMTP_HOST", ""),
            caplog.at_level(logging.DEBUG),
        ):
            await send_email("user@test.com", "Reset your password", body)
        assert "the-token" not in caplog.text
        assert "reset-password" not in caplog.text
        assert "user@test.com (Reset your password)" in caplog.text
        assert "SMTP_HOST is not set" in caplog.text

    @pytest.mark.asyncio
    async def test_sends_email_when_configured(self):
        """When SMTP is configured, send_email should call aiosmtplib.send."""
        with (
            patch("ui.backend.auth.email.SMTP_HOST", "smtp.example.com"),
            patch(
                "ui.backend.auth.email.aiosmtplib.send", new_callable=AsyncMock
            ) as mock_send,
        ):
            await send_email("user@test.com", "Verify", "<p>Click here</p>")
            mock_send.assert_called_once()
            call_kwargs = mock_send.call_args
            assert call_kwargs.kwargs["hostname"] == "smtp.example.com"

    @pytest.mark.asyncio
    async def test_raises_on_smtp_failure(self):
        """When SMTP sending fails, the exception should propagate."""
        with (
            patch("ui.backend.auth.email.SMTP_HOST", "smtp.example.com"),
            patch(
                "ui.backend.auth.email.aiosmtplib.send",
                new_callable=AsyncMock,
                side_effect=ConnectionError("Connection refused"),
            ),
        ):
            with pytest.raises(ConnectionError):
                await send_email("user@test.com", "Verify", "<p>Click here</p>")
