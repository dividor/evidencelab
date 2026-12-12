"""Tests for the Azure deployment's sleep job and its sleep state.

The job runs in Azure Container Apps from deploy/azure/sleep.py with
deploy/azure/azure_rest.py beside it. Neither is a package, so both are
loaded from their files here. Azure is never called: a fake answers every
request and records what the job asked for.
"""

import importlib.util
import json
import sys
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pytest

pytestmark = pytest.mark.unit

_DIR = Path(__file__).resolve().parents[2] / "deploy" / "azure"


def _load(name: str):
    """Load deploy/azure/<name>.py, registered first as importlib's recipe
    does, so sleep's import of azure_rest finds it."""
    spec = importlib.util.spec_from_file_location(name, _DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


azure_rest = _load("azure_rest")
sleep = _load("sleep")

SUB = "/subscriptions/00000000-0000-0000-0000-000000000000"
GROUP = f"{SUB}/resourceGroups/evidencelab"
APPS = f"{GROUP}/providers/Microsoft.App/containerApps"
API = f"{APPS}/api"
UI = f"{APPS}/ui"
DOOR = f"{APPS}/evidencelab"
PIPELINE = f"{GROUP}/providers/Microsoft.App/jobs/pipeline"
POSTGRES = (
    f"{GROUP}/providers/Microsoft.DBforPostgreSQL/flexibleServers/evidencelab-abc123"
)
QDRANT = f"{GROUP}/providers/Microsoft.Compute/virtualMachines/evidencelab-qdrant"
IDENTITY = "http://localhost:42356/msi/token"
HEALTH = "http://api.k8se-apps.svc.cluster.local:8000/health"
NOW = datetime(2026, 12, 12, 6, 0, tzinfo=timezone.utc)


class FakeAzure:
    """Azure's answers for one deployment, and every request the job made."""

    def __init__(
        self,
        sleep_tag: Optional[str] = None,
        api_status: str = "Running",
        api_started: datetime = NOW - timedelta(hours=3),
        requests: float = 0.0,
        executions: Optional[List[str]] = None,
        postgres: str = "Ready",
        qdrant_power: str = "PowerState/running",
    ):
        self.tags = {} if sleep_tag is None else {azure_rest.SLEEP_TAG: sleep_tag}
        self.apps = {API: api_status, UI: api_status}
        self.api_started = api_started
        self.requests = requests
        self.executions = executions or []
        self.postgres = postgres
        self.qdrant_power = qdrant_power
        self.calls: List[Tuple[str, str, Optional[dict]]] = []

    def __call__(
        self, method: str, url: str, headers: Dict[str, str], body: Optional[dict]
    ) -> dict:
        self.calls.append((method, url, body))
        if url.startswith(IDENTITY):
            return {"access_token": "token"}
        assert headers["Authorization"] == "Bearer token"
        parts = urllib.parse.urlsplit(url)
        path = parts.path
        if path.endswith("/providers/Microsoft.Resources/tags/default"):
            if method == "PATCH":
                assert body is not None and body["operation"] == "Merge"
                self.tags.update(body["properties"]["tags"])
                return {}
            return {"properties": {"tags": dict(self.tags)}}
        if method == "POST":
            return {}
        if path.endswith("/providers/microsoft.insights/metrics"):
            assert path.startswith(DOOR)
            return {
                "value": [{"timeseries": [{"data": [{"total": self.requests}, {}]}]}]
            }
        if path.endswith("/replicas"):
            return {
                "value": [
                    {
                        "properties": {
                            "createdTime": self.api_started.strftime(
                                "%Y-%m-%dT%H:%M:%S+00:00"
                            )
                        }
                    }
                ]
            }
        if path.endswith("/executions"):
            return {
                "value": [
                    {"properties": {"status": status}} for status in self.executions
                ]
            }
        if path.endswith("/instanceView"):
            return {
                "statuses": [
                    {"code": "ProvisioningState/succeeded"},
                    {"code": self.qdrant_power},
                ]
            }
        if path == POSTGRES:
            return {"properties": {"state": self.postgres}}
        if path in self.apps:
            return {
                "properties": {
                    "runningStatus": self.apps[path],
                    "latestRevisionName": "api--rev1",
                }
            }
        raise AssertionError(f"unexpected request {method} {url}")

    def posts(self) -> List[str]:
        return [
            urllib.parse.urlsplit(url).path
            for method, url, _ in self.calls
            if method == "POST"
        ]


def _environ(**extra: str) -> Dict[str, str]:
    return {
        "SLEEP_GROUP_ID": GROUP,
        "SLEEP_AFTER_MINUTES": "60",
        "SLEEP_WAKE_TIMEOUT_MINUTES": "30",
        "SLEEP_DOOR_ID": DOOR,
        "SLEEP_API_ID": API,
        "SLEEP_API_HEALTH_URL": HEALTH,
        "SLEEP_APP_IDS": json.dumps([API, UI]),
        "SLEEP_JOB_IDS": json.dumps([PIPELINE]),
        "SLEEP_POSTGRES_ID": POSTGRES,
        "SLEEP_QDRANT_VM_ID": QDRANT,
        "AZURE_CLIENT_ID": "client",
        "IDENTITY_ENDPOINT": IDENTITY,
        "IDENTITY_HEADER": "header",
        **extra,
    }


def _no_api(url: str) -> int:
    raise ConnectionRefusedError("connection refused")


def _api_up(url: str) -> int:
    assert url == HEALTH
    return 200


def _run(azure: FakeAzure, get=_no_api, **extra: str) -> None:
    assert sleep.run(_environ(**extra), NOW, azure, get) == 0


def test_run_when_nobody_used_the_site_marks_it_asleep_and_stops_it(capsys):
    azure = FakeAzure(requests=0)

    _run(azure)

    assert azure.tags[azure_rest.SLEEP_TAG] == "asleep 2026-12-12T06:00:00Z"
    assert azure.posts() == [
        f"{API}/stop",
        f"{UI}/stop",
        f"{QDRANT}/deallocate",
        f"{POSTGRES}/stop",
    ]
    assert (
        "nobody used the site for 60 minutes; going to sleep" in capsys.readouterr().out
    )


def test_run_marks_the_site_asleep_before_stopping_it():
    azure = FakeAzure(requests=0)

    _run(azure)

    methods = [method for method, url, _ in azure.calls if method in ("PATCH", "POST")]
    assert methods[0] == "PATCH"


def test_run_never_touches_the_ai_models():
    azure = FakeAzure(requests=0)

    _run(azure)

    assert not any("CognitiveServices" in url for _, url, _ in azure.calls)


def test_run_asks_the_door_for_the_last_hour_of_requests():
    azure = FakeAzure(requests=0)

    _run(azure)

    metric = next(url for _, url, _ in azure.calls if "metrics" in url)
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(metric).query)
    assert query["metricnames"] == ["Requests"]
    assert query["timespan"] == ["2026-12-12T05:00:00Z/2026-12-12T06:00:00Z"]


