"""Publish images' release step waits for the release tests, as GitHub runs it.

The step loops while ``release_tags.py check-tested`` answers 3 ("still
running"). GitHub runs a ``run:`` block with ``bash -e``, and on v1.7.0-rc.1
(6 December 2026) that ended the step on the first answer of 3, so the
candidate was refused while its tests were still running. These tests run the
step's own script under ``bash -e`` with the real ``release_tags.py``; only
``gh`` (GitHub's listing of the commit's runs) and ``sleep`` are stand-ins.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "publish-images.yml"
STEP_NAME = "Wait for the release tests and check they passed"
SHA = "7246000" + "f" * 33


def _step_script() -> str:
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    for job in jobs.values():
        for step in job.get("steps", []):
            if step.get("name") == STEP_NAME:
                assert "shell" not in step, "the step must use GitHub's default bash -e"
                return step["run"]
    raise AssertionError(f"no step named {STEP_NAME!r} in {WORKFLOW.name}")


def _run(name: str, status: str, conclusion=None) -> dict:
    return {
        "name": name,
        "event": "push",
        "status": status,
        "conclusion": conclusion,
        "run_number": 1,
        "head_sha": SHA,
        "head_branch": "v1.7.0-rc.1",
        "html_url": "https://github.com/dividor/evidencelab/actions/runs/1",
    }


def _listing(*runs: dict) -> str:
    return json.dumps({"total_count": len(runs), "workflow_runs": list(runs)})


RUNNING = _listing(_run("CI", "in_progress"), _run("Demo E2E", "in_progress"))
PASSED = _listing(
    _run("CI", "completed", "success"), _run("Demo E2E", "completed", "success")
)
FAILED = _listing(
    _run("CI", "completed", "failure"), _run("Demo E2E", "completed", "success")
)


def _run_step(tmp_path: Path, listings: list) -> subprocess.CompletedProcess:
    """Run the step with a ``gh`` that returns ``listings`` one call at a time."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for i, listing in enumerate(listings):
        (tmp_path / f"listing-{i}.json").write_text(listing)
    calls = tmp_path / "gh-calls"
    calls.write_text("0")
    gh = bin_dir / "gh"
    gh.write_text(
        "#!/usr/bin/env bash\n"
        f'n=$(cat "{calls}")\n'
        f'echo $((n + 1)) > "{calls}"\n'
        f'cat "{tmp_path}/listing-$n.json"\n'
    )
    sleep = bin_dir / "sleep"
    sleep.write_text("#!/usr/bin/env bash\nexit 0\n")
    for tool in (gh, sleep):
        tool.chmod(0o755)
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "COMMIT": SHA,
        "IS_RELEASE": "false",
        "GITHUB_REPOSITORY": "dividor/evidencelab",
        "RUNNER_TEMP": str(runner_temp),
    }
    result = subprocess.run(
        ["bash", "-e", "-c", _step_script()],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    result.gh_calls = int(calls.read_text())
    return result


def test_release_wait_when_tests_still_running_then_it_waits_and_passes(tmp_path):
    result = _run_step(tmp_path, [RUNNING, RUNNING, PASSED])
    assert result.returncode == 0, result.stderr
    assert result.gh_calls == 3
    assert "CI and Demo E2E passed for 7246000" in result.stdout


def test_release_wait_when_a_test_run_fails_then_the_step_fails(tmp_path):
    result = _run_step(tmp_path, [RUNNING, FAILED])
    assert result.returncode == 1
    assert result.gh_calls == 2
    assert "CI for 7246000 ended 'failure'" in result.stderr
