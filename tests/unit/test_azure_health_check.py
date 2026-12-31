"""Tests for the Azure deployment's health-check job.

The job runs in Azure Container Apps from deploy/azure/health_check.py, which
is not a package, so it is loaded from that file here. No request leaves the
test: a fake answers for each URL, except in the tests of http_get itself,
which talk to a server on this machine.
"""

import http.server
import importlib.util
import json
import sys
import threading
from pathlib import Path
from typing import Dict, List, Tuple, Union

import pytest

pytestmark = pytest.mark.unit

_DIR = Path(__file__).resolve().parents[2] / "deploy" / "azure"


def _load(name: str):
    """Load deploy/azure/<name>.py, registered first as importlib's recipe
    does, so health_check's import of azure_rest finds it."""
    spec = importlib.util.spec_from_file_location(name, _DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


azure_rest = _load("azure_rest")
health = _load("health_check")

API_URL = "http://api.k8se-apps.svc.cluster.local:8000/health"
QDRANT_URL = "http://10.0.2.4:6333/readyz"
CHECKS = [
    {"name": "api", "url": API_URL},
    {"name": "qdrant", "url": QDRANT_URL, "key_setting": "QDRANT_API_KEY"},
]

Answer = Union[int, BaseException]


class FakeGet:
    """Answers each URL with a fixed status, or raises for it."""

    def __init__(self, answers: Dict[str, Answer]):
        self.answers = answers
        self.calls: List[Tuple[str, Dict[str, str], float]] = []

    def __call__(self, url: str, headers: Dict[str, str], timeout: float) -> int:
        self.calls.append((url, headers, timeout))
        answer = self.answers[url]
        if isinstance(answer, BaseException):
            raise answer
        return answer


def _environ(**extra: str) -> Dict[str, str]:
    return {"HEALTH_CHECKS": json.dumps(CHECKS), "QDRANT_API_KEY": "k", **extra}


def test_run_when_everything_answers_logs_passed_and_exits_zero(capsys):
    get = FakeGet({API_URL: 200, QDRANT_URL: 200})

    assert health.run(_environ(), get) == 0

    assert (
        capsys.readouterr().out.strip()
        == "Evidence Lab health check passed: api, qdrant"
    )


def test_run_when_qdrant_refuses_logs_failed_with_reason_and_exits_one(capsys):
    get = FakeGet(
        {API_URL: 200, QDRANT_URL: ConnectionRefusedError("connection refused")}
    )

    assert health.run(_environ(), get) == 1

    assert capsys.readouterr().out.strip() == (
        "Evidence Lab health check failed: qdrant (connection refused); passed: api"
    )


def test_run_when_a_part_answers_an_error_status_reports_the_status(capsys):
    get = FakeGet({API_URL: 503, QDRANT_URL: 200})

    assert health.run(_environ(), get) == 1

    assert "api (HTTP 503)" in capsys.readouterr().out


def test_run_when_every_part_fails_lists_no_passed_parts(capsys):
    get = FakeGet({API_URL: TimeoutError("timed out"), QDRANT_URL: 500})

    health.run(_environ(), get)

    assert capsys.readouterr().out.strip() == (
        "Evidence Lab health check failed: api (timed out); qdrant (HTTP 500)"
    )


def test_run_sends_qdrant_key_only_to_qdrant_and_uses_the_timeout():
    get = FakeGet({API_URL: 200, QDRANT_URL: 200})

    health.run(_environ(HEALTH_TIMEOUT="3"), get)

    assert get.calls == [(API_URL, {}, 3.0), (QDRANT_URL, {"api-key": "k"}, 3.0)]


def test_run_when_the_key_setting_is_empty_fails_without_calling(capsys):
    get = FakeGet({API_URL: 200, QDRANT_URL: 200})

    assert health.run(_environ(QDRANT_API_KEY=""), get) == 1

    assert "qdrant (setting QDRANT_API_KEY is empty)" in capsys.readouterr().out
    assert [call[0] for call in get.calls] == [API_URL]


@pytest.mark.parametrize(
    "text",
    [
        "[]",
        "{}",
        json.dumps([{"name": "api"}]),
        json.dumps([{"url": "http://api/health"}]),
        json.dumps([{"name": "api", "url": "file:///etc/passwd"}]),
    ],
)
def test_parse_checks_when_malformed_raises(text):
    with pytest.raises(ValueError):
        health.parse_checks(text)


class _Handler(http.server.BaseHTTPRequestHandler):
    seen_headers: Dict[str, str] = {}

    def do_GET(self):
        _Handler.seen_headers = dict(self.headers)
        self.send_response(200 if self.path == "/health" else 404)
        self.end_headers()

    def log_message(self, *args):
        return


@pytest.fixture
def local_server():
    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_http_get_returns_status_and_sends_headers(local_server):
    assert health.http_get(f"{local_server}/health", {"api-key": "k"}, 5) == 200
    assert _Handler.seen_headers.get("api-key") == "k"


def test_http_get_returns_error_statuses_without_raising(local_server):
    assert health.http_get(f"{local_server}/missing", {}, 5) == 404


def test_http_get_when_nothing_listens_raises_oserror():
    with pytest.raises(OSError):
        health.http_get("http://127.0.0.1:9/health", {}, 2)


GROUP = "/subscriptions/00000000-0000-0000-0000-000000000000/resourceGroups/evidencelab"


class FakeAzure:
    """Signs the job in and answers the resource group's tags."""

    def __init__(self, sleep_tag: Union[str, None]):
        self.sleep_tag = sleep_tag
        self.calls: List[Tuple[str, str]] = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url))
        if url.startswith("http://localhost:42356/msi/token"):
            return {"access_token": "token"}
        assert url == azure_rest.tags_url(GROUP)
        assert headers == {"Authorization": "Bearer token"}
        tags = {} if self.sleep_tag is None else {azure_rest.SLEEP_TAG: self.sleep_tag}
        return {"properties": {"tags": tags}}


