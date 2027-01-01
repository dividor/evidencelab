"""Azure deploy scripts that keep Terraform's state, and the keys in it, private.

These tests run the real deploy/azure/scripts with stand-ins for the az and
terraform CLIs on PATH. The stand-ins log each call; the terraform one answers
from a small state file, and stops the deploy at the first apply.
"""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "deploy" / "azure" / "scripts"
SUBSCRIPTION = "00000000-0000-0000-0000-000000000000"
BACKEND = 'terraform {\n  backend "azurerm" {}\n}\n'

AZ_STAND_IN = r"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps(args) + "\n")
exists = os.environ.get("EXISTS") == "1"
if args[:2] == ["account", "show"]:
    print("00000000-0000-0000-0000-000000000000")
elif args[:2] == ["group", "exists"]:
    print("true" if exists else "false")
elif args[:3] == ["storage", "account", "list"] and exists:
    print("examplestate")
elif args[:3] == ["ad", "signed-in-user", "show"]:
    print("77777777-7777-7777-7777-777777777777")
"""

TERRAFORM_STAND_IN = r"""#!/usr/bin/env python3
import json, os, sys
args = [a for a in sys.argv[1:] if not a.startswith("-chdir")]
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps([args, os.environ.get("TF_VAR_existing_secrets")]) + "\n")
state = json.load(open(os.environ["STATE"]))
if args[:2] == ["state", "pull"]:
    if state == "unreadable":
        sys.exit(1)
    if state:
        print(json.dumps(state))
elif args[0] in ("output", "apply"):
    sys.exit(1)
