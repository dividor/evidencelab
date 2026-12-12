"""Calls to Azure's management API for the deployment's small jobs.

Used by sleep.py and health_check.py, which run as Container Apps jobs with
their script and this file written to /tmp. Standard library only, so they run
in any image with Python. Each job signs in with its own managed identity.

The site's sleep state lives in one tag on the resource group, SLEEP_TAG:

    asleep <time>   the sleep job stopped the site because nobody used it
    waking <time>   a visitor woke it; it is starting
    awake           running (scripts/start.sh, or the sleep job once woken)
    stopped         the stop Logic App stopped it (the budget, or stop.sh)

Only "asleep" lets a visitor wake the site, so a visit never undoes a
spending stop. <time> is when that state began, in UTC.
"""

from __future__ import annotations

import http.client
import json
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Dict, Optional

MANAGEMENT = "https://management.azure.com"
TAGS_API = "2021-04-01"
SLEEP_TAG = "evidencelab-sleep"
ASLEEP = "asleep"
WAKING = "waking"
AWAKE = "awake"
TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

# (method, url, headers, body) -> parsed JSON response
Requester = Callable[[str, str, Dict[str, str], Optional[dict]], dict]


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


@dataclass(frozen=True)
class SleepState:
    """The site's sleep state, from the resource group's tag."""

    kind: str
    since: Optional[datetime] = None


def parse_sleep_state(value: Optional[str]) -> SleepState:
    """Read the tag's value. No tag means the site was never put to sleep.

    A value this code did not write is refused: guessing could wake a site
    a spending stop meant to keep stopped."""
    if value is None or value == "":
        return SleepState(AWAKE)
    kind, _, since = value.partition(" ")
    if kind in (AWAKE, "stopped") and not since:
        return SleepState(kind)
    if kind in (ASLEEP, WAKING) and since:
        moment = datetime.strptime(since, TIME_FORMAT).replace(tzinfo=timezone.utc)
        return SleepState(kind, moment)
    raise ValueError(f"The {SLEEP_TAG} tag holds {value!r}, which is not a state.")


def sleep_state_value(kind: str, since: Optional[datetime] = None) -> str:
    """The tag's value for a state."""
    if since is None:
        return kind
    return f"{kind} {since.astimezone(timezone.utc).strftime(TIME_FORMAT)}"


def tags_url(group_id: str) -> str:
    """The resource group's tags, in Azure's tags API."""
    path = f"{group_id}/providers/Microsoft.Resources/tags/default"
    return f"{MANAGEMENT}{path}?api-version={TAGS_API}"


def read_sleep_state(
    group_id: str, headers: Dict[str, str], send: Requester
) -> SleepState:
    """The site's sleep state now."""
    answer = send("GET", tags_url(group_id), headers, None)
    tags = answer.get("properties", {}).get("tags") or {}
    return parse_sleep_state(tags.get(SLEEP_TAG))


def write_sleep_state(
    group_id: str, value: str, headers: Dict[str, str], send: Requester
) -> None:
    """Set the tag, keeping the resource group's other tags."""
    send(
        "PATCH",
        tags_url(group_id),
        {**headers, "Content-Type": "application/json"},
        {"operation": "Merge", "properties": {"tags": {SLEEP_TAG: value}}},
    )
