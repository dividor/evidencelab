"""Put the site to sleep when nobody uses it, and keep it asleep.

Runs as the deployment's sleep Container Apps job (sleep.tf) every few
minutes, when sleep_after_idle_minutes is set. What it does depends on the
site's sleep state, the resource group tag described in azure_rest.py:

- awake: if nobody has used the site through the door for
  SLEEP_AFTER_MINUTES, no job (the pipeline, a migration) is running, and the
  api has been up at least that long, it marks the site asleep and stops the
  apps, the Qdrant machine and Postgres. The AI models' key is left alone,
  so the AI daily limit's stop is never undone by waking.
- asleep: it stops again anything that has started. Azure starts a stopped
  Postgres by itself after 7 days.
- waking: once the api answers its health page, it marks the site awake.
  If it has not answered within SLEEP_WAKE_TIMEOUT_MINUTES, it marks the
  site awake anyway, so the health check checks it again and its alerts
  email.
- stopped: the budget or scripts/stop.sh stopped the site; it does nothing.

Every run prints one line starting "Evidence Lab sleep".

Settings:
    SLEEP_GROUP_ID         the resource group's ID
    SLEEP_AFTER_MINUTES    minutes without use before the site sleeps
    SLEEP_WAKE_TIMEOUT_MINUTES   how long waking may take
    SLEEP_DOOR_ID          the door app's ID: its requests are the site's use
    SLEEP_API_ID           the api app's ID
    SLEEP_API_HEALTH_URL   the api's health page, inside the network
    SLEEP_APP_IDS          JSON list of the app IDs to stop
    SLEEP_JOB_IDS          JSON list of the job IDs that keep the site awake
                           while they run
    SLEEP_POSTGRES_ID      the Postgres server's ID
    SLEEP_QDRANT_VM_ID     the Qdrant machine's ID, or empty
    AZURE_CLIENT_ID        the job identity's client ID
    IDENTITY_ENDPOINT, IDENTITY_HEADER   set by Container Apps
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import urllib.parse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Dict, List, Optional

from azure_rest import (
    ASLEEP,
    AWAKE,
    MANAGEMENT,
    WAKING,
    Requester,
    SleepState,
    http_json,
    managed_identity_token,
    read_sleep_state,
    sleep_state_value,
    write_sleep_state,
)

APPS_API = "2025-01-01"
POSTGRES_API = "2024-08-01"
VM_API = "2024-07-01"
METRICS_API = "2023-10-01"
PREFIX = "Evidence Lab sleep"
RUNNING_EXECUTIONS = ("Running", "Processing")

# url -> HTTP status; raises OSError when there is no answer
Getter = Callable[[str], int]


@dataclass
class Settings:
    """What the job is told, from its environment."""

    group_id: str
    after: timedelta
    wake_timeout: timedelta
    door_id: str
    api_id: str
    api_health_url: str
    app_ids: List[str]
    job_ids: List[str]
    postgres_id: str
    qdrant_vm_id: str

    @classmethod
    def from_environ(cls, environ: Dict[str, str]) -> "Settings":
        return cls(
            group_id=environ["SLEEP_GROUP_ID"],
            after=timedelta(minutes=int(environ["SLEEP_AFTER_MINUTES"])),
            wake_timeout=timedelta(minutes=int(environ["SLEEP_WAKE_TIMEOUT_MINUTES"])),
            door_id=environ["SLEEP_DOOR_ID"],
            api_id=environ["SLEEP_API_ID"],
            api_health_url=environ["SLEEP_API_HEALTH_URL"],
            app_ids=list(json.loads(environ["SLEEP_APP_IDS"])),
            job_ids=list(json.loads(environ["SLEEP_JOB_IDS"])),
            postgres_id=environ["SLEEP_POSTGRES_ID"],
            qdrant_vm_id=environ.get("SLEEP_QDRANT_VM_ID", ""),
        )


class Azure:
    """The few management API calls the job makes, with its token."""

    def __init__(self, send: Requester, token: str) -> None:
        self.send = send
        self.headers = {"Authorization": f"Bearer {token}"}

    def get(self, path: str, api: str) -> dict:
        separator = "&" if "?" in path else "?"
        return self.send(
            "GET", f"{MANAGEMENT}{path}{separator}api-version={api}", self.headers, None
        )

    def post(self, path: str, api: str) -> None:
        self.send("POST", f"{MANAGEMENT}{path}?api-version={api}", self.headers, None)


def http_status(url: str) -> int:
    """GET url inside the network and return its HTTP status."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "http":
        raise ValueError(
            f"The api's health page must be plain http inside the network: {url}"
        )
    connection = http.client.HTTPConnection(parts.netloc, timeout=10)
    try:
        connection.request("GET", parts.path or "/")
        return int(connection.getresponse().status)
    finally:
        connection.close()


