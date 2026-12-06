"""Dependabot's auto-merge workflow can start.

From 3 December 2026 GitHub blocked pull_request_target on public
repositories by default, and every run of the auto-merge workflow failed to
start, so Dependabot's updates waited unmerged. It now runs on pull_request
and acts only on Dependabot's own pull requests.
"""

from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"


def _triggers(workflow: dict) -> set:
    # PyYAML reads the key "on" as True.
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on}
    return set(on)


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_workflow_when_read_then_does_not_use_pull_request_target(path):
    assert "pull_request_target" not in _triggers(yaml.safe_load(path.read_text()))


def test_auto_merge_when_read_then_runs_on_pull_requests_from_dependabot_only():
    workflow = yaml.safe_load((WORKFLOWS / "dependabot-auto-merge.yml").read_text())
    assert _triggers(workflow) == {"pull_request"}
    condition = workflow["jobs"]["auto-merge"]["if"]
    assert "github.event.pull_request.user.login == 'dependabot[bot]'" in condition
    assert "github.repository == 'dividor/evidencelab'" in condition
