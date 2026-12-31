"""Switch off the AI models' key when the day's model use reaches a limit.

Runs as the deployment's ai-limit Container Apps job (spending.tf), every few
minutes. It reads the day's input tokens, output tokens and requests for each
model deployment from Azure Monitor, prices them with the prices Terraform
passes in, and when the cost since 00:00 UTC reaches AI_LIMIT_USD, switches
off the AI models' key (disableLocalAuth). Every caller of the key stops: the
site's AI features, the pipeline and anyone else holding it.

It never switches the key back on: deploy/azure/scripts/start.sh does that.

Standard library only, so it runs in any image with Python. It signs in with
the job's managed identity.

Settings:
    AI_LIMIT_ACCOUNT_ID  the AI models' resource ID
    AI_LIMIT_USD         the daily limit in US dollars
    AI_LIMIT_PRICES      JSON: {deployment: {input_per_million,
                         output_per_million, per_thousand_requests}}
    AZURE_CLIENT_ID      the job identity's client ID
    IDENTITY_ENDPOINT, IDENTITY_HEADER   set by Container Apps
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Dict, Optional

MANAGEMENT = "https://management.azure.com"
METRICS_API = "2023-10-01"
ACCOUNT_API = "2024-10-01"
METRICS = ("InputTokens", "OutputTokens", "ModelRequests")

# (method, url, headers, body) -> parsed JSON response
Requester = Callable[[str, str, Dict[str, str], Optional[dict]], dict]


@dataclass
class Usage:
    """One model deployment's use so far today."""

    input_tokens: float = 0.0
    output_tokens: float = 0.0
    requests: float = 0.0


@dataclass
class DayCost:
    """The day's cost, in total and by model deployment."""

    total: float
    by_model: Dict[str, float] = field(default_factory=dict)


def http_json(
    method: str, url: str, headers: Dict[str, str], body: Optional[dict]
) -> dict:
    """Send a request and return its JSON answer; an HTTP error raises.

    Only HTTPS is used, except for the managed identity endpoint, which
    Container Apps serves over plain HTTP on the container's own host.
    """
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    connection: http.client.HTTPConnection
    if parts.scheme == "https":
        connection = http.client.HTTPSConnection(host, parts.port, timeout=60)
    elif parts.scheme == "http" and host in ("localhost", "127.0.0.1"):
        connection = http.client.HTTPConnection(host, parts.port, timeout=60)
    else:
        raise ValueError(f"Refusing to send a request to {parts.scheme}://{host}.")
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    data = None if body is None else json.dumps(body).encode()
    try:
        connection.request(method, path, body=data, headers=headers)
        response = connection.getresponse()
        text = response.read().decode()
    finally:
        connection.close()
    if response.status >= 400:
        raise RuntimeError(
            f"{method} {parts.path} answered {response.status}: {text[:500]}"
        )
    return json.loads(text) if text else {}


def managed_identity_token(environ: Dict[str, str], send: Requester) -> str:
    """An Azure management token for the job's user-assigned identity."""
    query = urllib.parse.urlencode(
        {
            "resource": MANAGEMENT + "/",
            "api-version": "2019-08-01",
            "client_id": environ["AZURE_CLIENT_ID"],
        }
    )
    answer = send(
        "GET",
        f"{environ['IDENTITY_ENDPOINT']}?{query}",
        {"X-IDENTITY-HEADER": environ["IDENTITY_HEADER"]},
        None,
    )
    return str(answer["access_token"])


def day_start(now: datetime) -> datetime:
    """00:00 UTC on the day of ``now``."""
    return now.astimezone(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )


def metrics_url(account_id: str, now: datetime) -> str:
    """The Azure Monitor query for today's use, by model deployment."""
    start = day_start(now).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    query = urllib.parse.urlencode(
        {
            "api-version": METRICS_API,
            "metricnames": ",".join(METRICS),
            "timespan": f"{start}/{end}",
            "interval": "PT1H",
            "aggregation": "Total",
            "$filter": "ModelDeploymentName eq '*'",
        }
    )
    return f"{MANAGEMENT}{account_id}/providers/microsoft.insights/metrics?{query}"


