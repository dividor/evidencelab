"""Tests for the Cohere-compatible reranker provider."""

import json
from unittest.mock import patch

import pytest
import requests

from pipeline.db import config as db_config
from ui.backend.services import cohere_compatible_reranker as mod
from ui.backend.services.google_vertex_reranker import RerankerUnavailableError

MODULE = "ui.backend.services.cohere_compatible_reranker"


def _answer(status, body):
    """A real requests.Response with this status and body text."""
    response = requests.Response()
    response.status_code = status
    response._content = body.encode("utf-8")
    response.url = "https://api.example.com/v2/rerank"
    return response


def _response(payload):
    return _answer(200, json.dumps(payload))


def _http_error(code, body="boom"):
    return _answer(code, body)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("COHERE_BASE_URL", "https://api.example.com/v2")
    monkeypatch.setenv("COHERE_API_KEY", "secret")


class TestEndpoint:
    def test_appends_rerank(self):
        assert mod._get_endpoint({}) == "https://api.example.com/v2/rerank"

    def test_does_not_duplicate_rerank_or_slash(self, monkeypatch):
        monkeypatch.setenv("COHERE_BASE_URL", "https://api.example.com/v2/rerank/")
        assert mod._get_endpoint({}) == "https://api.example.com/v2/rerank"

    def test_config_endpoint_wins(self):
        cfg = {"endpoint_url": "https://other.example.com/r"}
        assert mod._get_endpoint(cfg) == "https://other.example.com/r/rerank"

    def test_custom_env_name(self, monkeypatch):
        monkeypatch.setenv("MY_URL", "https://custom.example.com")
        assert (
            mod._get_endpoint({"base_url_env": "MY_URL"})
            == "https://custom.example.com/rerank"
        )

    def test_missing_endpoint_raises(self, monkeypatch):
        monkeypatch.delenv("COHERE_BASE_URL")
        with pytest.raises(ValueError, match="COHERE_BASE_URL"):
            mod._get_endpoint({})

    def test_rejects_http(self, monkeypatch):
        monkeypatch.setenv("COHERE_BASE_URL", "http://insecure.example.com")
        with pytest.raises(ValueError, match="HTTPS"):
            mod._get_endpoint({})


class TestApiKey:
    def test_default_env(self):
        assert mod._get_api_key({}) == "secret"

    def test_custom_env(self, monkeypatch):
        monkeypatch.setenv("MY_KEY", "k2")
        config = {"api_key_env": "MY_KEY"}  # pragma: allowlist secret
        assert mod._get_api_key(config) == "k2"

    def test_missing_raises(self, monkeypatch):
        monkeypatch.delenv("COHERE_API_KEY")
        with pytest.raises(ValueError, match="COHERE_API_KEY"):
            mod._get_api_key({})


class TestParse:
    def test_orders_by_index(self):
        data = {
            "results": [
                {"index": 1, "relevance_score": 0.9},
                {"index": 0, "relevance_score": 0.1},
            ]
        }
        assert mod.parse_rerank_response(data, 2) == [0.1, 0.9]

    def test_accepts_score_key(self):
        data = {"results": [{"index": 0, "score": 0.5}]}
        assert mod.parse_rerank_response(data, 1) == [0.5]

    def test_plain_score_list(self):
        assert mod.parse_rerank_response({"scores": [0.2, 0.7]}, 2) == [0.2, 0.7]

    def test_missing_docs_rank_below_returned(self):
        data = {"results": [{"index": 1, "relevance_score": 0.4}]}
        scores = mod.parse_rerank_response(data, 3)
        assert scores[1] == 0.4
        assert scores[0] < 0.4 and scores[2] < 0.4
        assert all(s == s and abs(s) != float("inf") for s in scores)

    @pytest.mark.parametrize(
        "data",
        [
            {},
            {"results": []},
            {"results": [{"index": 5, "relevance_score": 1.0}]},
            {"results": [{"index": 0}]},
            {"results": ["bad"]},
            {"scores": [0.1]},
        ],
    )
    def test_invalid_raises(self, data):
        with pytest.raises(ValueError):
            mod.parse_rerank_response(data, 2)


