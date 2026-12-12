"""Everything Evidence Lab runs comes from an image that is pinned and scanned.

In December 2026 production was found running three images nobody had ever
scanned (Caddy, pgvector, infinity), pulled by moving names, with dozens of
critical advisories that had fixes. Since then every service runs Evidence
Lab's own build from docker/<name>/, each starting from an official image
pinned by digest, and CI builds and scans all of them
(tests/unit/test_ci_scanners_block.py). These tests fail if an unpinned or
unscanned image comes back, in a Dockerfile, a compose file or a cloud
deployment.
"""

import re
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "docker"
SERVICE_DIRS = sorted(p.parent.name for p in DOCKER.glob("*/Dockerfile"))
COMPOSE_FILES = sorted(ROOT.glob("docker-compose*.yml"))
PUBLISH = yaml.safe_load(
    (ROOT / ".github" / "workflows" / "publish-images.yml").read_text()
)
# The images Terraform runs next to the Python image: "${var.evidencelab_image}-<x>".
TERRAFORM_FILES = sorted(
    p for p in (ROOT / "deploy").glob("*/*.tf") if ".terraform" not in p.parts
)
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
OWN_PUBLISHED_IMAGE = "${EVIDENCELAB_REGISTRY:-docker.io/astrobagel}/evidencelab:"


def _dockerfiles() -> list[Path]:
    return sorted(
        p
        for p in ROOT.glob("**/Dockerfile*")
        if p.is_file()
        and "node_modules" not in p.parts
        and not any(part.startswith(".") for part in p.relative_to(ROOT).parts)
    )


def _from_lines(dockerfile: Path) -> list[list[str]]:
    return [
        line.split()
        for line in dockerfile.read_text().splitlines()
        if line.upper().startswith("FROM ")
    ]


@pytest.mark.parametrize(
    "dockerfile", _dockerfiles(), ids=lambda p: str(p.relative_to(ROOT))
)
def test_dockerfile_when_read_then_every_base_image_is_pinned_by_digest(dockerfile):
    stages: set[str] = set()
    for words in _from_lines(dockerfile):
        args = [w for w in words[1:] if not w.startswith("--platform=")]
        image = args[0]
        if image not in stages:
            assert DIGEST.search(image), f"{dockerfile.name}: {image}"
        if len(args) == 3 and args[1].upper() == "AS":
            stages.add(args[2])


def test_service_dirs_when_read_then_hold_the_six_services():
    # A new service gets its own folder here, and CI's matrix and Dependabot
    # pick it up (the scanner tests check both against this folder).
    assert SERVICE_DIRS == [
        "caddy",
        "embedding",
        "mailpit",
        "postgres",
        "qdrant",
        "redis",
    ]


def test_mailpit_build_when_read_then_its_version_check_stays_offline():
    # `mailpit version` asks GitHub for the latest release and fails the
    # build when GitHub's rate limit refuses: the daily scan of 6 December
    # 2026 failed that way.
    run = (DOCKER / "mailpit" / "Dockerfile").read_text()
    assert "/mailpit version --no-release-check" in run
    assert not re.search(r"/mailpit version(?! --no-release-check)", run)


@pytest.mark.parametrize("compose", COMPOSE_FILES, ids=lambda p: p.name)
def test_compose_when_read_then_every_service_runs_a_pinned_or_built_image(compose):
    services = yaml.safe_load(compose.read_text())["services"]
    built = {s["image"] for s in services.values() if "build" in s and "image" in s}
    for name, service in services.items():
        if "build" in service:
            continue
        image = service["image"]
        # Evidence Lab's own published image, or one a service in this file
        # builds (mcp runs the image api builds). Never a third-party name.
        assert (
            image.startswith(OWN_PUBLISHED_IMAGE) or image in built
        ), f"{compose.name}: {name} runs {image}"


@pytest.mark.parametrize("compose", COMPOSE_FILES, ids=lambda p: p.name)
def test_compose_when_read_then_service_builds_use_the_docker_folders(compose):
    services = yaml.safe_load(compose.read_text())["services"]
    for name, service in services.items():
        build = service.get("build")
        if isinstance(build, str):
            assert build.startswith("docker/"), f"{compose.name}: {name}"
            assert build.removeprefix("docker/") in SERVICE_DIRS


