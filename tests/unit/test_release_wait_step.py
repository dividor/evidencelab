"""Publish images waits for a commit's test runs, as GitHub runs its steps.

Two steps wait: a merge's, for the commit's CI run, and a release tag's, for
the release tests. Both call scripts/release/wait_for_runs.sh, which loops
while ``release_tags.py`` answers 3 ("still running"). GitHub runs a ``run:``
block with ``bash -e``, and on v1.7.0-rc.1 (6 December 2026) that ended the
release step on the first answer of 3, so the candidate was refused while its
tests were still running. These tests run each step's own script under
``bash -e`` with the real ``release_tags.py``; only ``gh`` (GitHub's listing of
the commit's runs) and ``sleep`` are stand-ins.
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
RELEASE_STEP = "Wait for the release tests and check they passed"
MERGE_STEP = "Wait for this commit's CI and check it passed"
SHA = "7246000" + "f" * 33


def _step_script(step_name: str) -> str:
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    for job in jobs.values():
        for step in job.get("steps", []):
            if step.get("name") == step_name:
                assert "shell" not in step, "the step must use GitHub's default bash -e"
                return step["run"]
    raise AssertionError(f"no step named {step_name!r} in {WORKFLOW.name}")


def _run(name: str, status: str, conclusion=None, branch="v1.7.0-rc.1") -> dict:
    return {
        "name": name,
        "event": "push",
        "status": status,
        "conclusion": conclusion,
        "run_number": 1,
        "head_sha": SHA,
        "head_branch": branch,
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
NOTHING_YET = _listing()
MAIN_RUNNING = _listing(_run("CI", "in_progress", branch="main"))
MAIN_PASSED = _listing(_run("CI", "completed", "success", branch="main"))
MAIN_FAILED = _listing(_run("CI", "completed", "failure", branch="main"))


def _run_step(
    tmp_path: Path,
    listings: list,
    step_name: str = RELEASE_STEP,
    is_release: str = "false",
    extra_tool: Path | None = None,
) -> subprocess.CompletedProcess:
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
    if extra_tool:
        extra_tool.rename(bin_dir / extra_tool.name)
    runner_temp = tmp_path / "runner"
    runner_temp.mkdir()
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "COMMIT": SHA,
        "IS_RELEASE": is_release,
        "GITHUB_SHA": SHA,
        "BRANCH": "main",
        "GITHUB_REPOSITORY": "dividor/evidencelab",
        "RUNNER_TEMP": str(runner_temp),
    }
    result = subprocess.run(
        ["bash", "-e", "-c", _step_script(step_name)],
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


def test_release_wait_when_final_release_has_no_runs_then_refused_at_once(tmp_path):
    result = _run_step(tmp_path, [NOTHING_YET], is_release="true")
    assert result.returncode == 1
    assert "CI has no release run for 7246000" in result.stderr


def test_merge_wait_when_ci_starts_later_and_passes_then_it_publishes(tmp_path):
    listings = [NOTHING_YET, MAIN_RUNNING, MAIN_PASSED]
    result = _run_step(tmp_path, listings, MERGE_STEP)
    assert result.returncode == 0, result.stderr
    assert result.gh_calls == 3
    assert "CI passed for 7246000 on main" in result.stdout


def test_merge_wait_when_ci_fails_then_nothing_is_published(tmp_path):
    result = _run_step(tmp_path, [MAIN_RUNNING, MAIN_FAILED], MERGE_STEP)
    assert result.returncode == 1
    assert result.gh_calls == 2
    assert "CI for 7246000 ended 'failure'" in result.stderr


def test_merge_wait_when_github_cannot_be_asked_then_nothing_is_published(tmp_path):
    result = _run_step(tmp_path, [], MERGE_STEP)
    assert result.returncode != 0
    assert "CI passed" not in result.stdout


def test_merge_wait_when_ci_never_finishes_then_it_gives_up(tmp_path):
    # `date` is a stand-in that moves 100 minutes on at each call.
    clock = tmp_path / "clock"
    clock.write_text("0")
    date = tmp_path / "date"
    date.write_text(
        "#!/usr/bin/env bash\n"
        f'n=$(cat "{clock}")\n'
        f'echo $((n + 6000)) > "{clock}"\n'
        "echo $n\n"
    )
    date.chmod(0o755)
    result = _run_step(tmp_path, [MAIN_RUNNING] * 4, MERGE_STEP, extra_tool=date)
    assert result.returncode == 1
    assert "had not finished after 150 minutes" in result.stdout