def _deployment_name(series: dict) -> str:
    for item in series.get("metadatavalues", []):
        if item["name"]["value"].lower() == "modeldeploymentname":
            return str(item["value"])
    raise ValueError("A metric series has no ModelDeploymentName.")


def parse_usage(answer: dict) -> Dict[str, Usage]:
    """Add up the metric answer into each deployment's use."""
    attribute = {
        "InputTokens": "input_tokens",
        "OutputTokens": "output_tokens",
        "ModelRequests": "requests",
    }
    usage: Dict[str, Usage] = {}
    for metric in answer.get("value", []):
        name = attribute[metric["name"]["value"]]
        for series in metric.get("timeseries", []):
            deployment = _deployment_name(series)
            total = sum(point.get("total") or 0.0 for point in series.get("data", []))
            entry = usage.setdefault(deployment, Usage())
            setattr(entry, name, getattr(entry, name) + total)
    return usage


def day_cost(usage: Dict[str, Usage], prices: Dict[str, Dict[str, float]]) -> DayCost:
    """Price each deployment's use. A deployment with use but no price is an
    error: the limit can't be enforced on what it can't price.

    Azure Monitor reports deployment names in lower case (a deployment named
    Cohere-rerank-v4.0-fast is reported as cohere-rerank-v4.0-fast), and
    Azure treats deployment names without regard to case, so names are
    matched that way."""
    named = {name.lower(): name for name in prices}
    if len(named) != len(prices):
        raise ValueError("Two model deployments have the same name apart from case.")
    by_model: Dict[str, float] = {}
    for deployment, use in usage.items():
        name = named.get(deployment.lower())
        if name is None:
            if use.input_tokens or use.output_tokens or use.requests:
                raise ValueError(
                    f"Model deployment {deployment!r} has use today but no price. "
                    "Add it to model_deployments with its prices."
                )
            continue
        price = prices[name]
        by_model[name] = by_model.get(name, 0.0) + (
            use.input_tokens * price["input_per_million"] / 1_000_000
            + use.output_tokens * price["output_per_million"] / 1_000_000
            + use.requests * price["per_thousand_requests"] / 1_000
        )
    return DayCost(total=sum(by_model.values()), by_model=by_model)


def key_is_on(account: dict) -> bool:
    """Whether the AI models' key is accepted."""
    return not account.get("properties", {}).get("disableLocalAuth", False)


def run(environ: Dict[str, str], now: datetime, send: Requester) -> int:
    """Check today's cost and switch the key off at the limit."""
    limit = float(environ["AI_LIMIT_USD"])
    prices = json.loads(environ["AI_LIMIT_PRICES"])
    account_id = environ["AI_LIMIT_ACCOUNT_ID"]

    token = managed_identity_token(environ, send)
    headers = {"Authorization": f"Bearer {token}"}
    usage = parse_usage(send("GET", metrics_url(account_id, now), headers, None))
    cost = day_cost(usage, prices)
    detail = ", ".join(
        f"{name} ${value:.4f}" for name, value in sorted(cost.by_model.items())
    )
    print(
        f"AI daily limit checked: ${cost.total:.4f} of ${limit:.2f} today ({detail or 'no use'})."
    )

    if cost.total < limit:
        return 0

    account_url = f"{MANAGEMENT}{account_id}?api-version={ACCOUNT_API}"
    if not key_is_on(send("GET", account_url, headers, None)):
        print("AI daily limit reached; the AI models' key was already switched off.")
        return 0
    send(
        "PATCH",
        account_url,
        {**headers, "Content-Type": "application/json"},
        {"properties": {"disableLocalAuth": True}},
    )
    print(
        f"AI daily limit reached: ${cost.total:.4f} of ${limit:.2f}. "
        "The AI models' key is switched off; scripts/start.sh switches it on again."
    )
    return 0


if __name__ == "__main__":
    sys.exit(run(dict(os.environ), datetime.now(timezone.utc), http_json))