class TestRerank:
    def test_success_and_request_shape(self):
        payload = {"results": [{"index": 0, "relevance_score": 0.3}]}
        with patch(f"{MODULE}.requests.post", return_value=_response(payload)) as post:
            scores = mod.rerank_with_cohere_compatible("q", ["d"], "model-x", {})
        assert scores == [0.3]
        assert post.call_args.args == ("https://api.example.com/v2/rerank",)
        assert post.call_args.kwargs["headers"] == {
            "Authorization": "Bearer secret",
            "Content-Type": "application/json",
        }
        body = json.loads(post.call_args.kwargs["data"])
        assert body == {
            "model": "model-x",
            "query": "q",
            "documents": ["d"],
            "top_n": 1,
        }

    def test_timeout_from_config(self):
        payload = {"results": [{"index": 0, "relevance_score": 0.3}]}
        with patch(f"{MODULE}.requests.post", return_value=_response(payload)) as post:
            mod.rerank_with_cohere_compatible("q", ["d"], "m", {"timeout": 7})
        assert post.call_args.kwargs["timeout"] == 7

    def test_timeout_when_not_configured_then_default(self):
        payload = {"results": [{"index": 0, "relevance_score": 0.3}]}
        with patch(f"{MODULE}.requests.post", return_value=_response(payload)) as post:
            mod.rerank_with_cohere_compatible("q", ["d"], "m", {})
        assert post.call_args.kwargs["timeout"] == mod.DEFAULT_TIMEOUT_SECONDS

    @pytest.mark.parametrize("code", [429, 500, 503])
    def test_transient_http_errors(self, code):
        with patch(f"{MODULE}.requests.post", return_value=_http_error(code, "busy")):
            with pytest.raises(RerankerUnavailableError, match=f"HTTP {code}\\): busy"):
                mod.rerank_with_cohere_compatible("q", ["d"], "m", {})

    @pytest.mark.parametrize("code", [304, 400, 401, 404])
    def test_client_errors_are_value_errors(self, code):
        with patch(f"{MODULE}.requests.post", return_value=_http_error(code)):
            with pytest.raises(
                ValueError, match=f"Rerank failed \\(HTTP {code}\\): boom"
            ):
                mod.rerank_with_cohere_compatible("q", ["d"], "m", {})

    def test_error_body_when_long_then_cut_to_300_characters(self):
        with patch(
            f"{MODULE}.requests.post", return_value=_http_error(400, "x" * 1000)
        ):
            with pytest.raises(ValueError) as raised:
                mod.rerank_with_cohere_compatible("q", ["d"], "m", {})
        assert str(raised.value) == "Rerank failed (HTTP 400): " + "x" * 300

    @pytest.mark.parametrize(
        "exc",
        [
            requests.ConnectionError("down"),
            requests.ConnectTimeout("slow to connect"),
            requests.ReadTimeout("slow to answer"),
        ],
    )
    def test_network_errors_are_transient(self, exc):
        with patch(f"{MODULE}.requests.post", side_effect=exc):
            with pytest.raises(RerankerUnavailableError, match="Rerank unreachable"):
                mod.rerank_with_cohere_compatible("q", ["d"], "m", {})

    def test_endpoint_when_not_https_then_refused_before_sending(self, monkeypatch):
        monkeypatch.setenv("COHERE_BASE_URL", "http://api.example.com/v2")
        with patch(f"{MODULE}.requests.post") as post:
            with pytest.raises(ValueError, match="must use HTTPS"):
                mod.rerank_with_cohere_compatible("q", ["d"], "m", {})
        post.assert_not_called()


# The name of the second service's key variable (a name, not a key).
SECOND_SERVICE_VARIABLE = "SECOND_RERANK_KEY"


class TestOptionsFromConfigJson:
    """The model's options must survive the registry the search path reads."""

    @staticmethod
    def _registry_entry(**options):
        config = {
            "supported_rerank_models": {
                "two": {"model_id": "m", "provider": "cohere_compatible", **options}
            }
        }
        return db_config._load_rerank_models(config)["two"]

    def test_load_when_options_set_then_reranker_uses_them(self, monkeypatch):
        second_service = "value-of-the-second-variable"
        monkeypatch.setenv("SECOND_RERANK_URL", "https://second.example.com/v1")
        monkeypatch.setenv(SECOND_SERVICE_VARIABLE, second_service)
        entry = self._registry_entry(
            base_url_env="SECOND_RERANK_URL",
            api_key_env=SECOND_SERVICE_VARIABLE,
            timeout=5,
        )
        assert mod._get_endpoint(entry) == "https://second.example.com/v1/rerank"
        assert mod._get_api_key(entry) == second_service
        assert entry["timeout"] == 5

    def test_load_when_options_absent_then_defaults_apply(self):
        entry = self._registry_entry()
        assert "base_url_env" not in entry
        assert "api_key_env" not in entry
        assert "timeout" not in entry
        assert mod._get_endpoint(entry) == "https://api.example.com/v2/rerank"
        assert mod._get_api_key(entry) == "secret"
