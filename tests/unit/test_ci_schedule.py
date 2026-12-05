"""What CI runs where: quick checks always, the big tests only for a release.

Pull requests and merges to main run the quick checks (about ten minutes).
The big tests, integration-tests, the full image scan, the SBOM and Demo E2E,
run only for a release: a vX.Y.Z-rc.N tag or a push to a release-X.Y branch.
Publish images adds a release's names only once they have passed. Every
Monday (and by hand) the security jobs scan main again, with the same rules
that block a pull request.
"""

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _load(name: str) -> dict:
    workflow = yaml.safe_load((WORKFLOWS / name).read_text())
    # PyYAML reads the bare key `on` as True.
    workflow["on"] = workflow.get("on", workflow.get(True))
    return workflow


CI = _load("ci.yml")
TRIGGERS = CI["on"]
JOBS = CI["jobs"]
DEMO_TRIGGERS = _load("demo-e2e.yml")["on"]

WEEKLY_JOBS = ["code-quality", "security-scan", "container-scan"]
PUSH_OR_PULL_REQUEST = (
    "github.event_name == 'push' || github.event_name == 'pull_request'"
)
RELEASE_ONLY = (
    "github.ref_type == 'tag' || startsWith(github.ref, 'refs/heads/release-')"
)


def test_triggers_when_read_then_weekly_schedule_and_by_hand():
    assert TRIGGERS["schedule"] == [{"cron": "0 5 * * 1"}]
    assert "workflow_dispatch" in TRIGGERS


def test_triggers_when_read_then_pushes_candidate_tags_and_pull_requests():
    assert TRIGGERS["push"] == {
        "branches": ["main", "release-*", "copilot/**"],
        "tags": ["v*-rc.*"],
    }
    assert TRIGGERS["pull_request"] == {"branches": ["main", "release-*"]}


@pytest.mark.parametrize("job", WEEKLY_JOBS)
def test_security_job_when_scheduled_then_not_held_back_by_event(job):
    assert "schedule" not in JOBS[job].get("if", "")
    assert "workflow_dispatch" not in JOBS[job].get("if", "")


@pytest.mark.parametrize("job", ["tests", "ui-tests", "terraform"])
def test_test_job_when_read_then_runs_only_on_push_or_pull_request(job):
    assert JOBS[job]["if"] == PUSH_OR_PULL_REQUEST


@pytest.mark.parametrize("job", ["integration-tests", "sbom"])
def test_release_job_when_read_then_runs_only_for_a_release(job):
    assert JOBS[job]["if"] == RELEASE_ONLY


def test_demo_e2e_when_read_then_runs_only_for_a_release_or_by_hand():
    assert DEMO_TRIGGERS["push"] == {
        "branches": ["release-*", "feature/demo-**"],
        "tags": ["v*-rc.*"],
    }
    assert "workflow_dispatch" in DEMO_TRIGGERS
    assert "schedule" not in DEMO_TRIGGERS
    assert "pull_request" not in DEMO_TRIGGERS


def test_container_scan_when_read_then_skips_only_merges_to_main():
    assert JOBS["container-scan"]["if"] == (
        "github.event_name != 'push' || github.ref != 'refs/heads/main'"
    )


def test_container_scan_when_read_then_api_image_steps_follow_its_inputs():
    steps = {s.get("name"): s for s in JOBS["container-scan"]["steps"]}
    decide = steps["Decide whether to scan the API image"]
    assert "scripts/ci/image_inputs.py" in decide["run"]
    assert "api=true" in decide["run"]  # everything but a pull request
    for name in ("Build API image for scanning", "Run Trivy on API image"):
        assert steps[name]["if"] == "steps.inputs.outputs.api == 'true'"
    for name in ("Build frontend image for scanning", "Run Trivy on UI image"):
        assert "if" not in steps[name]


def test_security_jobs_when_read_then_need_only_each_other():
    assert "needs" not in JOBS["code-quality"]
    assert JOBS["security-scan"]["needs"] == "code-quality"
    assert JOBS["sbom"]["needs"] == "security-scan"
    assert JOBS["container-scan"]["needs"] == "security-scan"
