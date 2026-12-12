"""Tests for the Azure deployment's AI daily limit job.

The job runs in Azure Container Apps from deploy/azure/ai_daily_limit.py,
which is not a package, so it is loaded from that file here. Azure is never
called: every request goes to a fake.
"""

import importlib.util
import json
import sys
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pytest

pytestmark = pytest.mark.unit

_PATH = Path(__file__).resolve().parents[2] / "deploy" / "azure" / "ai_daily_limit.py"
_SPEC = importlib.util.spec_from_file_location("ai_daily_limit", _PATH)
assert _SPEC is not None and _SPEC.loader is not None
limit = importlib.util.module_from_spec(_SPEC)
# Registered first, as importlib's recipe does, so its dataclasses resolve.
sys.modules[_SPEC.name] = limit
_SPEC.loader.exec_module(limit)

ACCOUNT = (
    "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab"
    "/providers/Microsoft.CognitiveServices/accounts/evidencelab-abc123"
)
NOW = datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc)
PRICES = {
    "gpt-4.1-mini": {
        "input_per_million": 0.4,
        "output_per_million": 1.6,
        "per_thousand_requests": 0,
    },
    "text-embedding-3-small": {
        "input_per_million": 0.02,
        "output_per_million": 0,
        "per_thousand_requests": 0,
    },
    "Cohere-rerank-v4.0-fast": {
        "input_per_million": 0,
        "output_per_million": 0,
        "per_thousand_requests": 2,
    },
}


def _series(deployment: str, totals: List[Optional[float]]) -> dict:
    return {
        "metadatavalues": [
            {"name": {"value": "modeldeploymentname"}, "value": deployment}
        ],
        "data": [{"timeStamp": "2026-12-05T00:00:00Z", "total": t} for t in totals],
    }


def _metrics(**by_metric: List[dict]) -> dict:
    return {
        "value": [
            {"name": {"value": name}, "timeseries": series}
            for name, series in by_metric.items()
        ]
    }


class FakeAzure:
    """Answers the job's requests and records them."""

    def __init__(self, metrics: dict, key_on: bool = True) -> None:
        self.metrics = metrics
        self.key_on = key_on
        self.calls: List[Tuple[str, str, Dict[str, str], Optional[dict]]] = []

    def __call__(
        self, method: str, url: str, headers: Dict[str, str], body: Optional[dict]
    ) -> dict:
        self.calls.append((method, url, headers, body))
        if url.startswith("http://localhost:42356/msi/token"):
            return {"access_token": "test-token"}
        if "/providers/microsoft.insights/metrics" in url:
            return self.metrics
        if method == "GET" and url.startswith(limit.MANAGEMENT + ACCOUNT):
            return {"properties": {"disableLocalAuth": not self.key_on}}
        if method == "PATCH":
            self.key_on = False
            return {}
        raise AssertionError(f"unexpected request {method} {url}")

    @property
    def patches(self) -> list:
        return [call for call in self.calls if call[0] == "PATCH"]


def _environ(limit_usd: str = "20") -> Dict[str, str]:
    return {
        "AI_LIMIT_ACCOUNT_ID": ACCOUNT,
        "AI_LIMIT_USD": limit_usd,
        "AI_LIMIT_PRICES": json.dumps(PRICES),
        "AZURE_CLIENT_ID": "22222222-2222-2222-2222-222222222222",
        "IDENTITY_ENDPOINT": "http://localhost:42356/msi/token",
        "IDENTITY_HEADER": "test-header",
    }


def test_metrics_url_when_called_then_asks_for_today_since_midnight_utc_by_deployment():
    url = limit.metrics_url(ACCOUNT, NOW)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)

    assert url.startswith(
        f"https://management.azure.com{ACCOUNT}/providers/microsoft.insights/metrics?"
    )
    assert query["timespan"] == ["2026-12-05T00:00:00Z/2026-12-05T15:30:00Z"]
    assert query["metricnames"] == ["InputTokens,OutputTokens,ModelRequests"]
    assert query["aggregation"] == ["Total"]
    assert query["$filter"] == ["ModelDeploymentName eq '*'"]


def test_parse_usage_when_series_span_hours_then_adds_them_up_per_deployment():
    answer = _metrics(
        InputTokens=[
            _series("gpt-4.1-mini", [1000, None, 500]),
            _series("text-embedding-3-small", [9000]),
        ],
        OutputTokens=[_series("gpt-4.1-mini", [200, 100])],
        ModelRequests=[_series("Cohere-rerank-v4.0-fast", [3, 4])],
    )

    usage = limit.parse_usage(answer)

    assert usage["gpt-4.1-mini"] == limit.Usage(
        input_tokens=1500, output_tokens=300, requests=0
    )
    assert usage["text-embedding-3-small"].input_tokens == 9000
    assert usage["Cohere-rerank-v4.0-fast"].requests == 7