def api_answers(url: str, get: Getter) -> bool:
    """Whether the api answers its health page."""
    try:
        return get(url) == 200
    except (OSError, http.client.HTTPException):
        return False


def door_requests(azure: Azure, door_id: str, since: datetime, now: datetime) -> float:
    """How many requests reached the site through the door since ``since``."""
    query = urllib.parse.urlencode(
        {
            "metricnames": "Requests",
            "timespan": f"{since:%Y-%m-%dT%H:%M:%SZ}/{now:%Y-%m-%dT%H:%M:%SZ}",
            "interval": "PT1M",
            "aggregation": "Total",
        }
    )
    answer = azure.get(
        f"{door_id}/providers/microsoft.insights/metrics?{query}", METRICS_API
    )
    return sum(
        point.get("total") or 0.0
        for metric in answer.get("value", [])
        for series in metric.get("timeseries", [])
        for point in series.get("data", [])
    )


def running_jobs(azure: Azure, job_ids: List[str]) -> List[str]:
    """The names of the jobs with an execution still running."""
    names = []
    for job_id in job_ids:
        executions = azure.get(f"{job_id}/executions", APPS_API).get("value", [])
        if any(
            e.get("properties", {}).get("status") in RUNNING_EXECUTIONS
            for e in executions
        ):
            names.append(job_id.rsplit("/", 1)[-1])
    return names


def api_up_since(azure: Azure, api_id: str) -> Optional[datetime]:
    """When the api's oldest running copy started, or None if it isn't running."""
    app = azure.get(api_id, APPS_API).get("properties", {})
    if app.get("runningStatus") != "Running":
        return None
    revision = app.get("latestRevisionName")
    replicas = azure.get(f"{api_id}/revisions/{revision}/replicas", APPS_API).get(
        "value", []
    )
    started = [
        datetime.fromisoformat(r["properties"]["createdTime"].replace("Z", "+00:00"))
        for r in replicas
        if r.get("properties", {}).get("createdTime")
    ]
    return min(started) if started else None


def stop_everything(azure: Azure, settings: Settings) -> List[str]:
    """Stop what is still running; return what was asked to stop."""
    stopped = []
    for app_id in settings.app_ids:
        if (
            azure.get(app_id, APPS_API).get("properties", {}).get("runningStatus")
            != "Stopped"
        ):
            azure.post(f"{app_id}/stop", APPS_API)
            stopped.append(app_id.rsplit("/", 1)[-1])
    if settings.qdrant_vm_id:
        statuses = azure.get(f"{settings.qdrant_vm_id}/instanceView", VM_API).get(
            "statuses", []
        )
        power = [
            s["code"] for s in statuses if s.get("code", "").startswith("PowerState/")
        ]
        if not set(power) & {"PowerState/deallocated", "PowerState/deallocating"}:
            azure.post(f"{settings.qdrant_vm_id}/deallocate", VM_API)
            stopped.append("qdrant")
    # Postgres can only be stopped once it is Ready; one that Azure is still
    # starting is stopped on a later run.
    if (
        azure.get(settings.postgres_id, POSTGRES_API).get("properties", {}).get("state")
        == "Ready"
    ):
        azure.post(f"{settings.postgres_id}/stop", POSTGRES_API)
        stopped.append("postgres")
    return stopped


