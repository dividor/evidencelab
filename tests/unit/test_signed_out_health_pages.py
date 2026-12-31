"""The health pages answer a caller with no key and no session.

A load balancer or an outside monitor, such as the AWS template's Route 53
checks, asks for them without signing in. The request must pass every gate the
real API app puts in front of it, and each gate has its own list of open paths.
/health/ready was once missing from the key check's list, so the page answered
401 and the monitor reported a working site as down.

The real app reads its settings when it is imported, so it is started in a
subprocess, once for each way a site can handle sign-in. Nothing listens at the
database's and Qdrant's addresses, so /health/ready must answer 503 and name
both: that proves the request reached the page and its checks ran.
"""

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]

PROBE = """
import json
from fastapi.testclient import TestClient
import ui.backend.main as main

client = TestClient(main.app)
pages = {}
for path in ("/health", "/health/ready", "/health/other", "/config/datasources"):
    response = client.get(path)
    pages[path] = [response.status_code, response.json()]
print(json.dumps(pages))
"""


@pytest.fixture(scope="module", params=["off", "on_passive", "on_active"])
def pages(request):
    """What each page answers a signed-out caller, by path."""
    # Set, not just removed: the app loads a .env file, which fills in any
    # variable that is missing but never replaces one that is set.
    env = {
        **os.environ,
        "USER_MODULE": request.param,
        "REACT_APP_API_KEY": "",
        "API_SECRET_KEY": secrets.token_hex(16),
        "AUTH_SECRET_KEY": secrets.token_hex(32),
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "1",
        "QDRANT_HOST": "http://127.0.0.1:1",
        "PYTHONPATH": str(REPO_ROOT),
    }
    result = subprocess.run(
        [sys.executable, "-c", PROBE],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-3000:]
    return json.loads(result.stdout.strip().splitlines()[-1])


def test_health_when_signed_out_then_answers(pages):
    assert pages["/health"] == [200, {"status": "healthy"}]


def test_ready_when_signed_out_then_runs_its_checks(pages):
    assert pages["/health/ready"] == [
        503,
        {"status": "not ready", "checks": {"database": "failed", "search": "failed"}},
    ]


def test_other_pages_when_signed_out_then_still_refused(pages):
    assert pages["/config/datasources"][0] == 401
    # Only the two health pages are open, not everything that starts like them.
    assert pages["/health/other"][0] in (401, 404)