def _terraform_service_images() -> set[str]:
    found = set()
    for tf in TERRAFORM_FILES:
        found |= set(re.findall(r"\$\{var\.evidencelab_image\}-(\w+):", tf.read_text()))
    return found


def test_publish_when_read_then_publishes_every_image_terraform_runs():
    published = PUBLISH["jobs"]["service-build"]["strategy"]["matrix"]["image"]
    assert _terraform_service_images() == {"qdrant", "embedding"}
    assert set(published) == _terraform_service_images()


@pytest.mark.parametrize("job", ["merge", "release"])
def test_publish_when_read_then_names_service_images_before_the_python_image(job):
    runs = [s["run"] for s in PUBLISH["jobs"][job]["steps"] if "run" in s]
    loops = [r for r in runs if 'for image in "${IMAGE}-qdrant"' in r]
    assert loops, job
    for run in loops:
        assert (
            'for image in "${IMAGE}-qdrant" "${IMAGE}-embedding" "${IMAGE}"; do' in run
        )


def test_publish_when_read_then_merge_waits_for_every_build():
    assert set(PUBLISH["jobs"]["merge"]["needs"]) == {"build", "service-build"}


@pytest.mark.parametrize(
    "variables", sorted((ROOT / "deploy").glob("*/variables.tf")), ids=str
)
def test_terraform_when_read_then_service_images_default_to_evidence_lab_builds(
    variables,
):
    text = variables.read_text()
    for name in ("embedding_image", "qdrant_image"):
        block = re.search(rf'variable "{name}" \{{(.*?)\n\}}', text, re.DOTALL)
        assert block, f"{variables}: {name}"
        assert re.search(r"default\s*=\s*null", block.group(1)), f"{variables}: {name}"


def test_terraform_when_read_then_no_third_party_image_is_named():
    for tf in TERRAFORM_FILES:
        text = tf.read_text()
        for banned in ("michaelf34/infinity", "qdrant/qdrant", "pgvector/pgvector"):
            assert banned not in text, f"{tf}: {banned}"


def test_aws_qdrant_start_when_read_then_installs_security_updates_nightly():
    script = (ROOT / "deploy" / "aws" / "qdrant-start.sh.tftpl").read_text()
    assert "echo latest > /etc/dnf/vars/releasever" in script
    assert "dnf upgrade -y --security" in script
    assert "upgrade_type = security" in script
    assert "systemctl enable --now dnf-automatic-install.timer" in script
    # Before Docker and Qdrant start, so this boot runs patched.
    assert script.index("dnf upgrade -y --security") < script.index("docker pull")


@pytest.mark.parametrize("compose", COMPOSE_FILES, ids=lambda p: p.name)
def test_compose_when_read_then_embedding_server_runs_its_own_start_command(compose):
    # No shell around it: in December 2026 its output was piped through tee
    # into a root-owned file, which the server (user 1000) can't write, and
    # the pipe hid the failure.
    service = yaml.safe_load(compose.read_text())["services"]["embedding-server"]
    assert "entrypoint" not in service
    assert service["command"] == ["v2"]


def test_prod_compose_when_read_then_qdrant_memory_limit_is_a_setting_above_its_peak():
    # Production's Qdrant peaked at 15.6 GiB on 5 December 2026; a 15G limit
    # would have had Docker stop it under load.
    compose = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text())
    limit = compose["services"]["qdrant"]["deploy"]["resources"]["limits"]["memory"]
    match = re.fullmatch(r"\$\{QDRANT_MEMORY_LIMIT:-(\d+)G\}", limit)
    assert match, limit
    assert int(match.group(1)) >= 20
    assert "QDRANT_MEMORY_LIMIT=" in (ROOT / ".env.example").read_text()


def test_publish_when_read_then_every_service_image_has_its_docker_hub_overview():
    # Each published repository's overview page is pasted from docker/README.<name>.md.
    published = PUBLISH["jobs"]["service-build"]["strategy"]["matrix"]["image"]
    for name in published:
        overview = DOCKER / f"README.{name}.md"
        assert overview.is_file(), overview
        assert f"evidencelab-{name}" in overview.read_text()
