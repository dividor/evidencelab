"""The web app image builds for another platform without emulation.

Deployments build the web app image for the platform they run on (arm64 on
AWS, amd64 on Google Cloud and Azure), often on a machine of the other kind:
an Azure DevOps or GitHub agent is amd64, an Apple silicon Mac is arm64. The
built files are the same on every platform, so the build stage runs on the
build machine's own platform. The nginx stages, the only ones built for the
image's platform, run no commands: any RUN there needs emulation.

The nginx base image can be behind Alpine's security fixes, so one stage
upgrades its openssl. That stage also runs on the build machine's platform:
apk works on a copy of the nginx image's files under /target and runs no
package scripts, so nothing built for the image's platform is executed.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "ui" / "frontend" / "Dockerfile.prod"


def _instructions(text: str) -> list[str]:
    """Return the Dockerfile's instructions, continuation lines joined, comments dropped."""
    instructions: list[str] = []
    current = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not current and (not line or line.startswith("#")):
            continue
        if line.endswith("\\"):
            current += line[:-1].rstrip() + " "
            continue
        instructions.append(current + line)
        current = ""
    return instructions


def _stages(text: str) -> list[list[str]]:
    """Split the instructions into stages, each starting with its FROM."""
    stages: list[list[str]] = []
    for instruction in _instructions(text):
        if instruction.upper().startswith("FROM "):
            stages.append([instruction])
        elif stages:
            stages[-1].append(instruction)
    return stages


def _keyword(instruction: str) -> str:
    return instruction.split(maxsplit=1)[0].upper()


STAGES = _stages(DOCKERFILE.read_text())


def _alias(stage: list[str]) -> str:
    return stage[0].rsplit(" AS ", 1)[1]


STAGE = {_alias(stage): stage for stage in STAGES}

# Built for the image's platform, so they must not run a command.
IMAGE_PLATFORM_STAGES = ["nginx-base", "production"]
# Run on the build machine's platform, whatever platform the image is for.
BUILD_PLATFORM_STAGES = ["dependencies", "nginx-updated"]

UPGRADED_FILES = "COPY --from=nginx-updated /target/ /"


def _runs(alias: str) -> list[str]:
    return [i for i in STAGE[alias] if _keyword(i) == "RUN"]


def test_stages_when_read_then_build_nginx_upgrade_production():
    assert [_alias(stage) for stage in STAGES] == [
        "dependencies",
        "builder",
        "nginx-base",
        "nginx-updated",
        "production",
    ]


def test_builder_stage_when_read_then_starts_from_dependencies_stage():
    # So it runs on the build machine's platform too, and the packages
    # installed in dependencies stay cached while builder is always rebuilt.
    assert STAGE["builder"][0] == "FROM dependencies AS builder"


@pytest.mark.parametrize("alias", IMAGE_PLATFORM_STAGES)
def test_nginx_stage_when_read_then_uses_slim_image(alias):
    # The full nginx:alpine image adds modules this config doesn't load, and
    # with them libxml2, whose high-severity advisory failed the image scan.
    assert STAGE[alias][0].split()[1].split("@")[0] == "nginx:alpine-slim"


@pytest.mark.parametrize("alias", BUILD_PLATFORM_STAGES)
def test_build_platform_stage_when_read_then_runs_on_build_machine_platform(alias):
    assert STAGE[alias][0].split()[1] == "--platform=$BUILDPLATFORM"


@pytest.mark.parametrize("alias", IMAGE_PLATFORM_STAGES)
def test_nginx_stage_when_read_then_takes_platform_from_build_command(alias):
    assert "--platform" not in STAGE[alias][0]


@pytest.mark.parametrize("alias", IMAGE_PLATFORM_STAGES)
def test_nginx_stage_when_read_then_runs_no_commands(alias):
    assert _runs(alias) == []


def test_upgrade_stage_when_read_then_uses_the_nginx_image_own_apk():
    # The same image as the one it upgrades, so apk and its signing keys match.
    assert STAGE["nginx-updated"][0].split()[2] == STAGE["nginx-base"][0].split()[1]


def test_nginx_stages_when_read_then_pin_one_image_by_digest():
    # Pinned, so the scanned image is the one that ships, and Dependabot moves
    # the pin. Every nginx stage names the same image, or apk's keys and the
    # copied files would come from different builds.
    refs = {
        STAGE[alias][0].split()[-3]
        for alias in ("nginx-base", "nginx-updated", "production")
    }
    assert len(refs) == 1
    assert re.fullmatch(r"nginx:alpine-slim@sha256:[0-9a-f]{64}", refs.pop())


def test_upgrade_stage_when_read_then_copies_the_image_platform_files():
    assert "COPY --from=nginx-base / /target" in STAGE["nginx-updated"]


def test_upgrade_stage_when_read_then_apk_changes_only_the_copy():
    runs = _runs("nginx-updated")
    assert len(runs) == 1
    words = runs[0].split()
    # --root=/target as one word: Hadolint reads a separate /target as a
    # package name and then reports it as unpinned.
    assert words[:3] == ["RUN", "apk", "--root=/target"]
    # A package script is a program for the image's platform: running it on
    # the build machine would need emulation.
    assert "--no-scripts" in words
    assert "--no-cache" in words


def _upgrade_floors() -> dict[str, str]:
    """Each package the upgrade stage names, with the lowest version it accepts."""
    words = _runs("nginx-updated")[0].split()
    upgrade = words[words.index("add") :]
    assert upgrade[:2] == ["add", "--upgrade"]
    floors = {}
    for word in upgrade[2:]:
        # Quoted, because an unquoted > is a shell redirect.
        assert word.startswith('"') and word.endswith('"'), word
        name, _, floor = word.strip('"').partition(">=")
        assert floor, f"{name} has no lowest version"
        floors[name] = floor
    return floors


def test_upgrade_stage_when_read_then_upgrades_openssl():
    # nginx:alpine-slim had openssl 3.5.9-r1, whose high-severity advisory
    # (CVE-2026-124709) failed the image scan.
    floors = _upgrade_floors()
    assert floors["libcrypto3"] == "3.5.9-r2"
    assert floors["libssl3"] == "3.5.9-r2"


def test_upgrade_stage_when_read_then_upgrades_busybox():
    # nginx:alpine-slim had BusyBox 1.37.0-r31, whose high-severity advisory
    # (CVE-2026-140044) is in all three of its packages and failed the image scan.
    floors = _upgrade_floors()
    for name in ("busybox", "busybox-binsh", "ssl_client"):
        assert floors[name] == "1.37.0-r32"


def test_production_stage_when_read_then_takes_the_upgraded_files_first():
    # Straight after FROM, so the app's own files are laid on top of them.
    assert STAGE["production"][1] == UPGRADED_FILES


@pytest.mark.parametrize("script", ["docker-entrypoint.sh", "render-nginx-conf.sh"])
def test_production_stage_when_read_then_copies_script_executable(script):
    assert f"COPY --chmod=0755 ui/frontend/{script} /{script}" in STAGE["production"]


def test_production_stage_when_read_then_copies_build_output_from_builder():
    assert "COPY --from=builder /app/build /usr/share/nginx/html" in STAGE["production"]


def test_instructions_when_continued_and_commented_then_joins_and_drops():
    text = "# note\nFROM a AS b\n\nRUN one \\\n    two\n# later\nCOPY x y\n"
    assert _instructions(text) == ["FROM a AS b", "RUN one two", "COPY x y"]
