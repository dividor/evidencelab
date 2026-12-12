"""Check that each part of the deployment answers, and log the result.

Runs as the deployment's health-check Container Apps job (alerts.tf), every
few minutes, inside the deployment's network. It asks each part named in
HEALTH_CHECKS for its health page and writes one line to the job's log:

    Evidence Lab health check passed: api, mcp, ui, qdrant
    Evidence Lab health check failed: qdrant (connection refused); passed: api, mcp, ui

Two Azure Monitor alerts read those lines: one emails when a check fails, the
other when no check has been logged for a while (the job itself is broken).

Standard library only, so it runs in any image with Python.

With sleep_after_idle_minutes (sleep.tf), it first reads the site's sleep
state (azure_rest.py). While the site is asleep, waking, or stopped on purpose
by the budget or scripts/stop.sh, it checks nothing and logs

    Evidence Lab health check skipped: the site is asleep

which still shows the job is running, but is no failure.

Settings:
    HEALTH_CHECKS     JSON list of {"name", "url"}, and optionally
                      "key_setting": the setting holding a key to send in
                      the api-key header (Qdrant's)
    HEALTH_TIMEOUT    seconds to wait for each answer (default 10)
    HEALTH_SLEEP_GROUP_ID  with sleep on, the resource group whose tag holds
                      the sleep state; AZURE_CLIENT_ID, IDENTITY_ENDPOINT and
                      IDENTITY_HEADER then sign in to read it
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import urllib.parse
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from azure_rest import (
    ASLEEP,
    WAKING,
    Requester,
    http_json,
    managed_identity_token,
    read_sleep_state,
)

PASSED = "Evidence Lab health check passed"
FAILED = "Evidence Lab health check failed"
SKIPPED = "Evidence Lab health check skipped"
# States in which the site is down on purpose.
RESTING = {ASLEEP: "asleep", WAKING: "waking up", "stopped": "stopped on purpose"}

# (url, headers, timeout) -> HTTP status; raises OSError when there is no answer
Getter = Callable[[str, Dict[str, str], float], int]


@dataclass
class Check:
    """One part of the deployment and the page that shows it is working."""

    name: str
    url: str
    key_setting: Optional[str] = None


def parse_checks(text: str) -> List[Check]:
    """The checks from HEALTH_CHECKS, refusing a malformed list."""
    raw = json.loads(text)
    if not isinstance(raw, list) or not raw:
        raise ValueError("HEALTH_CHECKS must be a non-empty JSON list")
    checks = []
    for item in raw:
        if not isinstance(item, dict) or not item.get("name") or not item.get("url"):
            raise ValueError(f"each health check needs a name and a url: {item!r}")
        if urllib.parse.urlsplit(item["url"]).scheme not in ("http", "https"):
            raise ValueError(f"health check {item['name']} needs an http or https url")
        checks.append(Check(item["name"], item["url"], item.get("key_setting")))
    return checks


def http_get(url: str, headers: Dict[str, str], timeout: float) -> int:
    """GET url and return its HTTP status, error statuses included."""
    parts = urllib.parse.urlsplit(url)
    connection_class = (
        http.client.HTTPSConnection
        if parts.scheme == "https"
        else http.client.HTTPConnection
    )
    connection = connection_class(parts.netloc, timeout=timeout)
    try:
        connection.request("GET", parts.path or "/", headers=headers)
        return int(connection.getresponse().status)
    finally:
        connection.close()


def check_one(
    check: Check, environ: Dict[str, str], get: Getter, timeout: float
) -> Optional[str]:
    """None when the part answers 200, otherwise why it failed."""
    headers: Dict[str, str] = {}
    if check.key_setting:
        key = environ.get(check.key_setting, "")
        if not key:
            return f"setting {check.key_setting} is empty"
        headers["api-key"] = key
    try:
        status = get(check.url, headers, timeout)
    except (OSError, http.client.HTTPException) as error:
        return str(error) or type(error).__name__
    if status != 200:
        return f"HTTP {status}"
    return None


def summary(failures: Dict[str, str], passed: List[str]) -> str:
    """The one log line the alerts look for."""
    if not failures:
        return f"{PASSED}: {', '.join(passed)}"
    failed = "; ".join(f"{name} ({why})" for name, why in failures.items())
    line = f"{FAILED}: {failed}"
    if passed:
        line += f"; passed: {', '.join(passed)}"
    return line


def resting(environ: Dict[str, str], send: Requester) -> Optional[str]:
    """Why the site is down on purpose, or None when it should be up."""
    group_id = environ.get("HEALTH_SLEEP_GROUP_ID", "")
    if not group_id:
        return None
    token = managed_identity_token(environ, send)
    state = read_sleep_state(group_id, {"Authorization": f"Bearer {token}"}, send)
    return RESTING.get(state.kind)


def run(environ: Dict[str, str], get: Getter, send: Requester = http_json) -> int:
    """Check every part, print the summary, and return the exit code."""
    checks = parse_checks(environ["HEALTH_CHECKS"])
    why_resting = resting(environ, send)
    if why_resting:
        print(f"{SKIPPED}: the site is {why_resting}", flush=True)
        return 0
    timeout = float(environ.get("HEALTH_TIMEOUT", "10"))
    failures: Dict[str, str] = {}
    passed: List[str] = []
    for check in checks:
        why = check_one(check, environ, get, timeout)
        if why is None:
            passed.append(check.name)
        else:
            failures[check.name] = why
    print(summary(failures, passed), flush=True)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run(dict(os.environ), http_get))
