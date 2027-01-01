"""The web interface's API key reaches its build as a secret, not an argument.

Docker keeps build arguments in the image's history, and CI's Dockerfile linter
fails on a build argument that looks like a key (DL3064). The key goes in as
the build secret react_app_api_key instead. Docker's cache does not look at a
secret, so every caller builds the page afresh: a cached page could keep an
old key.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "ui" / "frontend" / "Dockerfile.prod"
CONFIG = REPO_ROOT / "deploy" / "aws" / "tests" / "fixtures" / "minimal-config.json"
SECRET_ID = "react_app_api_key"
SECRET_FLAG = f"id={SECRET_ID},env=REACT_APP_API_KEY"
COMPOSE_FILES = ["docker-compose.prod.yml", "docker-compose.hub.yml"]


# ---------------------------------------------------------------- Dockerfile


def test_dockerfile_when_read_then_key_is_not_a_build_argument():
    text = DOCKERFILE.read_text()
    assert not re.search(r"^\s*(ARG|ENV)\s+REACT_APP_API_KEY\b", text, re.M)


def test_dockerfile_when_read_then_builder_stage_mounts_the_key_secret():
    text = DOCKERFILE.read_text()
    builder = text[text.index("FROM dependencies AS builder") :]
    builder = builder[: builder.index("\nFROM ")]
    assert f"RUN --mount=type=secret,id={SECRET_ID}" in builder
    assert "npm run build" in builder


# ------------------------------------------------------------- compose files


def _compose(name):
    return yaml.safe_load((REPO_ROOT / name).read_text())


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_compose_when_read_then_ui_build_takes_the_key_as_a_secret(compose):
    config = _compose(compose)
    build = config["services"]["ui"]["build"]
    assert build["secrets"] == [SECRET_ID]
    assert config["secrets"][SECRET_ID] == {"environment": "REACT_APP_API_KEY"}
    names = [arg.split("=", 1)[0] for arg in build["args"]]
    assert "REACT_APP_API_KEY" not in names


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_compose_when_read_then_ui_is_always_built_afresh(compose):
    assert _compose(compose)["services"]["ui"]["build"]["no_cache"] is True


def test_compose_hub_when_key_unset_then_stops_with_a_message():
    required = _compose("docker-compose.hub.yml")["x-web-key-required"]
    assert required.startswith("${REACT_APP_API_KEY?Set REACT_APP_API_KEY in .env")


# ------------------------------------------------------- cloud build scripts

# Each stand-in logs its arguments (docker also logs the key it was given in
# its environment) and answers from the scenario.
STAND_IN = r"""#!/usr/bin/env python3
import json, os, sys
name = os.path.basename(sys.argv[0])
scenario = json.load(open(os.environ["SCENARIO"]))
args = sys.argv[1:]
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps({
        "tool": name, "args": args,
        "key_env": os.environ.get("REACT_APP_API_KEY"),
    }) + "\n")
if name == "terraform":
    print(scenario["outputs"][args[-1]], end="")
elif name == "git":
    print("7eabf5f7")
elif name == "aws" and args[:2] == ["secretsmanager", "get-secret-value"]:
    print(json.dumps({"API_SECRET_KEY": scenario["key"]}))
elif name == "aws" and args[:2] == ["ecr", "get-login-password"]:
    print("registry-password")
elif name == "az" and args[:3] == ["keyvault", "secret", "show"]:
    vault = args[args.index("--vault-name") + 1]
    secret = args[args.index("--name") + 1]
    if (vault, secret) != ("vault", "api-secret-key"):
        sys.exit(3)
    print(scenario["key"])
elif name == "gcloud":
    print("access-token")
elif name == "docker" and "--password-stdin" in args:
    sys.stdin.read()
"""

COMMON_OUTPUTS = {
    "user_module": "on_passive",
    "site_url": "https://example.org",
    "config_json_path": str(CONFIG),
    "customize_assets_dir": "",
}
CLOUDS = {
    "aws": {
        "tools": ["terraform", "aws", "docker", "git"],
        "args": [],
        "outputs": {
            "ui_repository_url": "123456789012.dkr.ecr.eu-west-1.amazonaws.com/ui",
            "ui_image_tag_parameter": "/evidencelab/ui-image-tag",
            "region": "eu-west-1",
            "app_secret_id": "evidencelab/app",
        },
    },
    "azure": {
        "tools": ["terraform", "az", "docker"],
        "args": ["v1"],
        "outputs": {
            "subscription_id": "sub",
            "registry": "registry",
            "registry_login_server": "registry.azurecr.io",
            "key_vault": "vault",
        },
    },
    "gcp": {
        "tools": ["terraform", "gcloud", "docker"],
        "args": ["v1"],
        "outputs": {"registry": "europe-docker.pkg.dev/project/evidencelab"},
        # Only Google Cloud's script reads the key from a Terraform output.
        "key_output": "api_secret_key",
    },
}


def run_build(tmp_path, cloud, key):
    setup = CLOUDS[cloud]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name in setup["tools"]:
        tool = bin_dir / name
        tool.write_text(STAND_IN)
        tool.chmod(0o755)
    outputs = {
        **COMMON_OUTPUTS,
        **setup["outputs"],
        "anonymous_access": "true" if key else "false",
    }
    if "key_output" in setup:
        outputs[setup["key_output"]] = key
    scenario = tmp_path / "scenario.json"
    scenario.write_text(json.dumps({"outputs": outputs, "key": key}))
    calls = tmp_path / "calls.log"
    calls.write_text("")
    env = {
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "SCENARIO": str(scenario),
        "CALLS": str(calls),
        "HOME": str(tmp_path),
    }
    script = REPO_ROOT / "deploy" / cloud / "scripts" / "build-ui-image.sh"
    result = subprocess.run(
        ["bash", str(script), *setup["args"]],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    logged = [json.loads(line) for line in calls.read_text().splitlines()]
    return next(
        c
        for c in logged
        if c["tool"] == "docker" and c["args"][:2] == ["buildx", "build"]
    )


def _value_after(args, flag, prefix=""):
    values = [
        args[i + 1]
        for i, arg in enumerate(args[:-1])
        if arg == flag and args[i + 1].startswith(prefix)
    ]
    assert len(values) == 1, (flag, prefix, args)
    return values[0]


@pytest.mark.parametrize("cloud", sorted(CLOUDS))
def test_build_script_when_anonymous_access_then_key_goes_as_a_secret(tmp_path, cloud):
    key = "public-web-key-for-test"
    build = run_build(tmp_path, cloud, key)

    assert _value_after(build["args"], "--secret") == SECRET_FLAG
    assert build["key_env"] == key
    assert not any(key in arg for arg in build["args"])


@pytest.mark.parametrize("cloud", sorted(CLOUDS))
def test_build_script_when_sign_in_required_then_no_key(tmp_path, cloud):
    build = run_build(tmp_path, cloud, "")

    assert build["key_env"] == ""


@pytest.mark.parametrize("cloud", sorted(CLOUDS))
def test_build_script_when_run_then_page_is_built_afresh(tmp_path, cloud):
    build = run_build(tmp_path, cloud, "public-web-key-for-test")

    assert _value_after(build["args"], "--no-cache-filter") == "builder"
