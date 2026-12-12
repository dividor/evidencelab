"""Unit tests for Azure Foundry reranker (extracted module)."""

import json
from unittest.mock import patch

import pytest
import requests

from ui.backend.services.azure_foundry_reranker import (
    _get_azure_foundry_api_key,
    _get_azure_foundry_rerank_endpoint,
    _scores_from_data,
    _scores_from_list,
    _scores_from_results,
    max_wait_seconds,
    parse_azure_rerank_response,
    rerank_with_azure_foundry,
)

# --- _scores_from_results ---


def test_scores_from_results_indexed():
    results = [
        {"index": 1, "relevance_score": 0.9},
        {"index": 0, "relevance_score": 0.5},
    ]
    scores = _scores_from_results(results, 2)
    assert scores == [0.5, 0.9]


def test_scores_from_results_unindexed():
    results = [{"score": 0.8}, {"score": 0.6}]
    scores = _scores_from_results(results, 2)
    assert scores == [0.8, 0.6]


def test_scores_from_results_empty():
    assert _scores_from_results([], 2) is None


def test_scores_from_results_none():
    assert _scores_from_results(None, 2) is None


# --- _scores_from_list ---


def test_scores_from_list_valid():
    assert _scores_from_list([0.5, 0.9, 0.1]) == [0.5, 0.9, 0.1]


def test_scores_from_list_with_ints():
    assert _scores_from_list([1, 2, 3]) == [1.0, 2.0, 3.0]


def test_scores_from_list_invalid():
    assert _scores_from_list("not a list") is None


def test_scores_from_list_invalid_items():
    assert _scores_from_list([0.5, "bad"]) is None


# --- _scores_from_data ---


def test_scores_from_data_with_results_key():
    data = {"results": [{"index": 0, "relevance_score": 0.7}]}
    scores = _scores_from_data(data, 1)
    assert scores == [0.7]


def test_scores_from_data_with_scores_key():
    data = {"scores": [0.5, 0.8]}
    scores = _scores_from_data(data, 2)
    assert scores == [0.5, 0.8]


def test_scores_from_data_non_dict():
    assert _scores_from_data("not a dict", 2) is None


# --- parse_azure_rerank_response ---


def test_parse_response_from_string():
    response = json.dumps({"results": [{"index": 0, "relevance_score": 0.9}]})
    scores = parse_azure_rerank_response(response, 1)
    assert scores == [0.9]


def test_parse_response_from_dict():
    response = {"results": [{"index": 0, "relevance_score": 0.5}]}
    scores = parse_azure_rerank_response(response, 1)
    assert scores == [0.5]


def test_parse_response_invalid_json():
    with pytest.raises(ValueError, match="not valid JSON"):
        parse_azure_rerank_response("not json", 1)


def test_parse_response_missing_scores():
    with pytest.raises(ValueError, match="missing scores"):
        parse_azure_rerank_response({"other": "data"}, 1)


# --- _get_azure_foundry_api_key ---


def test_get_api_key_from_env(monkeypatch):
    monkeypatch.setenv("AZURE_FOUNDRY_KEY", "test-key")
    assert _get_azure_foundry_api_key() == "test-key"


def test_get_api_key_raises_when_missing(monkeypatch):
    monkeypatch.delenv("AZURE_FOUNDRY_KEY", raising=False)
    with pytest.raises(ValueError, match="AZURE_FOUNDRY_KEY"):
        _get_azure_foundry_api_key()


# --- _get_azure_foundry_rerank_endpoint ---


def test_endpoint_from_config():
    config = {"endpoint_url": "https://my-resource.services.ai.azure.com"}
    endpoint = _get_azure_foundry_rerank_endpoint(config, "model")
    assert endpoint == (
        "https://my-resource.services.ai.azure.com/providers/cohere/v2/rerank"
    )


def test_endpoint_passthrough_cohere_url():
    config = {
        "endpoint_url": "https://my-resource.services.ai.azure.com/providers/cohere/v2/rerank"
    }
    endpoint = _get_azure_foundry_rerank_endpoint(config, "model")
    assert endpoint == (
        "https://my-resource.services.ai.azure.com/providers/cohere/v2/rerank"
    )


def test_endpoint_raises_when_missing(monkeypatch):
    monkeypatch.delenv("AZURE_FOUNDRY_ENDPOINT", raising=False)
    with pytest.raises(ValueError, match="not configured"):
        _get_azure_foundry_rerank_endpoint({}, "model")


# --- waiting out a rate limit (HTTP 429) ---
#
# Azure Foundry's Cohere reranker allows about 20 requests a minute. Once they
# are used, it answers 429 with retry-after-ms. The call waits as asked and is
# sent again, within AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS in total.

_AZURE = "ui.backend.services.azure_foundry_reranker"
_ENDPOINT = "https://example.services.ai.azure.com/providers/cohere/v2/rerank"
_SCORES = {
    "results": [
        {"index": 0, "relevance_score": 0.9},
        {"index": 1, "relevance_score": 0.2},
    ]
}


def _answer(status, payload=None, headers=None):
    """A real requests.Response with this status, JSON body and headers."""
    response = requests.Response()
    response.status_code = status
    body = payload if payload is not None else {}
    response._content = json.dumps(body).encode("utf-8")
    response.headers.update(headers or {})
    response.url = _ENDPOINT
    return response


def _ok(payload=_SCORES):
    return _answer(200, payload)


