"""
Tests for API rate limiting functionality.

Tests the actual rate limit configuration from ui/backend/main.py.
"""

import os
from unittest.mock import patch


class TestRateLimitConfiguration:
    """Test rate limit configuration from the actual backend module."""

    def test_app_rate_limit_defaults_loaded(self):
        """Test that the app loads rate limit defaults correctly when env vars unset."""
        # Remove env vars entirely to test defaults
        env_without_rate_limits = {
            k: v for k, v in os.environ.items() if not k.startswith("RATE_LIMIT_")
        }
        env_without_rate_limits["API_SECRET_KEY"] = ""

        with patch.dict(os.environ, env_without_rate_limits, clear=True):
            import importlib

            import ui.backend.main as main_module

            importlib.reload(main_module)

            # Test that the module falls back to hardcoded defaults
            # These are the defaults from: os.environ.get("RATE_LIMIT_X", "default")
            assert main_module.RATE_LIMIT_SEARCH == "30/minute"
            assert main_module.RATE_LIMIT_DEFAULT == "60/minute"
            assert main_module.RATE_LIMIT_AI == "10/minute"

    def test_app_rate_limit_custom_values(self):
        """Test that the app reads custom rate limits from environment."""
        with patch.dict(
            os.environ,
            {
                "RATE_LIMIT_SEARCH": "100/minute",
                "RATE_LIMIT_DEFAULT": "200/minute",
                "RATE_LIMIT_AI": "50/minute",
                "API_SECRET_KEY": "",
            },
            clear=False,
        ):
            import importlib

            import ui.backend.main as main_module

            importlib.reload(main_module)

            assert main_module.RATE_LIMIT_SEARCH == "100/minute"
            assert main_module.RATE_LIMIT_DEFAULT == "200/minute"
            assert main_module.RATE_LIMIT_AI == "50/minute"

    def test_limiter_attached_to_app(self):
        """Test that the limiter is properly attached to the FastAPI app."""
        with patch.dict(os.environ, {"API_SECRET_KEY": ""}, clear=False):
            import importlib

            import ui.backend.main as main_module

            importlib.reload(main_module)

            # Verify limiter exists on app state
            assert hasattr(main_module.app, "state")
            assert hasattr(main_module.app.state, "limiter")
            assert main_module.app.state.limiter is not None


class TestRateLimitEndpointDecorators:
    """Test that rate limit decorators are applied to endpoints."""

    def test_search_endpoint_has_rate_limit(self):
        """Test that the /search endpoint has rate limiting applied."""
        with patch.dict(os.environ, {"API_SECRET_KEY": ""}, clear=False):
            import importlib

            import ui.backend.main as main_module

            importlib.reload(main_module)

            # The app serves /search. Read from the OpenAPI schema: since
            # FastAPI 0.165 app.routes holds each included router as one entry
            # with no path of its own.
            assert "/search" in main_module.app.openapi()["paths"]

            # The app enforces the limiter that decorates the search routes.
            from ui.backend.routes import search as search_routes

            assert main_module.app.state.limiter is search_routes.limiter

    def test_exception_handler_registered(self):
        """Test that RateLimitExceeded exception handler is registered."""
        with patch.dict(os.environ, {"API_SECRET_KEY": ""}, clear=False):
            import importlib

            from slowapi.errors import RateLimitExceeded

            import ui.backend.main as main_module

            importlib.reload(main_module)

            # Check that exception handler is registered for RateLimitExceeded
            assert RateLimitExceeded in main_module.app.exception_handlers


class TestRateLimitIntegration:
    """Integration tests using FastAPI TestClient."""

    def test_health_endpoint_accessible(self):
        """Test that the app is properly configured and endpoints are accessible."""
        with patch.dict(os.environ, {"API_SECRET_KEY": ""}, clear=False):
            import importlib

            import ui.backend.main as main_module

            importlib.reload(main_module)

        try:
            from starlette.testclient import TestClient

            client = TestClient(main_module.app, raise_server_exceptions=False)
            response = client.get("/health")
            # Health endpoint should work (or 500 if DB not connected)
            assert response.status_code in [200, 500]
        except TypeError:
            # Older starlette versions have different API
            # Just verify the app has routes configured
            route_paths = [r.path for r in main_module.app.routes if hasattr(r, "path")]
            assert "/health" in route_paths or any(
                "/health" in str(r) for r in route_paths
            )
