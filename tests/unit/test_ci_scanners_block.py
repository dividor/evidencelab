"""CI's security scanners fail the build when they find something.

From the first commit until December 2026, pip-audit, the Dockerfile linter
and the API image scan only reported: `|| true`, `continue-on-error` or an exit
code of 0 kept every finding from failing a run, and nobody read the logs. These
tests fail if one of them goes back to reporting only.
"""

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
HADOLINT_STEPS = {
    "Run Hadolint on the Python image's Dockerfile": "Dockerfile",
    "Run Hadolint on the web image's Dockerfile": "ui/frontend/Dockerfile.prod",
    "Run Hadolint on the development web Dockerfile": "ui/frontend/Dockerfile",
}
TRIVY_STEPS = ["Run Trivy on API image", "Run Trivy on UI image"]
# The rules CI's linter skips, the same as the pre-commit hook's.
HADOLINT_IGNORED = "DL3008,DL3013,DL3042"


def _assert_step_can_fail(step: dict) -> None:
    assert not step.get("continue-on-error"), step["name"]
    assert "|| true" not in step.get("run", ""), step["name"]
    assert "--exit-zero" not in step.get("run", ""), step["name"]


def test_pip_audit_when_read_then_fails_the_build_on_an_advisory():
    step = STEPS[PIP_AUDIT]
    _assert_step_can_fail(step)
    for requirements in ("requirements.txt", "ui/backend/requirements.txt"):
        assert f"-r {requirements}" in step["run"]


@pytest.mark.parametrize("name", sorted(HADOLINT_STEPS))
def test_hadolint_when_read_then_lints_each_dockerfile_and_fails_on_findings(name):
    step = STEPS[name]
    _assert_step_can_fail(step)
    assert step["with"]["dockerfile"] == HADOLINT_STEPS[name]
    assert step["with"]["ignore"] == HADOLINT_IGNORED
    # The action's default threshold fails on every level, down to info.
    assert "failure-threshold" not in step["with"]


def test_hadolint_when_read_then_pre_commit_skips_the_same_rules():
    config = yaml.safe_load((CI.parents[2] / ".pre-commit-config.yaml").read_text())
    hook = next(
        hook
        for repo in config["repos"]
        for hook in repo.get("hooks", [])
        if hook["id"].startswith("hadolint")
    )
    ignored = [arg for arg in hook["args"] if arg != "--ignore"]
    assert ignored == HADOLINT_IGNORED.split(",")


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