def _rate_limited(headers=None):
    return _answer(429, headers=headers)


def _rerank(endpoint="https://example.services.ai.azure.com"):
    return rerank_with_azure_foundry(
        "bid rigging",
        ["first passage", "second passage"],
        "Cohere-rerank-v4.0-fast",
        {"endpoint": endpoint},
    )


@pytest.fixture
def azure_key(monkeypatch):
    monkeypatch.setenv("AZURE_FOUNDRY_KEY", "unit-test-key")
    monkeypatch.delenv("AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS", raising=False)


def test_rerank_when_answered_then_posts_the_request_once(azure_key):
    with patch(f"{_AZURE}.requests.post", return_value=_ok()) as post:
        scores = _rerank()

    assert scores == [0.9, 0.2]
    post.assert_called_once()
    assert post.call_args.args == (_ENDPOINT,)
    assert post.call_args.kwargs["timeout"] == 10
    assert post.call_args.kwargs["headers"] == {
        "api-key": "unit-test-key",
        "Content-Type": "application/json",
    }
    assert json.loads(post.call_args.kwargs["data"]) == {
        "model": "Cohere-rerank-v4.0-fast",
        "query": "bid rigging",
        "documents": ["first passage", "second passage"],
        "top_n": 2,
    }


def test_rerank_when_endpoint_is_not_https_then_refused_before_sending(azure_key):
    with (
        patch(f"{_AZURE}.requests.post") as post,
        pytest.raises(ValueError, match="must use HTTPS"),
    ):
        _rerank("http://example.services.ai.azure.com")

    post.assert_not_called()


def test_rerank_when_rate_limited_then_waits_as_asked_and_sends_again(azure_key):
    replies = [_rate_limited({"retry-after-ms": "1300"}), _ok()]
    with (
        patch(f"{_AZURE}.requests.post", side_effect=replies) as post,
        patch(f"{_AZURE}.time.sleep") as sleep,
    ):
        scores = _rerank()

    assert scores == [0.9, 0.2]
    sleep.assert_called_once_with(pytest.approx(1.3))
    first, second = post.call_args_list
    assert first == second


def test_rerank_when_429_names_no_wait_then_backs_off_from_one_second(azure_key):
    replies = [_rate_limited(), _rate_limited(), _ok()]
    with (
        patch(f"{_AZURE}.requests.post", side_effect=replies),
        patch(f"{_AZURE}.time.sleep") as sleep,
    ):
        _rerank()

    first, second = (call.args[0] for call in sleep.call_args_list)
    assert 0.5 <= first <= 1.0
    assert 1.0 <= second <= 2.0


def test_rerank_when_still_limited_at_the_wait_limit_then_raises_the_429(
    azure_key, monkeypatch
):
    monkeypatch.setenv("AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS", "5")
    replies = [_rate_limited({"retry-after-ms": "2000"}) for _ in range(6)]
    with (
        patch(f"{_AZURE}.requests.post", side_effect=replies) as post,
        patch(f"{_AZURE}.time.sleep") as sleep,
        pytest.raises(requests.HTTPError) as raised,
    ):
        _rerank()

    assert raised.value.response.status_code == 429
    # Two waits of 2 s fit in 5 s; a third would pass it, so the third 429 is raised.
    assert [call.args[0] for call in sleep.call_args_list] == [2.0, 2.0]
    assert post.call_count == 3


def test_rerank_when_waiting_is_turned_off_then_the_first_429_is_raised(
    azure_key, monkeypatch
):
    monkeypatch.setenv("AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS", "0")
    with (
        patch(
            f"{_AZURE}.requests.post",
            side_effect=[_rate_limited({"retry-after-ms": "500"})],
        ),
        patch(f"{_AZURE}.time.sleep") as sleep,
        pytest.raises(requests.HTTPError),
    ):
        _rerank()

    sleep.assert_not_called()


@pytest.mark.parametrize("code", [304, 400, 401, 500, 503])
def test_rerank_when_other_http_status_then_raised_without_waiting(azure_key, code):
    with (
        patch(f"{_AZURE}.requests.post", side_effect=[_answer(code)]) as post,
        patch(f"{_AZURE}.time.sleep") as sleep,
        pytest.raises(requests.HTTPError) as raised,
    ):
        _rerank()

    assert raised.value.response.status_code == code
    assert post.call_count == 1
    sleep.assert_not_called()


@pytest.mark.parametrize(
    "error", [requests.ConnectionError("refused"), requests.Timeout("slow")]
)
def test_rerank_when_unreachable_then_raised_without_waiting(azure_key, error):
    with (
        patch(f"{_AZURE}.requests.post", side_effect=[error]) as post,
        patch(f"{_AZURE}.time.sleep") as sleep,
        pytest.raises(type(error)),
    ):
        _rerank()

    assert post.call_count == 1
    sleep.assert_not_called()


def test_max_wait_when_unset_then_thirty_seconds(monkeypatch):
    monkeypatch.delenv("AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS", raising=False)
    assert max_wait_seconds() == 30.0


@pytest.mark.parametrize("raw", ["soon", "-1"])
def test_max_wait_when_not_a_usable_number_then_refused(monkeypatch, raw):
    monkeypatch.setenv("AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS", raw)
    with pytest.raises(ValueError, match="AZURE_FOUNDRY_RERANK_MAX_WAIT_SECONDS"):
        max_wait_seconds()