def _sleep_environ(**extra: str) -> Dict[str, str]:
    return _environ(
        HEALTH_SLEEP_GROUP_ID=GROUP,
        AZURE_CLIENT_ID="client",
        IDENTITY_ENDPOINT="http://localhost:42356/msi/token",
        IDENTITY_HEADER="header",
        **extra,
    )


@pytest.mark.parametrize(
    "tag, why",
    [
        ("asleep 2026-12-12T05:00:00Z", "asleep"),
        ("waking 2026-12-12T05:10:00Z", "waking up"),
        ("stopped", "stopped on purpose"),
    ],
)
def test_run_when_the_site_rests_on_purpose_logs_skipped_and_checks_nothing(
    capsys, tag, why
):
    get = FakeGet({})

    assert health.run(_sleep_environ(), get, FakeAzure(tag)) == 0

    assert (
        capsys.readouterr().out.strip()
        == f"Evidence Lab health check skipped: the site is {why}"
    )
    assert get.calls == []


@pytest.mark.parametrize("tag", [None, "awake"])
def test_run_when_the_site_is_awake_checks_every_part(capsys, tag):
    get = FakeGet({API_URL: 200, QDRANT_URL: 503})

    assert health.run(_sleep_environ(), get, FakeAzure(tag)) == 1

    assert capsys.readouterr().out.startswith(
        "Evidence Lab health check failed: qdrant (HTTP 503)"
    )


def test_run_without_sleep_never_calls_azure():
    azure = FakeAzure("asleep 2026-12-12T05:00:00Z")

    assert health.run(_environ(), FakeGet({API_URL: 200, QDRANT_URL: 200}), azure) == 0

    assert azure.calls == []


def test_run_when_the_sleep_tag_is_not_a_state_raises():
    with pytest.raises(ValueError, match="not a state"):
        health.run(_sleep_environ(), FakeGet({}), FakeAzure("napping"))