def test_run_when_the_site_was_used_stays_awake(capsys):
    azure = FakeAzure(requests=7)

    _run(azure)

    assert azure.tags == {}
    assert azure.posts() == []
    assert "awake; 7 requests in the last 60 minutes" in capsys.readouterr().out


def test_run_when_the_api_started_recently_stays_awake_without_reading_use(capsys):
    azure = FakeAzure(api_started=NOW - timedelta(minutes=20))

    _run(azure)

    assert azure.posts() == []
    assert not any("metrics" in url for _, url, _ in azure.calls)
    assert "less than 60 minutes ago" in capsys.readouterr().out


@pytest.mark.parametrize("status", ["Running", "Processing"])
def test_run_when_a_job_is_running_stays_awake(capsys, status):
    azure = FakeAzure(executions=["Succeeded", status])

    _run(azure)

    assert azure.posts() == []
    assert "staying awake while pipeline runs" in capsys.readouterr().out


def test_run_when_the_api_was_stopped_by_someone_else_does_nothing(capsys):
    azure = FakeAzure(api_status="Stopped")

    _run(azure)

    assert azure.posts() == [] and azure.tags == {}
    assert "nothing put it to sleep" in capsys.readouterr().out


def test_run_when_stopped_by_the_budget_does_nothing(capsys):
    azure = FakeAzure(sleep_tag="stopped", api_status="Stopped", postgres="Ready")

    _run(azure)

    assert azure.posts() == []
    assert azure.tags[azure_rest.SLEEP_TAG] == "stopped"
    assert "stopped by the budget or scripts/stop.sh" in capsys.readouterr().out


