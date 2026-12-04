"""deploy/aws/scripts/create-state-bucket.sh: an S3 bucket for Terraform's state.

These tests run the real script with a stand-in for the aws CLI on PATH. The
stand-in logs each call and answers from a small scenario file.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "deploy" / "aws" / "scripts" / "create-state-bucket.sh"
BUCKET = "example-tf-state-bucket"

STAND_IN = r"""#!/usr/bin/env python3
import json, os, sys
scenario = json.load(open(os.environ["SCENARIO"]))
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
args = sys.argv[1:]
if args[:2] == ["sts", "get-caller-identity"]:
    print("123456789012")
elif args[:2] == ["s3api", "head-bucket"]:
    sys.exit(0 if scenario["exists"] else 254)
"""


def run_script(tmp_path, *args, exists=False):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    aws = bin_dir / "aws"
    aws.write_text(STAND_IN)
    aws.chmod(0o755)
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps({"exists": exists}))
    calls = tmp_path / "calls.jsonl"
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "SCENARIO": str(scenario),
        "CALLS": str(calls),
        "HOME": str(tmp_path),
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    logged = (
        [json.loads(line) for line in calls.read_text().splitlines()]
        if calls.exists()
        else []
    )
    return result, logged


def call_for(calls, command):
    matches = [c for c in calls if c[:2] == ["s3api", command]]
    assert len(matches) == 1, f"expected one {command} call, got {matches}"
    return matches[0]


def value_after(call, flag):
    return call[call.index(flag) + 1]


def test_create_state_bucket_when_new_then_creates_and_sets_everything(tmp_path):
    result, calls = run_script(tmp_path, BUCKET, "eu-west-1")

    assert result.returncode == 0, result.stderr
    assert calls[0][:2] == ["sts", "get-caller-identity"]
    assert "123456789012" in result.stdout

    create = call_for(calls, "create-bucket")
    assert value_after(create, "--create-bucket-configuration") == (
        "LocationConstraint=eu-west-1"
    )

    block = value_after(
        call_for(calls, "put-public-access-block"),
        "--public-access-block-configuration",
    )
    for setting in (
        "BlockPublicAcls",
        "IgnorePublicAcls",
        "BlockPublicPolicy",
        "RestrictPublicBuckets",
    ):
        assert f"{setting}=true" in block

    versioning = call_for(calls, "put-bucket-versioning")
    assert value_after(versioning, "--versioning-configuration") == "Status=Enabled"

    encryption = json.loads(
        value_after(
            call_for(calls, "put-bucket-encryption"),
            "--server-side-encryption-configuration",
        )
    )
    rule = encryption["Rules"][0]
    assert rule["ApplyServerSideEncryptionByDefault"]["SSEAlgorithm"] == "AES256"
    assert rule["BucketKeyEnabled"] is True

    policy = json.loads(value_after(call_for(calls, "put-bucket-policy"), "--policy"))
    (statement,) = policy["Statement"]
    assert statement["Effect"] == "Deny"
    assert statement["Action"] == "s3:*"
    assert statement["Condition"] == {"Bool": {"aws:SecureTransport": "false"}}
    assert set(statement["Resource"]) == {
        f"arn:aws:s3:::{BUCKET}",
        f"arn:aws:s3:::{BUCKET}/*",
    }

    for call in calls[1:]:
        assert value_after(call, "--bucket") == BUCKET
        assert value_after(call, "--region") == "eu-west-1"


def test_create_state_bucket_when_done_then_prints_backend_block(tmp_path):
    result, _ = run_script(tmp_path, BUCKET, "eu-west-1")

    out = result.stdout
    assert 'backend "s3"' in out
    assert f'bucket       = "{BUCKET}"' in out
    assert 'key          = "evidencelab/terraform.tfstate"' in out
    assert 'region       = "eu-west-1"' in out
    assert "encrypt      = true" in out
    assert "use_lockfile = true" in out
    assert "terraform -chdir=deploy/aws init -migrate-state" in out


def test_create_state_bucket_when_us_east_1_then_no_location_constraint(tmp_path):
    result, calls = run_script(tmp_path, BUCKET, "us-east-1")

    assert result.returncode == 0, result.stderr
    assert "--create-bucket-configuration" not in call_for(calls, "create-bucket")


def test_create_state_bucket_when_exists_then_skips_create_but_sets(tmp_path):
    result, calls = run_script(tmp_path, BUCKET, "eu-west-1", exists=True)

    assert result.returncode == 0, result.stderr
    assert not [c for c in calls if c[:2] == ["s3api", "create-bucket"]]
    for command in (
        "put-public-access-block",
        "put-bucket-versioning",
        "put-bucket-encryption",
        "put-bucket-policy",
    ):
        call_for(calls, command)


@pytest.mark.parametrize(
    "args",
    [(), ("",), ("Bad_Bucket",), (BUCKET, "not a region"), (BUCKET, "eu-west-1", "x")],
)
def test_create_state_bucket_when_bad_arguments_then_fails_without_aws(tmp_path, args):
    result, calls = run_script(tmp_path, *args)

    assert result.returncode != 0
    assert calls == []