def check_awake(azure: Azure, settings: Settings, now: datetime) -> str:
    """Put an awake site to sleep if nobody has used it."""
    up_since = api_up_since(azure, settings.api_id)
    if up_since is None:
        return f"{PREFIX}: the api is not running, and nothing put it to sleep; nothing to do."
    if now - up_since < settings.after:
        return (
            f"{PREFIX}: awake; the api started at {up_since:%H:%M} UTC,"
            f" less than {_minutes(settings.after)} ago."
        )
    jobs = running_jobs(azure, settings.job_ids)
    if jobs:
        return f"{PREFIX}: awake; staying awake while {', '.join(jobs)} runs."
    requests = door_requests(azure, settings.door_id, now - settings.after, now)
    if requests:
        return f"{PREFIX}: awake; {requests:.0f} requests in the last {_minutes(settings.after)}."
    write_sleep_state(
        settings.group_id, sleep_state_value(ASLEEP, now), azure.headers, azure.send
    )
    stopped = stop_everything(azure, settings)
    return (
        f"{PREFIX}: nobody used the site for {_minutes(settings.after)}; going to sleep. "
        f"Stopping: {', '.join(stopped) or 'nothing was running'}."
    )


def check_asleep(azure: Azure, settings: Settings, state: SleepState) -> str:
    """Keep a sleeping site stopped."""
    stopped = stop_everything(azure, settings)
    if stopped:
        return (
            f"{PREFIX}: asleep since {state.since:%Y-%m-%d %H:%M} UTC;"
            f" stopped again: {', '.join(stopped)}."
        )
    return f"{PREFIX}: asleep since {state.since:%Y-%m-%d %H:%M} UTC."


def check_waking(
    azure: Azure, settings: Settings, state: SleepState, now: datetime, get: Getter
) -> str:
    """Mark a waking site awake once it answers, or once it has taken too long."""
    since = state.since
    if since is None:
        raise ValueError(
            "A waking state always has a time; parse_sleep_state makes sure."
        )
    if api_answers(settings.api_health_url, get):
        write_sleep_state(settings.group_id, AWAKE, azure.headers, azure.send)
        return f"{PREFIX}: awake again; woken at {since:%H:%M} UTC."
    if now - since >= settings.wake_timeout:
        write_sleep_state(settings.group_id, AWAKE, azure.headers, azure.send)
        return (
            f"{PREFIX}: the site did not wake within {_minutes(settings.wake_timeout)} "
            f"of a visit at {since:%H:%M} UTC. Marked awake, so the health check reports it."
        )
    return f"{PREFIX}: waking since {since:%H:%M} UTC."


def _minutes(span: timedelta) -> str:
    return f"{int(span.total_seconds() // 60)} minutes"


def run(environ: Dict[str, str], now: datetime, send: Requester, get: Getter) -> int:
    """Check the site once and print what was done."""
    settings = Settings.from_environ(environ)
    azure = Azure(send, managed_identity_token(environ, send))
    state = read_sleep_state(settings.group_id, azure.headers, send)
    if state.kind == ASLEEP:
        line = check_asleep(azure, settings, state)
    elif state.kind == WAKING:
        line = check_waking(azure, settings, state, now, get)
    elif state.kind == AWAKE:
        line = check_awake(azure, settings, now)
    else:
        line = f"{PREFIX}: stopped by the budget or scripts/stop.sh; scripts/start.sh starts it."
    print(line, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(run(dict(os.environ), datetime.now(timezone.utc), http_json, http_status))