def test_parse_usage_when_a_series_has_no_deployment_then_raises():
    answer = {
        "value": [
            {
                "name": {"value": "InputTokens"},
                "timeseries": [{"metadatavalues": [], "data": []}],
            }
        ]
    }

    with pytest.raises(ValueError, match="ModelDeploymentName"):
        limit.parse_usage(answer)


def test_day_cost_when_models_are_used_then_prices_tokens_and_requests():
    usage = {
        "gpt-4.1-mini": limit.Usage(input_tokens=2_000_000, output_tokens=1_000_000),
        "text-embedding-3-small": limit.Usage(input_tokens=10_000_000),
        "Cohere-rerank-v4.0-fast": limit.Usage(requests=500),
    }

    cost = limit.day_cost(usage, PRICES)

    assert cost.by_model["gpt-4.1-mini"] == pytest.approx(0.8 + 1.6)
    assert cost.by_model["text-embedding-3-small"] == pytest.approx(0.2)
    assert cost.by_model["Cohere-rerank-v4.0-fast"] == pytest.approx(1.0)
    assert cost.total == pytest.approx(3.6)


def test_day_cost_when_azure_reports_the_name_in_lower_case_then_prices_it():
    # Azure Monitor reported the deployment Cohere-rerank-v4.0-fast as
    # cohere-rerank-v4.0-fast in a real deployment.
    answer = _metrics(ModelRequests=[_series("cohere-rerank-v4.0-fast", [400, 100])])

    cost = limit.day_cost(limit.parse_usage(answer), PRICES)

    assert cost.by_model == {"Cohere-rerank-v4.0-fast": pytest.approx(1.0)}


def test_day_cost_when_two_prices_differ_only_in_case_then_raises():
    prices = {**PRICES, "cohere-rerank-v4.0-fast": PRICES["Cohere-rerank-v4.0-fast"]}

    with pytest.raises(ValueError, match="apart from case"):
        limit.day_cost({}, prices)


def test_day_cost_when_an_unpriced_model_was_used_then_raises():
    usage = {"gpt-5": limit.Usage(input_tokens=10)}

    with pytest.raises(ValueError, match="no price"):
        limit.day_cost(usage, PRICES)


def test_day_cost_when_an_unpriced_model_has_no_use_then_ignores_it():
    cost = limit.day_cost({"gpt-5": limit.Usage()}, PRICES)

    assert cost.total == 0


def test_run_when_under_the_limit_then_leaves_the_key_on(capsys):
    azure = FakeAzure(_metrics(InputTokens=[_series("gpt-4.1-mini", [1_000_000])]))

    assert limit.run(_environ(), NOW, azure) == 0

    assert azure.patches == []
    assert (
        "AI daily limit checked: $0.4000 of $20.00 today (gpt-4.1-mini $0.4000)."
        in capsys.readouterr().out
    )


def test_run_when_the_limit_is_reached_then_switches_the_key_off(capsys):
    azure = FakeAzure(
        _metrics(
            InputTokens=[_series("gpt-4.1-mini", [30_000_000])],
            OutputTokens=[_series("gpt-4.1-mini", [5_000_000])],
        )
    )

    assert limit.run(_environ(), NOW, azure) == 0

    [(method, url, headers, body)] = azure.patches
    assert url == f"https://management.azure.com{ACCOUNT}?api-version=2024-10-01"
    assert body == {"properties": {"disableLocalAuth": True}}
    assert headers["Authorization"] == "Bearer test-token"
    assert "AI daily limit reached: $20.0000 of $20.00." in capsys.readouterr().out


def test_run_when_the_key_is_already_off_then_does_not_change_it_again(capsys):
    azure = FakeAzure(
        _metrics(OutputTokens=[_series("gpt-4.1-mini", [20_000_000])]), key_on=False
    )

    assert limit.run(_environ(), NOW, azure) == 0

    assert azure.patches == []
    assert "already switched off" in capsys.readouterr().out


def test_run_when_signing_in_then_uses_the_jobs_own_identity():
    azure = FakeAzure(_metrics())

    limit.run(_environ(), NOW, azure)

    method, url, headers, _ = azure.calls[0]
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    assert method == "GET"
    assert query["client_id"] == ["22222222-2222-2222-2222-222222222222"]
    assert query["resource"] == ["https://management.azure.com/"]
    assert headers == {"X-IDENTITY-HEADER": "test-header"}


@pytest.mark.parametrize(
    "url",
    ["http://management.azure.com/x", "file:///etc/passwd", "ftp://example.org/x"],
)
def test_http_json_when_the_address_is_not_https_or_local_then_refuses(url):
    with pytest.raises(ValueError, match="Refusing"):
        limit.http_json("GET", url, {}, None)