def test_run_when_asleep_stops_postgres_again_after_azure_restarted_it(capsys):
    azure = FakeAzure(
        sleep_tag="asleep 2026-12-05T06:00:00Z",
        api_status="Stopped",
        postgres="Ready",
        qdrant_power="PowerState/deallocated",
    )

    _run(azure)

    assert azure.posts() == [f"{POSTGRES}/stop"]
    assert "stopped again: postgres" in capsys.readouterr().out


def test_run_when_asleep_leaves_a_postgres_that_is_still_starting_for_later():
    azure = FakeAzure(
        sleep_tag="asleep 2026-12-05T06:00:00Z",
        api_status="Stopped",
        postgres="Starting",
        qdrant_power="PowerState/deallocating",
    )

    _run(azure)

    assert azure.posts() == []


def test_run_when_waking_and_the_api_answers_marks_it_awake(capsys):
    azure = FakeAzure(sleep_tag="waking 2026-12-12T05:55:00Z")

    _run(azure, get=_api_up)

    assert azure.tags[azure_rest.SLEEP_TAG] == "awake"
    assert azure.posts() == []
    assert "awake again; woken at 05:55 UTC" in capsys.readouterr().out


def test_run_when_waking_and_still_starting_waits(capsys):
    azure = FakeAzure(sleep_tag="waking 2026-12-12T05:55:00Z")

    _run(azure)

    assert azure.tags[azure_rest.SLEEP_TAG] == "waking 2026-12-12T05:55:00Z"
    assert "waking since 05:55 UTC" in capsys.readouterr().out


def test_run_when_waking_takes_too_long_marks_it_awake_so_alerts_can_fire(capsys):
    azure = FakeAzure(sleep_tag="waking 2026-12-12T05:20:00Z")

    _run(azure)

    assert azure.tags[azure_rest.SLEEP_TAG] == "awake"
    assert "did not wake within 30 minutes" in capsys.readouterr().out


def test_run_without_a_qdrant_machine_skips_it():
    azure = FakeAzure(requests=0)

    _run(azure, SLEEP_QDRANT_VM_ID="")

    assert not any("virtualMachines" in url for _, url, _ in azure.calls)


def test_api_answers_when_the_api_refuses_is_false():
    assert sleep.api_answers(HEALTH, _no_api) is False
    assert sleep.api_answers(HEALTH, lambda url: 503) is False
    assert sleep.api_answers(HEALTH, _api_up) is True


def test_http_status_refuses_anything_but_plain_http_inside_the_network():
    with pytest.raises(ValueError, match="plain http"):
        sleep.http_status("https://example.com/health")


@pytest.mark.parametrize(
    "value, kind, since",
    [
        (None, "awake", None),
        ("", "awake", None),
        ("awake", "awake", None),
        ("stopped", "stopped", None),
        (
            "asleep 2026-12-12T05:00:00Z",
            "asleep",
            datetime(2026, 12, 12, 5, 0, tzinfo=timezone.utc),
        ),
        (
            "waking 2026-12-12T05:10:00Z",
            "waking",
            datetime(2026, 12, 12, 5, 10, tzinfo=timezone.utc),
        ),
    ],
)
def test_parse_sleep_state_reads_every_state(value, kind, since):
    state = azure_rest.parse_sleep_state(value)

    assert (state.kind, state.since) == (kind, since)


@pytest.mark.parametrize(
    "value",
    ["asleep", "waking", "awake 2026-12-12T05:00:00Z", "napping", "asleep yesterday"],
)
def test_parse_sleep_state_refuses_values_it_did_not_write(value):
    with pytest.raises(ValueError):
        azure_rest.parse_sleep_state(value)


def test_sleep_state_value_round_trips():
    value = azure_rest.sleep_state_value("asleep", NOW)

    assert value == "asleep 2026-12-12T06:00:00Z"
    assert azure_rest.parse_sleep_state(value) == azure_rest.SleepState("asleep", NOW)


def test_write_sleep_state_merges_so_other_tags_stay():
    azure = FakeAzure()
    azure.tags["Deployment"] = "evidencelab"

    azure_rest.write_sleep_state(
        GROUP, "awake", {"Authorization": "Bearer token"}, azure
    )

    assert azure.tags == {"Deployment": "evidencelab", azure_rest.SLEEP_TAG: "awake"}
