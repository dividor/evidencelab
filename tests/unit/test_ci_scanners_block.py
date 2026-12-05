"""CI's security scanners fail the build when they find something.

From the first commit until December 2026, pip-audit, the Dockerfile linter
and the API image scan only reported: `|| true`, `continue-on-error` or an exit
code of 0 kept every finding from failing a run, and nobody read the logs. The
web app's npm audit only reported until the app moved from Create React App to
Vite. These tests fail if one of them goes back to reporting only.
"""

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

CI = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"
JOBS = yaml.safe_load(CI.read_text())["jobs"]
STEPS = {
    step["name"]: step
    for job in JOBS.values()
    for step in job.get("steps", [])
    if "name" in step
}

PIP_AUDIT = "Run pip-audit"
WEB_APP_AUDIT = "Audit the web app dependencies"
HEATMAPPER_AUDIT = "Audit the Heatmapper app dependencies"
HADOLINT_STEPS = {
    "Run Hadolint on the Python image's Dockerfile": "Dockerfile",
    "Run Hadolint on the web image's Dockerfile": "ui/frontend/Dockerfile.prod",
    "Run Hadolint on the development web Dockerfile": "ui/frontend/Dockerfile",
}
TRIVY_STEPS = ["Run Trivy on API image", "Run Trivy on UI image"]
# The rules CI's linter skips, the same as the pre-commit hook's.
HADOLINT_IGNORED = "DL3008,DL3013,DL3042"
# The Hadolint version each hadolint-action release runs (its Dockerfile's
# FROM line). The pre-commit hook must run the same version: in December 2026
# the hook ran 2.12.0 and CI 2.15.1, whose new rule DL3064 failed a pull
# request that had passed every local check. CI pins the action by commit,
# with the release in a comment that Dependabot updates with the commit.
HADOLINT_ACTION_VERSIONS = {"v3.5.0": "v2.15.1"}


def _assert_step_can_fail(step: dict) -> None:
    assert not step.get("continue-on-error"), step["name"]
    assert "|| true" not in step.get("run", ""), step["name"]
    assert "--exit-zero" not in step.get("run", ""), step["name"]


def test_pip_audit_when_read_then_fails_the_build_on_an_advisory():
    step = STEPS[PIP_AUDIT]
    _assert_step_can_fail(step)
    for requirements in ("requirements.txt", "ui/backend/requirements.txt"):
        assert f"-r {requirements}" in step["run"]


def test_npm_audit_when_read_then_web_app_audit_fails_on_high_or_critical():
    step = STEPS[WEB_APP_AUDIT]
    _assert_step_can_fail(step)
    assert step["working-directory"] == "ui/frontend"
    # High and critical, dev dependencies included: no --omit or --production
    # to leave the dev dependencies out.
    assert step["run"].split() == ["npm", "audit", "--audit-level=high"]


def test_npm_audit_when_read_then_heatmapper_audit_fails_on_high_or_critical():
    step = STEPS[HEATMAPPER_AUDIT]
    _assert_step_can_fail(step)
    assert step["run"].split() == [
        "npm",
        "audit",
        "--prefix",
        "mcp_server/resources/heatmap",
        "--audit-level=high",
    ]


def test_npm_audit_when_read_then_no_other_step_audits_only_to_report():
    audits = [
        name for name, step in STEPS.items() if "npm audit" in step.get("run", "")
    ]
    assert sorted(audits) == sorted([WEB_APP_AUDIT, HEATMAPPER_AUDIT])


@pytest.mark.parametrize("name", sorted(HADOLINT_STEPS))
def test_hadolint_when_read_then_lints_each_dockerfile_and_fails_on_findings(name):
    step = STEPS[name]
    _assert_step_can_fail(step)
    assert step["with"]["dockerfile"] == HADOLINT_STEPS[name]
    assert step["with"]["ignore"] == HADOLINT_IGNORED
    # The action's default threshold fails on every level, down to info.
    assert "failure-threshold" not in step["with"]


def _pre_commit_hadolint() -> tuple[dict, dict]:
    config = yaml.safe_load((CI.parents[2] / ".pre-commit-config.yaml").read_text())
    return next(
        (repo, hook)
        for repo in config["repos"]
        for hook in repo.get("hooks", [])
        if hook["id"].startswith("hadolint")
    )


def test_hadolint_when_read_then_pre_commit_skips_the_same_rules():
    _repo, hook = _pre_commit_hadolint()
    ignored = [arg for arg in hook["args"] if arg != "--ignore"]
    assert ignored == HADOLINT_IGNORED.split(",")


def test_hadolint_when_read_then_pre_commit_runs_the_version_ci_runs():
    releases = set(
        re.findall(r"uses: hadolint/hadolint-action@\w+ # (v[\d.]+)", CI.read_text())
    )
    assert len(releases) == 1, releases
    # A new action release needs its Hadolint version added above.
    version = HADOLINT_ACTION_VERSIONS[releases.pop()]
    repo, hook = _pre_commit_hadolint()
    assert repo["rev"] == version
    assert hook["entry"] == f"ghcr.io/hadolint/hadolint:{version} hadolint"


def test_hadolint_when_read_then_every_dockerfile_is_linted():
    root = CI.parents[2]
    dockerfiles = {
        str(path.relative_to(root))
        for path in root.glob("**/Dockerfile*")
        if path.is_file()
        and "node_modules" not in path.parts
        and not any(part.startswith(".") for part in path.relative_to(root).parts)
    }
    assert dockerfiles == set(HADOLINT_STEPS.values())


@pytest.mark.parametrize("name", TRIVY_STEPS)
def test_trivy_when_read_then_fails_the_build_on_high_or_critical(name):
    step = STEPS[name]
    _assert_step_can_fail(step)
    assert step["with"]["exit-code"] == "1"
    assert step["with"]["severity"] == "CRITICAL,HIGH"
