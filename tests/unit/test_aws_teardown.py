"""deploy/aws/scripts/teardown.sh: removes an AWS deployment.

With deletion_protection on, it must stop before destroying anything and say
how to turn the protection off. These tests run the script with a stand-in for
terraform (through the TERRAFORM setting) and read back what it was asked to do.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "deploy" / "aws" / "scripts" / "teardown.sh"

# The stand-in logs its arguments and answers from the outputs in SCENARIO.
STAND_IN = r"""#!/usr/bin/env python3
import json, os, sys
outputs = json.load(open(os.environ["SCENARIO"]))
args = [a for a in sys.argv[1:] if not a.startswith("-chdir=")]
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps(args) + "\n")
if args[:2] == ["output", "-json"]:
    print(json.dumps({k: {"value": v} for k, v in outputs.items()}))
elif args[:2] == ["output", "-raw"]:
    print(outputs[args[2]], end="")
"""


def run_teardown(tmp_path, outputs):
    stand_in = tmp_path / "terraform"
    stand_in.write_text(STAND_IN)
    stand_in.chmod(0o755)
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps(outputs))
    calls = tmp_path / "calls.jsonl"
    env = dict(
        os.environ,
        TERRAFORM=str(stand_in),
        SCENARIO=str(scenario),
        CALLS=str(calls),
    )
    result = subprocess.run(
        ["bash", str(SCRIPT), "--yes"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    logged = [json.loads(line) for line in calls.read_text().splitlines()]
    return result, [call[0] for call in logged]


BASE = {"name": "evidencelab", "region": "us-east-2"}


def test_teardown_when_protected_then_stops_before_destroying(tmp_path):
    result, commands = run_teardown(tmp_path, {**BASE, "deletion_protection": "true"})

    assert result.returncode == 1
    assert "destroy" not in commands
    assert "deletion_protection = false" in result.stderr
    assert "deploy.sh" in result.stderr


def test_teardown_when_not_protected_then_destroys(tmp_path):
    result, commands = run_teardown(tmp_path, {**BASE, "deletion_protection": "false"})

    assert result.returncode == 0, result.stderr
    assert "destroy" in commands


def test_teardown_when_deployment_predates_the_setting_then_destroys(tmp_path):
    result, commands = run_teardown(tmp_path, BASE)

    assert result.returncode == 0, result.stderr
    assert "destroy" in commands
