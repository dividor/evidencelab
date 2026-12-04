"""deploy/aws/scripts/build-ui-image.sh: builds and pushes the web app image.

The deployment's image registry refuses to overwrite a tag, so every build must
push a tag of its own and record it in the deployment's tag parameter, which
the ui service follows. These tests run the script with stand-ins for
terraform, aws, docker and git on PATH, and read back what it called.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "deploy" / "aws" / "scripts" / "build-ui-image.sh"
CONFIG = REPO_ROOT / "deploy" / "aws" / "tests" / "fixtures" / "minimal-config.json"
REPO_URL = "123456789012.dkr.ecr.eu-west-1.amazonaws.com/evidencelab/ui"
PARAMETER = "/evidencelab/ui-image-tag"

# Each stand-in logs its arguments, and answers from the scenario in SCENARIO.
STAND_IN = r"""#!/usr/bin/env python3
import json, os, sys
name = os.path.basename(sys.argv[0])
scenario = json.load(open(os.environ["SCENARIO"]))
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps([name] + sys.argv[1:]) + "\n")
args = sys.argv[1:]
if name == "terraform":
    print(scenario["outputs"][args[-1]], end="")
elif name == "git":
    print("7eabf5f7")
elif name == "aws" and args[:2] == ["ecr", "get-login-password"]:
    print("registry-password")
elif name == "docker" and "--password-stdin" in args:
    sys.stdin.read()
elif name == "docker" and args[:1] == ["push"]:
    sys.exit(scenario["push_exit"])
"""


def run_build(tmp_path, push_exit=0):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in ("terraform", "aws", "docker", "git"):
        tool = bin_dir / name
        tool.write_text(STAND_IN)
        tool.chmod(0o755)
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "outputs": {
                    "ui_repository_url": REPO_URL,
                    "ui_image_tag_parameter": PARAMETER,
                    "region": "eu-west-1",
                    "user_module": "on_passive",
                    "site_url": "https://d111111abcdef8.cloudfront.net",
                    "config_json_path": str(CONFIG),
                    "anonymous_access": "false",
                    "customize_assets_dir": "",
                },
                "push_exit": push_exit,
            }
        )
    )
    calls = tmp_path / "calls.log"
    calls.write_text("")
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "SCENARIO": str(scenario),
        "CALLS": str(calls),
        "HOME": str(tmp_path),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT)], capture_output=True, text=True, env=env, check=False
    )
    logged = [json.loads(line) for line in calls.read_text().splitlines()]
    return result, logged


def called(logged, name):
    return [c[1:] for c in logged if c[0] == name]


def built_tag(logged):
    build = next(c for c in called(logged, "docker") if c[:2] == ["buildx", "build"])
    image = build[build.index("--tag") + 1]
    assert image.startswith(f"{REPO_URL}:")
    return image.split(":", 1)[1]


def test_build_when_run_then_tags_the_image_with_the_commit_and_time(tmp_path):
    result, logged = run_build(tmp_path)
    assert result.returncode == 0, result.stderr
    assert re.fullmatch(r"7eabf5f7-\d{8}T\d{6}Z", built_tag(logged))


def test_build_when_pushed_then_records_the_pushed_tag_in_the_parameter(tmp_path):
    result, logged = run_build(tmp_path)
    assert result.returncode == 0, result.stderr
    tag = built_tag(logged)
    assert ["push", f"{REPO_URL}:{tag}"] in called(logged, "docker")
    put = [c for c in called(logged, "aws") if c[:2] == ["ssm", "put-parameter"]]
    assert len(put) == 1
    assert put[0][put[0].index("--name") + 1] == PARAMETER
    assert put[0][put[0].index("--value") + 1] == tag
    assert "--overwrite" in put[0]


def test_build_when_run_then_never_pushes_latest(tmp_path):
    result, logged = run_build(tmp_path)
    assert result.returncode == 0, result.stderr
    pushes = [c for c in called(logged, "docker") if c[:1] == ["push"]]
    assert pushes and not any(p[1].endswith(":latest") for p in pushes)


def test_build_when_every_push_fails_then_records_nothing_and_fails(tmp_path):
    result, logged = run_build(tmp_path, push_exit=1)
    assert result.returncode == 1
    assert "Could not push" in result.stderr
    assert not [c for c in called(logged, "aws") if c[:1] == ["ssm"]]