"""

OLD_STATE = {
    "resources": [
        {
            "type": "random_password",
            "name": name,
            "instances": [{"attributes": {"result": f"example-{name}"}}],
        }
        for name in ("api_secret_key", "auth_secret_key", "postgres", "qdrant_api_key")
    ]
    + [
        {
            "type": "random_bytes",
            "name": "key_encryption_key",
            "instances": [{"attributes": {"base64": "ab+/cd=="}}],
        }
    ]
}


def run(tmp_path, command, stand_in_name, stand_in, **extra_env):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    tool = bin_dir / stand_in_name
    tool.write_text(stand_in)
    tool.chmod(0o755)
    calls = tmp_path / "calls.jsonl"
    result = subprocess.run(
        ["bash", *map(str, command)],
        capture_output=True,
        text=True,
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(calls),
            "HOME": str(tmp_path),
            **extra_env,
        },
        check=False,
    )
    lines = calls.read_text().splitlines() if calls.exists() else []
    return result, [json.loads(line) for line in lines]


def create_storage(tmp_path, *args, exists=False):
    script = SCRIPTS / "create-state-storage.sh"
    return run(
        tmp_path, [script, *args], "az", AZ_STAND_IN, EXISTS="1" if exists else "0"
    )


def deploy(tmp_path, state, backend=BACKEND, tfvars='name = "x"\n', leftover=None):
    here = tmp_path / "deploy" / "azure"
    (here / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPTS / "deploy.sh", here / "scripts")
    (here / "terraform.tfvars").write_text(tfvars)
    if backend:
        (here / "backend.tf").write_text(backend)
    if leftover:
        (here / leftover).write_text("{}")
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps(state))
    return run(
        tmp_path,
        [here / "scripts" / "deploy.sh", "--yes"],
        "terraform",
        TERRAFORM_STAND_IN,
        STATE=str(state_file),
    )


def value_after(call, flag):
    return call[call.index(flag) + 1]


def call_starting(calls, *words):
    matches = [c for c in calls if c[: len(words)] == list(words)]
    assert len(matches) == 1, f"expected one {words} call, got {matches}"
    return matches[0]


def test_create_state_storage_when_new_then_creates_it_private(tmp_path):
    result, calls = create_storage(tmp_path, "state-rg", "examplestate", "westus2")

    assert result.returncode == 0, result.stderr
    group = call_starting(calls, "group", "create")
    assert value_after(group, "--location") == "westus2"
    account = call_starting(calls, "storage", "account", "create")
    assert value_after(account, "--allow-shared-key-access") == "false"
    assert value_after(account, "--allow-blob-public-access") == "false"
    assert value_after(account, "--https-only") == "true"
    assert value_after(account, "--min-tls-version") == "TLS1_2"
    kept = call_starting(calls, "storage", "account", "blob-service-properties")
    assert value_after(kept, "--enable-versioning") == "true"
    assert value_after(kept, "--enable-delete-retention") == "true"
    container = call_starting(calls, "storage", "container-rm", "create")
    assert value_after(container, "--public-access") == "off"
    role = call_starting(calls, "role", "assignment", "create")
    assert value_after(role, "--role") == "Storage Blob Data Contributor"
    assert value_after(role, "--scope").endswith("/storageAccounts/examplestate")


def test_create_state_storage_prints_a_backend_without_keys(tmp_path):
    result, _ = create_storage(tmp_path, "state-rg", "examplestate")

    assert 'backend "azurerm"' in result.stdout
    assert re.search(r'storage_account_name = "examplestate"', result.stdout)
    assert re.search(r"use_azuread_auth\s+= true", result.stdout)
    assert SUBSCRIPTION in result.stdout
    assert "access_key" not in result.stdout


def test_create_state_storage_when_it_exists_then_only_checks_settings(tmp_path):
    result, calls = create_storage(tmp_path, "state-rg", "examplestate", exists=True)

    assert result.returncode == 0, result.stderr
    update = call_starting(calls, "storage", "account", "update")
    assert value_after(update, "--allow-shared-key-access") == "false"
    assert not [c for c in calls if c[:3] == ["storage", "account", "create"]]
    assert not [c for c in calls if c[:2] == ["group", "create"]]


@pytest.mark.parametrize(
    "args",
    [[], ["state-rg"], ["state-rg", "Has-Capitals"], ["state-rg", "ab"]],
)
def test_create_state_storage_when_arguments_are_wrong_then_calls_nothing(
    tmp_path, args
):
    result, calls = create_storage(tmp_path, *args)

    assert result.returncode == 2
    assert calls == []


def test_deploy_without_a_remote_state_is_refused(tmp_path):
    result, calls = deploy(tmp_path, {"resources": []}, backend=None)

    assert result.returncode == 1
    assert "create-state-storage.sh" in result.stderr
    assert calls == []


@pytest.mark.parametrize("name", ["provider_secrets", "qdrant_api_key"])
def test_deploy_with_keys_in_tfvars_is_refused(tmp_path, name):
    result, calls = deploy(tmp_path, {"resources": []}, tfvars=f'{name} = "example"\n')

    assert result.returncode == 1
    assert f"TF_VAR_{name}" in result.stderr
    assert calls == []


def test_deploy_with_an_old_local_state_is_refused(tmp_path):
    result, calls = deploy(
        tmp_path, {"resources": []}, leftover="terraform.tfstate.backup"
    )

    assert result.returncode == 1
    assert "terraform.tfstate.backup" in result.stderr
    assert not [c for c in calls if c[0][0] == "apply"]


def test_deploy_upgrading_keeps_the_passwords_that_were_in_the_state(tmp_path):
    result, calls = deploy(tmp_path, OLD_STATE)

    (apply_call,) = [c for c in calls if c[0][0] == "apply"]
    handed_over = json.loads(apply_call[1])
    # The stand-in state's values are named after their Terraform resources.
    assert sorted(handed_over.items()) == [
        ("API_SECRET_KEY", "example-api_secret_key"),
        ("AUTH_SECRET_KEY", "example-auth_secret_key"),
        ("KEY_ENCRYPTION_KEY", "ab-_cd=="),
        ("POSTGRES_PASSWORD", "example-postgres"),
        ("QDRANT_API_KEY", "example-qdrant_api_key"),
    ]
    assert "example-postgres" not in result.stdout + result.stderr


def test_deploy_upgrading_stops_when_a_password_is_missing(tmp_path):
    state = {
        "resources": [r for r in OLD_STATE["resources"] if r["type"] != "random_bytes"]
    }
    result, calls = deploy(tmp_path, state)

    assert result.returncode != 0
    assert "KEY_ENCRYPTION_KEY" in result.stderr
    assert not [c for c in calls if c[0][0] == "apply"]


def test_deploy_stops_when_the_state_cannot_be_read(tmp_path):
    result, calls = deploy(tmp_path, "unreadable")

    assert result.returncode != 0
    assert not [c for c in calls if c[0][0] == "apply"]


@pytest.mark.parametrize("state", [None, {"resources": []}])
def test_deploy_of_a_new_site_hands_over_no_passwords(tmp_path, state):
    _, calls = deploy(tmp_path, state)

    (apply_call,) = [c for c in calls if c[0][0] == "apply"]
    assert apply_call[1] is None
